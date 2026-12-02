"""
Step 8 - The INTERFACE (version 2: chat-widget style + your own avatar)

Collapsed: a round floating button (like website chatbots) showing your cat.
           Click it to open. Drag it to move it.
Expanded:  a rounded chat panel: animated avatar, chat bubbles, message box,
           round mic button, and Stop / Yes / No buttons when needed.

Your avatar: put the animation folder next to this file, named "avatar"
(or leave its original name - any folder containing icon.gif is found):

    avatar/icon.gif         idle            (looped)
    avatar/listening/*.gif  listening, waiting for your OK
    avatar/working/*.gif    thinking / working
    avatar/hi/*.gif         on startup       (played once)
    avatar/done/*.gif       task succeeded   (played once)
    avatar/stuck/*.gif      failed/cancelled (played once)
    avatar/bye/*.gif        closing          (played once)
With several GIFs in a folder, one is picked at random each time.

Run it:   python gui.py

How it works: the window runs in the main thread; all the agent's work
(Whisper, the model, clicking, the browser) runs in ONE background worker
thread so the window never freezes. They talk through two queues:
    inbox   window -> worker   (commands, recordings, yes/no answers)
    ui_q    worker -> window   (state changes, messages, log lines)
"""
import glob
import math
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk

import numpy as np
import requests
import sounddevice as sd
from PIL import Image, ImageSequence, ImageTk

import brain  # importing it also applies the Windows DPI fix (crisp window)

SAMPLE_RATE = 16000
HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_NAME = "Kitty"  # shown in the header - change it to whatever you like
# Where your avatar folder is. None = look for it automatically (inside this
# project folder, or next to it). Or paste a path, e.g.
# AVATAR_DIR = r"C:\Users\you\Downloads\avatar"
AVATAR_DIR = None
# Speech recognition model: "base" = fast, "small" = much better at accents and
# short words (about 1-2 s slower per command; downloads ~460 MB the first time)
WHISPER_MODEL = "small"

# ---------------------------------------------------------------- LOOK & FEEL
KEY = "#FF00FE"  # this exact colour is made see-through -> round window shapes
WHITE, BORDER, TEXT, MUTED = "#FFFFFF", "#E4E7EC", "#1C2024", "#6B7280"
HEADER = "#EEF1FF"
ACCENT, ACCENT_DARK = "#4F6BFF", "#3D55D9"
RED, GREEN, CHIP, INPUT_BG = "#E5484D", "#2FA36B", "#F1F3F5", "#F3F4F6"
FONT = "Segoe UI"

#           state: (ring colour, status text, avatar animation)
STATE_INFO = {
    "loading":   ("#9CA3AF", "Waking up…", "icon.gif"),
    "idle":      (ACCENT, "Ready · click the mic or type", "icon.gif"),
    "listening": (RED, "Listening… click the mic to stop", "listening"),
    "thinking":  ("#F5A524", "Thinking…", "working"),
    "acting":    ("#8E4EC6", "Working on it…", "working"),
    "speaking":  (GREEN, "Speaking…", None),  # None = keep the current animation
    "confirm":   ("#F76B15", "Waiting for your OK", "listening"),
}

# The agent's own failure messages -> play the "stuck" animation afterwards
FAILURE_PHRASES = ("i seem to be stuck", "i couldn't", "i reached my step limit",
                   "i won't do that", "i stopped", "i can't reach", "took too long",
                   "something went wrong", "i didn't catch", "i kept trying",
                   "couldn't confirm")


def round_rect(c, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a Tkinter canvas."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def find_avatar_dir():
    """
    The 'avatar' folder, or any folder with icon.gif, looked for:
    inside this project folder, then one level up (next to the project folder).
    """
    if AVATAR_DIR:
        if os.path.isfile(os.path.join(AVATAR_DIR, "icon.gif")):
            return AVATAR_DIR
        print(f"AVATAR_DIR is set but has no icon.gif: {AVATAR_DIR}")
    parent = os.path.dirname(HERE)
    candidates = [os.path.join(HERE, "avatar"), os.path.join(parent, "avatar")]
    candidates += sorted(glob.glob(os.path.join(HERE, "*", "")))
    candidates += sorted(glob.glob(os.path.join(parent, "*", "")))
    for c in candidates:
        if os.path.isfile(os.path.join(c, "icon.gif")):
            return c
        for sub in glob.glob(os.path.join(c, "*", "")):  # e.g. avatar/<pack name>/
            if os.path.isfile(os.path.join(sub, "icon.gif")):
                return sub
    return None


# ---------------------------------------------------------------- AVATAR
class Avatar:
    """Plays your GIF animations on a canvas, at any size, on any background."""

    def __init__(self, canvas, x, y, size, bg, folder):
        self.canvas, self.size, self.bg, self.folder = canvas, size, bg, folder
        self.item = canvas.create_image(x, y)
        self.cache, self.frames, self.i = {}, [], 0
        self.key, self.job, self.once_job, self.locked = None, None, None, False
        if folder is None:  # no avatar folder found: a simple drawn face instead
            r = size // 2 - 4
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=ACCENT, outline="")
            canvas.create_text(x, y, text="•ᴗ•", fill="white",
                               font=(FONT, max(9, size // 7), "bold"))

    def _path(self, key):
        if not self.folder or not key:
            return None
        p = os.path.join(self.folder, key)
        if os.path.isfile(p):
            return p
        gifs = sorted(glob.glob(os.path.join(p, "*.gif")))
        return random.choice(gifs) if gifs else None

    def _frames(self, path):
        if path not in self.cache:
            frames = []
            for fr in ImageSequence.Iterator(Image.open(path)):
                dur = max(int(fr.info.get("duration") or 100), 30)
                rgba = fr.convert("RGBA").resize((self.size, self.size), Image.LANCZOS)
                base = Image.new("RGBA", rgba.size, self.bg)
                base.alpha_composite(rgba)  # smooth edges on the real background
                frames.append((ImageTk.PhotoImage(base.convert("RGB")), dur))
            self.cache[path] = frames
        return self.cache[path]

    def _play(self, path):
        if self.job:
            self.canvas.after_cancel(self.job)
        self.frames, self.i = self._frames(path), 0
        self._next()

    def _next(self):
        photo, dur = self.frames[self.i]
        self.canvas.itemconfigure(self.item, image=photo)
        self.i = (self.i + 1) % len(self.frames)
        self.job = self.canvas.after(dur, self._next)

    def show(self, key):
        """Loop an animation (ignored while a one-shot is playing, or if unchanged)."""
        if key is None or self.locked or key == self.key:
            return
        path = self._path(key)
        if path:
            self.key = key
            self._play(path)

    def once(self, key, then=None):
        """Play an animation once (about 1.5-4.5 s), then call `then`."""
        path = self._path(key)
        if not path:
            if then:
                then()
            return
        if self.once_job:
            self.canvas.after_cancel(self.once_job)
        self.locked, self.key = True, key
        self._play(path)
        total = min(max(sum(d for _, d in self.frames), 1500), 4500)

        def finish():
            self.locked, self.key, self.once_job = False, None, None
            if then:
                then()
        self.once_job = self.canvas.after(total, finish)


# ---------------------------------------------------------------- CHAT VIEW
class ChatView(tk.Canvas):
    """Scrollable chat bubbles: yours on the right, the agent's on the left."""

    def __init__(self, master, width, height, scale):
        super().__init__(master, width=width, height=height, bg=WHITE, highlightthickness=0)
        self.w, self.s = width, scale
        self.y = int(10 * scale)
        self.bind("<Enter>", lambda e: self.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda e: self.unbind_all("<MouseWheel>"))
        self.bind("<Button-4>", lambda e: self.yview_scroll(-2, "units"))  # Linux
        self.bind("<Button-5>", lambda e: self.yview_scroll(2, "units"))

    def _wheel(self, e):
        self.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def add(self, text, who):
        s, pad = self.s, int(10 * self.s)
        maxw = int(self.w * 0.74)
        user = who == "user"
        x = self.w - int(10 * s) - pad if user else int(10 * s) + pad
        t = self.create_text(x, self.y + pad, text=text, width=maxw - 2 * pad,
                             anchor="ne" if user else "nw", font=(FONT, 10),
                             fill=WHITE if user else TEXT)
        x1, y1, x2, y2 = self.bbox(t)
        b = round_rect(self, x1 - pad, y1 - pad + 2, x2 + pad, y2 + pad - 2, int(14 * s),
                       fill=ACCENT if user else CHIP, outline="")
        self.tag_lower(b, t)
        self.y = y2 + pad + int(8 * s)
        self._scroll_end()

    def note(self, text):
        """A small grey centred line, e.g. 'Cancelled'."""
        t = self.create_text(self.w // 2, self.y + int(4 * self.s), text=text, anchor="n",
                             font=(FONT, 8), fill=MUTED, width=self.w - 40)
        self.y = self.bbox(t)[3] + int(8 * self.s)
        self._scroll_end()

    def _scroll_end(self):
        self.configure(scrollregion=(0, 0, self.w, self.y + 6))
        self.yview_moveto(1.0)


# ---------------------------------------------------------------- RECORDING
class Recorder:
    """Microphone recording controlled by the mic button."""

    def __init__(self):
        self.stream, self.chunks, self.active = None, queue.Queue(), False

    def start(self):
        self.chunks = queue.Queue()
        self.stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                     callback=lambda data, *_: self.chunks.put(data.copy()))
        self.stream.start()
        self.active = True

    def stop(self) -> np.ndarray:
        self.active = False
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        parts = []
        while not self.chunks.empty():
            parts.append(self.chunks.get())
        return np.concatenate(parts).flatten() if parts else np.zeros(0, np.float32)


# ---------------------------------------------------------------- WORKER
class AgentWorker(threading.Thread):
    """Does all the agent's work, one command at a time, in the background."""

    def __init__(self, ui_q: queue.Queue, inbox: queue.Queue, agent_hwnds: set):
        super().__init__(daemon=True)
        self.ui_q, self.inbox, self.agent_hwnds = ui_q, inbox, agent_hwnds
        self.busy, self.last_said = False, ""

    def post(self, kind, value=None):
        self.ui_q.put((kind, value))

    def run(self):
        # Windows COM must be started in every thread that uses UI Automation
        # (pywinauto) or the Windows voice (pyttsx3).
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass

        self.post("state", "loading")
        print("Loading Whisper and the agent's parts…")
        from stt import SpeechToText
        from tts import TextToSpeech

        self.stt = SpeechToText(model_size=WHISPER_MODEL, device="cpu")
        self.tts = TextToSpeech()
        eyes = brain.ScreenVision(model=brain.MODEL, max_width=1280)
        els, hands = brain.Elements(), brain.Hands()
        self.post("state", "idle")
        self.post("outcome", "hi")
        self.speak(f"Hi, I'm {AGENT_NAME}! Click the mic or type what you'd like me to do.")

        while True:
            item = self.inbox.get()
            if item is None:  # the window is closing
                break
            if isinstance(item, bool):
                continue  # a stray Yes/No click when nothing was asked
            task = self.to_text(item)
            if task is None:
                continue
            said = task.lower().strip(" .!?,")
            if len(said) < 2:
                self.speak("I didn't hear anything.")
                continue
            if said in brain.QUIT_WORDS:
                self.speak("Goodbye!")
                self.post("quit")
                break
            if brain.is_cancel(said):
                self.speak("Okay, cancelled.")
                continue
            if said in brain.CHITCHAT:
                self.speak("You're welcome!" if said in brain.THANKS else "Okay! What next?")
                continue

            brain.CANCEL.clear()
            self.busy, self.last_said = True, ""
            self.post("busy", True)
            self.post("state", "thinking")
            try:
                brain.run_task(task, eyes, els, hands, self.speak, self.confirm, self.agent_hwnds)
            except requests.exceptions.ConnectionError:
                self.speak("I can't reach the model. Is Ollama running?")
            except requests.exceptions.Timeout:
                self.speak("The model took too long to answer. Let's try again.")
            except Exception as exc:  # never let one bad task kill the agent
                print(f"ERROR: {exc!r}")
                self.speak("Something went wrong with that task. Check the details.")
            finally:
                failed = any(p in self.last_said.lower() for p in FAILURE_PHRASES)
                self.busy = False
                brain.CANCEL.clear()
                self.post("busy", False)
                self.post("state", "idle")
                self.post("outcome", "stuck" if failed else "done")

        try:
            from browser import close_browser
            close_browser()
        except Exception:
            pass

    def to_text(self, item):
        """A recording -> transcribed text; typed text stays as is."""
        if isinstance(item, np.ndarray):
            self.post("state", "thinking")
            self.post("status", "Transcribing…")
            text = self.stt.transcribe(item)
            self.post("heard", text)
            print(f"Heard: {text!r}")
            return text
        if isinstance(item, str):
            self.post("heard", item)
            return item
        return None

    # The agent calls these two instead of print/input
    def speak(self, text):
        self.last_said = text
        self.post("say", text)
        self.post("state", "speaking")
        try:
            self.tts.speak(text)
        except Exception as exc:  # a voice problem must never kill the agent
            print(f"(voice error: {exc!r})")
        self.post("state", "acting" if self.busy else "idle")

    def confirm(self, question) -> bool:
        if brain.CANCEL.is_set():  # cancelled already: never ask, never wait
            return False
        self.speak(question)
        self.post("confirm", question)
        while True:
            if brain.CANCEL.is_set():
                item = None
            else:
                try:  # wait in short slices so Cancel is noticed straight away
                    item = self.inbox.get(timeout=0.2)
                except queue.Empty:
                    continue
            if item is None:
                answer = False
            elif isinstance(item, bool):  # Yes / No button
                answer = item
            else:  # spoken or typed answer
                text = self.to_text(item) or ""
                words = set(text.lower().replace(",", " ").replace(".", " ").split())
                if words & brain.YES_WORDS and not words & brain.NO_WORDS:
                    answer = True
                elif words & brain.NO_WORDS:
                    answer = False
                else:
                    self.speak("Sorry, was that a yes or a no?")
                    continue
            self.post("confirm_done")
            self.post("state", "acting" if answer else "idle")
            return answer


# ---------------------------------------------------------------- LOG TEE
class UiLog:
    """Copies everything printed to the terminal into the window's log view."""

    def __init__(self, ui_q, original):
        self.ui_q, self.original = ui_q, original

    def write(self, text):
        self.original.write(text)
        if text.strip():
            self.ui_q.put(("log", text.rstrip()))

    def flush(self):
        self.original.flush()


# ---------------------------------------------------------------- THE WINDOW
class AgentApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(AGENT_NAME)  # was "tk" in the open-windows list
        self.withdraw()  # stay invisible until built and placed (avoids screen ghosts)
        # Windows display scaling (125%, 150%...): scale every pixel size
        self.scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        S = self.S
        self.PW, self.PH, self.BW = S(380), S(640), S(84)

        self.overrideredirect(True)  # no title bar: we draw our own
        self.attributes("-topmost", True)
        try:
            self.attributes("-transparentcolor", KEY)  # Windows: KEY becomes see-through
        except tk.TclError:
            pass
        self.configure(bg=KEY)

        # where the bottom-right corner sits (just above the taskbar)
        self.right = self.winfo_screenwidth() - S(24)
        self.bottom = self.winfo_screenheight() - S(64)

        self.avatar_dir = find_avatar_dir()
        self.ui_q, self.inbox = queue.Queue(), queue.Queue()
        self.recorder = Recorder()
        self.state_name, self.busy, self.confirming = "loading", False, False
        self.expanded, self.closing, self.t0 = False, False, time.time()
        self.show_log, self._moved, self._panel_drag = False, False, False

        self._build_bubble()
        self._build_panel()
        sys.stdout = UiLog(self.ui_q, sys.stdout)
        self.set_state("loading")
        self.expand()
        if self.avatar_dir is None:
            print("No avatar folder found (looked for a folder containing icon.gif "
                  f"in {HERE} and the folder above it) - using the drawn face.")
        else:
            print(f"Avatar: {self.avatar_dir}")

        # Protect BOTH the terminal you started from and this window:
        # the agent never types into either of them.
        self.update_idletasks()
        hwnds = {brain.foreground_hwnd()}
        for get in (lambda: int(self.wm_frame(), 16),
                    lambda: __import__("ctypes").windll.user32.GetParent(self.winfo_id())):
            try:
                h = get()
                if h:
                    hwnds.add(h)
            except Exception:
                pass

        self.worker = AgentWorker(self.ui_q, self.inbox, hwnds)
        self.worker.start()
        self.bind("<Escape>", lambda e: self.on_cancel())
        self.after(40, self.tick)

    def _keep_on_top(self):
        """Tk can lose 'always on top' after the window is hidden and shown
        again; with no title bar or taskbar icon it then seems to vanish
        behind other windows. Re-apply it."""
        try:
            self.attributes("-topmost", True)
            self.lift()
        except tk.TclError:
            pass

    def S(self, v):
        return int(round(v * self.scale))

    # ================================================= collapsed bubble
    def _build_bubble(self):
        S, bw = self.S, self.BW
        c = self.bubble = tk.Canvas(self, width=bw, height=bw, bg=KEY, highlightthickness=0)
        c.create_oval(S(4), S(6), bw - S(4), bw - S(2), fill="#D9DCE3", outline="")  # shadow
        c.create_oval(S(4), S(3), bw - S(4), bw - S(5), fill=WHITE, outline=BORDER)
        self.ring = c.create_oval(S(6), S(5), bw - S(6), bw - S(7), outline=ACCENT, width=S(3))
        # 46 px: the square image must fit INSIDE the ring (its corners stuck out at 58)
        self.small_avatar = Avatar(c, bw // 2, bw // 2 - S(1), S(46), WHITE, self.avatar_dir)
        self.dot = c.create_oval(bw - S(22), S(6), bw - S(8), S(20), fill=RED,
                                 outline=WHITE, width=S(2), state="hidden")
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", lambda e: self.expand() if not self._moved else None)

    # ================================================= expanded panel
    def _build_panel(self):
        S, W, H = self.S, self.PW, self.PH
        c = self.panel = tk.Canvas(self, width=W, height=H, bg=KEY, highlightthickness=0)
        round_rect(c, 0, 0, W - 1, H - 1, S(22), fill=WHITE, outline=BORDER)

        # header
        hh = S(214)
        round_rect(c, 1, 1, W - 2, hh, S(21), fill=HEADER, outline="")
        c.create_rectangle(1, hh - S(24), W - 2, hh, fill=HEADER, outline="")
        c.create_line(1, hh, W - 1, hh, fill=BORDER)
        self.big_avatar = Avatar(c, W // 2, S(92), S(140), HEADER, self.avatar_dir)
        c.create_text(W // 2, S(174), text=AGENT_NAME, font=(FONT, 13, "bold"), fill=TEXT)
        self.status_dot = c.create_oval(0, 0, 0, 0, fill=ACCENT, outline="")
        self.status_txt = c.create_text(W // 2 + S(6), S(197), text="", font=(FONT, 9),
                                        fill=MUTED)

        for i, (glyph, cmd, tip) in enumerate([("✕", self.close_app, "Close"),
                                                ("—", self.collapse, "Minimise"),
                                                ("≡", self.toggle_log, "Steps")]):
            x, y, r = W - S(28 + 34 * i), S(26), S(14)
            bg = c.create_oval(x - r, y - r, x + r, y + r, fill=HEADER, outline="",
                               tags=f"hb{i}")
            c.create_text(x, y, text=glyph, font=(FONT, 11, "bold"), fill=MUTED, tags=f"hb{i}")
            c.tag_bind(f"hb{i}", "<Enter>", lambda e, b=bg: c.itemconfigure(b, fill="#DDE3FF"))
            c.tag_bind(f"hb{i}", "<Leave>", lambda e, b=bg: c.itemconfigure(b, fill=HEADER))
            c.tag_bind(f"hb{i}", "<ButtonRelease-1>", lambda e, f=cmd: f())
        # drag the panel by its header (anywhere except the round buttons)
        def press(e):
            tags = c.gettags("current")
            self._panel_drag = e.y < hh and not any(t.startswith("hb") for t in tags)
            if self._panel_drag:
                self._press(e)
        c.bind("<ButtonPress-1>", press)
        c.bind("<B1-Motion>", lambda e: self._drag(e) if self._panel_drag else None)

        # chat + log (same place, one visible at a time)
        top, bottom = hh + S(6), H - S(118)
        self.chat = ChatView(c, W - S(4), bottom - top, self.scale)
        self.chat_win = c.create_window(S(2), top, window=self.chat, anchor="nw")
        self.log = tk.Text(c, font=("Consolas", 8), bg="#111827", fg="#D1D5DB", relief="flat",
                           wrap="word", padx=S(8), pady=S(6))
        self.log_win = c.create_window(S(10), top + S(4), window=self.log, anchor="nw",
                                       width=W - S(20), height=bottom - top - S(8),
                                       state="hidden")
        self.chips_y = H - S(96)

        # message box (a pill) + send arrow + round mic button
        y = H - S(44)
        round_rect(c, S(14), y - S(24), W - S(72), y + S(24), S(24), fill=INPUT_BG, outline="")
        self.entry = tk.Entry(c, font=(FONT, 10), bd=0, relief="flat", bg=INPUT_BG, fg=TEXT,
                              insertbackground=TEXT, highlightthickness=0)
        c.create_window(S(30), y, window=self.entry, anchor="w", width=W - S(140))
        self.entry.bind("<Return>", lambda e: self.on_send())
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_force())
        self._placeholder(True)
        self.entry.bind("<FocusIn>", lambda e: self._placeholder(False))
        self.entry.bind("<FocusOut>", lambda e: self._placeholder(not self.entry.get()))
        send = c.create_text(W - S(94), y, text="➤", font=(FONT, 13), fill=ACCENT, tags="send")
        c.tag_bind("send", "<ButtonRelease-1>", lambda e: self.on_send())
        c.tag_bind("send", "<Enter>", lambda e: c.itemconfigure(send, fill=ACCENT_DARK))
        c.tag_bind("send", "<Leave>", lambda e: c.itemconfigure(send, fill=ACCENT))

        mx, r = W - S(42), S(24)
        self.mic_xy = (mx, y)
        self.mic_ring = c.create_oval(0, 0, 0, 0, outline=RED, width=S(2), state="hidden")
        self.mic_bg = c.create_oval(mx - r, y - r, mx + r, y + r, fill=ACCENT, outline="",
                                    tags="mic")
        self._draw_mic_glyph(recording=False)
        c.tag_bind("mic", "<ButtonRelease-1>", lambda e: self.on_listen())

    def _draw_mic_glyph(self, recording):
        c, (x, y), s = self.panel, self.mic_xy, self.scale
        c.delete("micglyph")
        tags = ("mic", "micglyph")
        if recording:  # a white "stop" square
            k = 7 * s
            c.create_rectangle(x - k, y - k, x + k, y + k, fill=WHITE, outline="", tags=tags)
            return
        w = 4 * s
        round_rect(c, x - w, y - 11 * s, x + w, y + 2 * s, w, fill=WHITE, outline="", tags=tags)
        c.create_arc(x - 8 * s, y - 9 * s, x + 8 * s, y + 6 * s, start=200, extent=140,
                     style="arc", outline=WHITE, width=max(2, int(2 * s)), tags=tags)
        c.create_line(x, y + 6 * s, x, y + 10 * s, fill=WHITE, width=max(2, int(2 * s)), tags=tags)
        c.create_line(x - 4 * s, y + 10 * s, x + 4 * s, y + 10 * s, fill=WHITE,
                      width=max(2, int(2 * s)), tags=tags)

    def _placeholder(self, on):
        if on and not self.entry.get():
            self.entry.insert(0, "Type a message…")
            self.entry.config(fg="#9CA3AF")
            self._ph = True
        elif not on and getattr(self, "_ph", False):
            self.entry.delete(0, "end")
            self.entry.config(fg=TEXT)
            self._ph = False

    # ================================================= small buttons above the box
    def render_chips(self):
        c, S, W = self.panel, self.S, self.PW
        c.delete("chips")
        if self.confirming:
            chips = [("✔  Yes, go ahead", GREEN, WHITE, lambda: self.answer(True)),
                     ("No", CHIP, TEXT, lambda: self.answer(False))]
        elif self.recorder.active:
            chips = [("✖  Discard recording", CHIP, TEXT, self.on_cancel)]
        elif self.busy:
            chips = [("■  Stop", CHIP, TEXT, self.on_cancel)]
        else:
            return
        widths = [max(S(64), S(18) + len(t) * S(7.2)) for t, *_ in chips]
        x = (W - (sum(widths) + S(8) * (len(chips) - 1))) / 2
        y = self.chips_y
        for (text, bg, fg, cmd), w in zip(chips, widths):
            tag = f"chip{x:.0f}"
            round_rect(c, x, y - S(15), x + w, y + S(15), S(15), fill=bg, outline="",
                       tags=("chips", tag))
            c.create_text(x + w / 2, y, text=text, font=(FONT, 9, "bold"), fill=fg,
                          tags=("chips", tag))
            c.tag_bind(tag, "<ButtonRelease-1>", lambda e, f=cmd: f())
            x += w + S(8)

    # ================================================= open / close / move
    def _place(self, w, h):
        x = min(max(self.right - w, 0), self.winfo_screenwidth() - w)
        y = min(max(self.bottom - h, 0), self.winfo_screenheight() - h)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def expand(self):
        self.withdraw()  # hide while switching so no old pixels are left behind
        self.bubble.pack_forget()
        self.panel.pack()
        self._place(self.PW, self.PH)
        self.update_idletasks()
        self.deiconify()
        self._keep_on_top()
        self.expanded = True
        self.bubble.itemconfigure(self.dot, state="hidden")

    def collapse(self):
        self.withdraw()
        self.panel.pack_forget()
        self.bubble.pack()
        self._place(self.BW, self.BW)
        self.update_idletasks()
        self.deiconify()
        self._keep_on_top()
        self.expanded = False

    def _press(self, e):
        self._start = (e.x_root, e.y_root, self.right, self.bottom)
        self._moved = False

    def _drag(self, e):
        x0, y0, r0, b0 = self._start
        dx, dy = e.x_root - x0, e.y_root - y0
        if abs(dx) + abs(dy) > 4:
            self._moved = True
        self.right, self.bottom = r0 + dx, b0 + dy
        w, h = (self.PW, self.PH) if self.expanded else (self.BW, self.BW)
        self._place(w, h)

    def toggle_log(self):
        self.show_log = not self.show_log
        self.panel.itemconfigure(self.log_win, state="normal" if self.show_log else "hidden")
        self.panel.itemconfigure(self.chat_win, state="hidden" if self.show_log else "normal")

    # ================================================= buttons
    def on_listen(self):
        if self.state_name == "loading" or self.closing:
            return
        if not self.recorder.active:
            try:
                self.recorder.start()
            except Exception as exc:
                self.chat.note(f"Microphone problem: {exc}")
                return
            self.panel.itemconfigure(self.mic_bg, fill=RED)
            self._draw_mic_glyph(recording=True)
            self.set_state("listening")
        else:
            audio = self._stop_recording()
            if audio.size < SAMPLE_RATE * 0.3:
                self.set_state("idle")
                self.chat.note("I didn't hear anything")
                return
            self.set_state("thinking")
            self.inbox.put(audio)
        self.render_chips()

    def _stop_recording(self):
        audio = self.recorder.stop()
        self.panel.itemconfigure(self.mic_bg, fill=ACCENT)
        self.panel.itemconfigure(self.mic_ring, state="hidden")
        self._draw_mic_glyph(recording=False)
        return audio

    def on_send(self):
        if getattr(self, "_ph", False):
            return
        text = self.entry.get().strip()
        if text and self.state_name != "loading":
            self.entry.delete(0, "end")
            self.inbox.put(text)

    def on_cancel(self):
        if self.recorder.active:  # throw the recording away
            self._stop_recording()
            self.set_state("idle")
            self.chat.note("Recording discarded")
        elif self.busy or self.confirming:
            brain.CANCEL.set()
            if self.confirming:
                self.inbox.put(False)
            self.chat.note("Stopping after this step…")
        self.render_chips()

    def answer(self, yes: bool):
        if self.confirming:
            self.inbox.put(yes)

    def close_app(self):
        if self.closing:
            return
        self.closing = True
        brain.CANCEL.set()
        if self.recorder.active:
            self._stop_recording()
        self.inbox.put(None)
        avatar = self.big_avatar if self.expanded else self.small_avatar
        avatar.once("bye")
        self.after(1800, self.destroy)

    # ================================================= worker messages + animation
    def set_state(self, name):
        self.state_name = name
        color, text, anim = STATE_INFO[name]
        S, W = self.S, self.PW
        self.panel.itemconfigure(self.status_txt, text=text)
        x1 = self.panel.bbox(self.status_txt)[0] - S(12)
        y = S(197)
        self.panel.coords(self.status_dot, x1, y - S(4), x1 + S(8), y + S(4))
        self.panel.itemconfigure(self.status_dot, fill=color)
        self.bubble.itemconfigure(self.ring, outline=color)
        self.big_avatar.show(anim)
        self.small_avatar.show(anim)

    def after_oneshot(self):
        anim = STATE_INFO[self.state_name][2]
        self.big_avatar.show(anim)
        self.small_avatar.show(anim)

    def tick(self):
        while not self.ui_q.empty():
            kind, value = self.ui_q.get()
            if kind == "state" and not self.recorder.active:
                self.set_state(value)
            elif kind == "status":
                self.panel.itemconfigure(self.status_txt, text=value)
            elif kind == "say":
                self.chat.add(value, "agent")
                if not self.expanded:
                    self.bubble.itemconfigure(self.dot, state="normal")
            elif kind == "heard" and value:
                self.chat.add(value, "user")
            elif kind == "busy":
                self.busy = value
                self.render_chips()
            elif kind == "confirm":
                self.confirming = True
                self.set_state("confirm")
                self.render_chips()
                if not self.expanded:
                    self.expand()  # make sure you see the question
            elif kind == "confirm_done":
                self.confirming = False
                self.render_chips()
            elif kind == "outcome" and not self.closing:
                self.big_avatar.once(value, then=self.after_oneshot)
                self.small_avatar.once(value, then=self.after_oneshot)
            elif kind == "log":
                self.log.insert("end", value + "\n")
                self.log.see("end")
            elif kind == "quit":
                self.close_app()

        if time.time() - getattr(self, "_last_top", 0) > 2 and not self.closing:
            self._last_top = time.time()
            self._keep_on_top()

        if self.recorder.active:  # pulsing ring around the mic button
            (x, y), t = self.mic_xy, time.time() - self.t0
            r = self.S(26) + self.S(5) * abs(math.sin(t * 4))
            self.panel.coords(self.mic_ring, x - r, y - r, x + r, y + r)
            self.panel.itemconfigure(self.mic_ring, state="normal")
        self.after(40, self.tick)


if __name__ == "__main__":
    AgentApp().mainloop()