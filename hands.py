"""
Step 4 - The agent's HANDS
Mouse + keyboard control (PyAutoGUI), plus Windows UI Automation, which
asks Windows itself where every button is - exact positions, no GPU needed.

Run it:   python hands.py

SAFETY: slam the mouse into any CORNER of the screen to stop it instantly.
"""
import ctypes
import subprocess
import time

import vision  # noqa: F401  (importing it runs the Windows DPI fix first)
import pyautogui
import pyperclip
from pywinauto import Desktop

pyautogui.FAILSAFE = True  # mouse in a screen corner -> emergency stop
pyautogui.PAUSE = 0.3      # small pause after every action, so you can follow


def _send_unicode_char(ch: str):
    """
    Send one character directly as Unicode (Windows SendInput + KEYEVENTF_UNICODE).
    Windows delivers the character itself, so the keyboard layout doesn't matter.
    """
    from ctypes import wintypes

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class MOUSEINPUT(ctypes.Structure):  # only here so the union has the right size
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

    INPUT_KEYBOARD, KEYEVENTF_UNICODE, KEYEVENTF_KEYUP = 1, 0x0004, 0x0002
    data = ch.encode("utf-16-le")
    units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    for unit in units:  # 1 unit normally, 2 for emoji
        events = (INPUT * 2)(
            INPUT(INPUT_KEYBOARD, _UNION(ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0))),
            INPUT(INPUT_KEYBOARD, _UNION(ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))),
        )
        ctypes.windll.user32.SendInput(2, events, ctypes.sizeof(INPUT))


class Hands:
    """Low-level mouse and keyboard actions."""

    def move(self, x: int, y: int):
        pyautogui.moveTo(x, y, duration=0.3)

    def click(self, x: int, y: int, double: bool = False, button: str = "left"):
        pyautogui.moveTo(x, y, duration=0.3)
        pyautogui.click(clicks=2 if double else 1, button=button)

    def drag(self, x1: int, y1: int, x2: int, y2: int):
        """Press at (x1, y1), move to (x2, y2) slowly, release."""
        pyautogui.moveTo(x1, y1, duration=0.2)
        pyautogui.mouseDown()
        pyautogui.moveTo(x2, y2, duration=0.6)
        pyautogui.mouseUp()

    def scroll(self, amount: int):
        """Positive = up, negative = down."""
        pyautogui.scroll(amount)

    # Numeric-keypad keys mean the same thing on EVERY keyboard layout.
    # (pyautogui assumes a US keyboard: on AZERTY its "*" came out as "µ".)
    NUMPAD = {**{str(d): f"num{d}" for d in range(10)},
              "*": "multiply", "+": "add", "-": "subtract", "/": "divide"}

    def type_text(self, text: str):
        """
        Type text so it works on any keyboard layout (your AZERTY included):
          digits and + - * /  -> numeric keypad keys (Calculator understands these)
          newline             -> Enter
          everything else     -> sent as the actual character (é, à, @, ...)
        Very long text goes through the clipboard instead, which is faster.
        """
        if len(text) > 300:
            self._paste(text)
            return
        for ch in text:
            if ch in self.NUMPAD:
                pyautogui.press(self.NUMPAD[ch])
            elif ch == "\n":
                pyautogui.press("enter")
            else:
                _send_unicode_char(ch)
            time.sleep(0.02)

    def _paste(self, text: str):
        """Copy + Ctrl+V, then restore whatever the user had copied."""
        try:
            old = pyperclip.paste()
        except Exception:
            old = None
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        if old is not None:
            pyperclip.copy(old)  # put back what the user had copied

    def press(self, key: str):
        """e.g. 'enter', 'tab', 'esc', 'win'"""
        pyautogui.press(key)

    def hotkey(self, *keys: str):
        """e.g. hotkey('ctrl', 's')"""
        pyautogui.hotkey(*keys)

    def focus_window(self, title_re: str, timeout: float = 15):
        """
        Wait until a window whose title matches `title_re` exists, then bring it
        to the front. Returns the window, or None if it never appeared.
        Never type into an app before calling this - otherwise keys go to
        whichever window happens to be in front.
        """
        desk = Desktop(backend="uia")
        end = time.time() + timeout
        while time.time() < end:
            # windows(): ALL matches. (window() fails when there are two, e.g.
            # two Calculator windows - that used to look like "not found".)
            try:
                matches = desk.windows(title_re=title_re, visible_only=True)
            except Exception:
                matches = []
            for w in matches:
                try:
                    if w.is_minimized():
                        w.restore()
                    w.set_focus()
                    time.sleep(0.5)
                    return w
                except Exception:
                    continue
            time.sleep(0.5)
        return None

    def open_app(self, name: str):
        """Open an app through the Start menu search, like a human would."""
        pyautogui.press("win")
        time.sleep(1.0)
        self.type_text(name)
        time.sleep(1.5)
        pyautogui.press("enter")


class Elements:
    """Reads the list of buttons/fields Windows knows about (UI Automation)."""

    def __init__(self):
        self.desk = Desktop(backend="uia")

    def _roots(self):
        roots = []
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        try:
            roots.append(("window", self.desk.window(handle=hwnd).wrapper_object()))
        except Exception:
            pass
        try:
            roots.append(("taskbar", self.desk.window(class_name="Shell_TrayWnd").wrapper_object()))
        except Exception:
            pass
        return roots

    def list(self, limit: int = 400):
        """
        Every named, visible element in the active window + the taskbar.
        `limit` applies to each of the two separately, so a huge window
        (like VS Code) can't push the taskbar out of the list.
        """
        items = []
        for where, root in self._roots():
            try:
                descendants = root.descendants()
            except Exception:
                continue
            start = len(items)
            for el in descendants:
                if len(items) - start >= limit:
                    break
                info = el.element_info
                name = (info.name or "").strip()
                if not name:
                    continue
                r = info.rectangle
                if r.width() <= 0 or r.height() <= 0 or r.right <= 0 or r.bottom <= 0:
                    continue
                items.append({
                    "id": len(items),
                    "name": name[:80],
                    "type": info.control_type,
                    "where": where,
                    "rect": (r.left, r.top, r.right, r.bottom),
                    "x": (r.left + r.right) // 2,
                    "y": (r.top + r.bottom) // 2,
                })
        return items

    def find(self, query: str):
        """Elements whose name contains `query`, best match first."""
        q = query.lower()
        matches = [e for e in self.list() if q in e["name"].lower()]
        matches.sort(key=lambda e: (e["name"].lower() != q, len(e["name"])))
        return matches


if __name__ == "__main__":
    hands, els = Hands(), Elements()
    print("SAFETY: move the mouse into any screen corner to stop instantly.\n")

    # --- Test 1: what does Windows say is on the taskbar? ---
    print("Reading the taskbar...")
    t = time.time()
    taskbar = [e for e in els.list() if e["where"] == "taskbar"]
    for e in taskbar:
        print(f"  {e['type']:<12} {e['name']:<45} at ({e['x']}, {e['y']})")
    print(f"({len(taskbar)} elements in {time.time() - t:.1f} s)")

    # --- Test 2: find by name, move there, ask before clicking ---
    print("\nType part of a name from the list above (e.g. Démarrer, Rechercher).")
    while True:
        q = input("\nFind (Enter to skip): ").strip()
        if not q:
            break
        found = els.find(q)
        if not found:
            print("No match.")
            continue
        e = found[0]
        print(f"Best match: {e['name']} ({e['type']}) at ({e['x']}, {e['y']})")
        hands.move(e["x"], e["y"])
        if input("Mouse is on it. Click? (y/n): ").strip().lower().startswith("y"):
            hands.click(e["x"], e["y"])

    # --- Test 3: open Notepad and type (accents included) ---
    if input("\nOpen Notepad and type a test line? (y/n): ").strip().lower().startswith("y"):
        print("1. Starting Notepad...")
        subprocess.Popen(["notepad.exe"])

        print("2. Waiting for its window (up to 15 s)...")
        win = hands.focus_window(r".*(Bloc-notes|Notepad).*")
        if win is None:
            print("   Notepad window never appeared. Is it open behind another window?")
        else:
            print(f"   Found and focused: '{win.window_text()}'")

            print("3. New empty tab (Ctrl+N), so we never touch your files...")
            hands.hotkey("ctrl", "n")
            time.sleep(1)
            hands.focus_window(r".*(Bloc-notes|Notepad).*", timeout=5)

            print("4. Typing...")
            hands.type_text("Bonjour ! Typed by my voice agent - é à ç ✓")
            print("Done. Close Notepad without saving.")