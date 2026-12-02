"""
Step 5 - The agent's BRAIN  (version 2, after the first real tests)
The loop that ties everything together:

    LOOK  -> active window, open windows, list of buttons (UI Automation)
             (+ a screenshot when the model asks for one with "look")
    THINK -> Qwen3-VL 4B picks ONE next action, as JSON
    ACT   -> the hands do it (asking first if it looks sensitive)
    repeat until the model says "done"

Run it:
    python brain.py                      type your tasks (easiest for testing)
    python brain.py --voice              speak your tasks, hear the answers
    python brain.py --always-screenshot  send a screenshot every step (slower)

SAFETY: slam the mouse into any screen corner to stop instantly.
"""
import ctypes
import json
import re
import sys
import threading
import time

import requests
from pywinauto import Desktop

from vision import OLLAMA_URL, ScreenVision  # also applies the DPI fix
from hands import Elements, Hands
import files  # Step 7: direct file actions
import draw   # Step 9: drawing
import volume # exact volume control
import gmail  # Step 10: email through Gmail in your browser

# Set by the interface's Cancel button: the running task stops at its next step.
CANCEL = threading.Event()


def is_agent_window(hwnd, agent_hwnd) -> bool:
    """agent_hwnd can be one window handle or a set of them (terminal + interface)."""
    if isinstance(agent_hwnd, (set, frozenset, list, tuple)):
        return hwnd in agent_hwnd
    return hwnd == agent_hwnd


def is_cancel(said: str) -> bool:
    """'..., cancel' or 'never mind' -> True. Only at the END, so a task like
    'search for cancel culture' isn't cancelled by accident... mostly."""
    said = said.lower().strip(" .!?,")
    return any(said == w or said.endswith(" " + w) or said.endswith("," + w)
               for w in CANCEL_WORDS)


MODEL = "qwen3-vl:4b-instruct-q4_K_M"
MAX_STEPS = 15
MAX_WINDOW_ELEMENTS = 100  # Paint's toolbar alone has ~90 buttons
MAX_TASKBAR_ELEMENTS = 25
MAX_TEXT_ELEMENTS = 15

# Element types worth showing the model (things you can click or type into)
INTERACTIVE = {
    "Button", "Edit", "MenuItem", "ListItem", "TabItem", "Hyperlink",
    "CheckBox", "ComboBox", "Document", "TreeItem", "SplitButton", "RadioButton",
}

# Words that make an action "sensitive" -> the agent must ask first.
# French too, because your Windows is in French.
SENSITIVE_WORDS = [
    "delete", "supprimer", "remove", "send", "envoyer", "pay", "payer",
    "buy", "acheter", "purchase", "commander", "submit", "soumettre", "uninstall",
    "désinstaller", "format", "shutdown", "arrêter", "éteindre", "sign out",
    "déconnexion", "transfer", "virement", "password", "mot de passe",
    "end task", "fin de tâche", "terminer la tâche", "end process",
    "close", "fermer", "don't save", "ne pas enregistrer",
]
SENSITIVE_KEYS = {"delete", "suppr"}
# Global media keys: safe from any window (they never type into anything)
MEDIA_KEYS = {"volumeup", "volumedown", "volumemute", "playpause", "nexttrack",
              "prevtrack", "stop"}
SENSITIVE_HOTKEYS = [{"alt", "f4"}, {"shift", "delete"}, {"ctrl", "w"},
                     {"win", "r"},                     # Run box: can launch anything
                     {"ctrl", "shift", "esc"},         # Task Manager
                     {"ctrl", "alt", "delete"}, {"ctrl", "alt", "del"}]

# Paint's own shape tools: the model kept clicking these instead of using
# "draw", so in Paint they are hidden from it (and blocked if clicked anyway).
PAINT_SHAPE_BUTTONS = {
    "trait", "courbe", "ovale", "rectangle", "rectangle arrondi", "polygone", "triangle",
    "triangle rectangle", "losange", "pentagone", "hexagone", "flèche droite",
    "flèche gauche", "flèche haut", "flèche bas", "étoile à 4 branches",
    "étoile à 5 branches", "étoile à 6 branches", "bulle rectangulaire à coins arrondis",
    "légende ovale", "pensées", "cœur", "éclair", "contour de la forme",
    "remplissage de la forme", "line", "curve", "oval", "heart", "star"}

SYSTEM_PROMPT = """You control a Windows 11 computer to complete the user's TASK.
The interface is in French: "Démarrer" = Start, "Rechercher" = Search, "Fichier" = File,
"Enregistrer" = Save, "Fermer" = Close, "Bloc-notes" = Notepad, "Calculatrice" = Calculator.

Each turn you receive: the TASK, the ACTIVE WINDOW, the OPEN WINDOWS, a numbered list
of ELEMENTS on screen, and your PREVIOUS ACTIONS with their results.

Reply with exactly ONE JSON object and nothing else:
{"thought": "<one short sentence>", "step": <number of the PLAN step this is for>,
 "action": "<action name>", ...extra fields}

Actions:
{"action": "open_app", "name": "<app name>"}        start an app that is NOT open yet
{"action": "switch_to", "name": "<word from an OPEN WINDOWS title>"}
{"action": "close_window", "name": "<word from an OPEN WINDOWS title>"}
{"action": "click", "id": <id>, "name": "<the element's name>"}
{"action": "double_click", "id": <id>, "name": "<the element's name>"}
{"action": "type", "text": "<text>"}                types into the ACTIVE WINDOW
{"action": "press", "key": "<key>"}                 enter, tab, esc, backspace, up, down,
                                                    volumeup, volumedown, volumemute,
                                                    playpause, nexttrack, prevtrack
{"action": "draw", "shape": "<shape>", "size": "small|medium|large", "where": "center",
 "tool": "pencil|brush", "fill": false}
   draws in the blank white area (e.g. Paint's canvas). Shapes: circle, square,
   rectangle, triangle, star, heart, house, smiley, sun, flower, tree, spiral,
   wave, line, cat. where: center, left, right, top, bottom, top-left, top-right,
   bottom-left, bottom-right
{"action": "drag", "from_id": <id>, "to_id": <id>}  drag one element onto another
{"action": "wait", "seconds": 2}                    wait for something to load
{"action": "screenshot"}                            save a picture of the screen
{"action": "volume", "level": 32}                   set the volume exactly (0-100)
{"action": "volume", "change": -10}                 or change it, or {"mute": true}
{"action": "email_draft", "to": "<address>", "subject": "<subject>", "body": "<text>",
 "attachments": ["<file name or full path>"]}       new Gmail message, filled in, NOT sent
{"action": "email_send"}                            send that draft (the user is asked first)
{"action": "hotkey", "keys": ["ctrl", "a"]}
{"action": "scroll", "amount": -5}                  negative = down
{"action": "right_click", "id": <id>, "name": "<the element's name>"}
{"action": "look"}                                  get a screenshot next turn
{"action": "create_file", "folder": "<folder>", "name": "<file name>", "text": "<optional content>", "open": true}
{"action": "open_file", "folder": "<folder>", "name": "<file name>"}
{"action": "open_folder", "folder": "<folder>"}
{"action": "list_folder", "folder": "<folder>"}
{"action": "find_files", "query": "<part of the name>"}  search your folders
{"action": "open_file", "path": "<full path from find_files>"}
   (folder is ONE name: Pictures (= Images), Documents, Desktop (= Bureau),
    Downloads (= Téléchargements), Music, Videos, a subfolder name, or a full path)
   create_file with "open": true creates AND opens the file in one action.
{"action": "done", "message": "<short summary for the user>"}

Rules:
1. ONE action per reply.
2. Element ids change EVERY turn. Only use ids from the CURRENT list, and copy the
   element's name exactly.
3. If the app is in OPEN WINDOWS, use switch_to. If not, use open_app.
   Do not click taskbar icons to open or switch apps.
4. Only type after the right app is the ACTIVE WINDOW.
5. To REPLACE text, first hotkey ["ctrl", "a"], then type the new text.
6. To close an app, use close_window.
7. Prefer the keyboard over many clicks. In Calculator, type the whole
   expression (e.g. "12*7") then press enter. In a search box, type then press enter.
8. "Text" elements show what is written on screen (e.g. the Calculator display).
   Read them to check your work. In your done message, quote the result exactly
   as the Text element shows it. If it is wrong, fix it instead of replying done.
   Every action must include all its fields: "type" always needs "text".
9. If the TASK does not say which app to use and the ACTIVE WINDOW is not a
   sensible place, reply done with a message asking the user which app they mean.
   Never type into a terminal (Invite de commandes, PowerShell, Terminal) unless
   the TASK explicitly asks for it.
10. As soon as every part of the TASK is done, reply done. Never do anything the
   TASK did not ask for.
11. For files and folders ALWAYS use create_file / open_file / open_folder /
   list_folder / find_files. Never use right-click menus to create files.
   Never type or press keys in File Explorer: it opens files by accident.
12. To draw: open Paint (open_app "Paint"), click the colour button you want
   (Paint's names: "Rouge", "Bleu indigo", "Vert", "Jaune", "Noir"...; the
   current colour shows as "Couleur 1 : <name>"), then use draw. For a coloured-in shape use
   "fill": true. Never try to draw with clicks, and never click Paint's own
   shape buttons (Rectangle, Ellipse...) before draw: draw picks its own tool.
   Music keys (playpause, nexttrack...) work from any window.
13. For the volume, always use the volume action (it knows the real level).
   Never click the taskbar's volume button.
14. To close an app use close_window. Never use Task Manager or Ctrl+Alt+Del.
15. To open a website in the user's OWN browser (Opera, Chrome, Firefox...):
   switch_to or open_app the browser, hotkey ["ctrl", "l"], type the address,
   press enter.
16. For emails ALWAYS use email_draft, then email_send ONLY if the TASK says to
   send. Never click Gmail's buttons or type into Gmail yourself."""


# ---------------------------------------------------------------- LOOK
def foreground_hwnd() -> int:
    return ctypes.windll.user32.GetForegroundWindow()


def window_title(hwnd: int) -> str:
    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value or "(unknown)"


def open_windows(agent_hwnd: int):
    """Titles of the normal app windows that are open (not the agent's own)."""
    titles = []
    for w in Desktop(backend="uia").windows(visible_only=True):
        try:
            if is_agent_window(w.handle, agent_hwnd):
                continue
            t = w.window_text().strip()
            if t and t not in ("Program Manager", "Barre des tâches", "Taskbar"):
                titles.append(t)
        except Exception:
            pass
    return titles[:15]


def observe(els: Elements, agent_hwnd: int):
    """Returns (active title, open windows, elements text, {id: element})."""
    all_items = els.list()
    window = [e for e in all_items if e["where"] == "window" and e["type"] in INTERACTIVE]
    # Same name twice (Paint lists every shape as a ListItem AND a Button):
    # keep one, so the list isn't full of duplicates and nothing gets cut off.
    seen, unique = set(), []
    for e in window:
        if e["name"] not in seen:
            seen.add(e["name"])
            unique.append(e)
    window = unique
    if "paint" in window_title(foreground_hwnd()).lower():
        window = [e for e in window if e["name"].lower() not in PAINT_SHAPE_BUTTONS]
    # Text elements let the model READ the screen (e.g. the Calculator display
    # "L'affichage est 84") so it can check its own work.
    texts = [e for e in all_items if e["where"] == "window" and e["type"] == "Text"]
    taskbar = [e for e in all_items if e["where"] == "taskbar" and e["type"] in INTERACTIVE]

    hwnd = foreground_hwnd()
    if is_agent_window(hwnd, agent_hwnd):
        window, texts = [], []  # never show the agent its own terminal
    chosen = texts[:MAX_TEXT_ELEMENTS] + window[:MAX_WINDOW_ELEMENTS] + taskbar[:MAX_TASKBAR_ELEMENTS]

    mapping, lines = {}, []
    for i, e in enumerate(chosen):
        mapping[i] = e
        lines.append(f"[{i}] {e['type']} \"{e['name'][:50]}\" ({e['where']})")

    title = window_title(hwnd)
    if is_agent_window(hwnd, agent_hwnd):
        title = "(the agent's own terminal - do not type here)"
    return title, open_windows(agent_hwnd), "\n".join(lines), mapping


# ---------------------------------------------------------------- THINK
def ask_model(system: str, user: str, max_tokens: int = 200) -> str:
    """One text-only question to the model."""
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "stream": False,
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens},
    }
    r = requests.post(OLLAMA_URL, json=payload, timeout=180)
    r.raise_for_status()
    return r.json()["message"]["content"].strip()


PLAN_PROMPT = """You plan tasks for an agent that controls a Windows 11 computer
(French interface: Calculatrice = Calculator, Bloc-notes = Notepad).

The FIRST line of your reply must be the mode:
MODE: BROWSER  (unless the task names Opera, Chrome, Firefox or Brave, see below)
               if the task needs a website or the internet (search, look up,
               weather, news, YouTube, Wikipedia, any website or URL), or is
               about the browser itself (close the browser, close a tab)
MODE: DESKTOP  for everything else (apps like Notepad, Calculator, files, windows).
               "On the computer", "on my PC", "in my files" mean DESKTOP.

Then write a short numbered plan of 2 to 6 steps. Each step is ONE simple action.
Browser steps: search for something, open a result, click a link, type in a
field, read the answer from the page.
File steps (always prefer these for files and folders): create file
<name> in <folder>, open file <name> in <folder>, open folder <folder>,
list folder <folder>, find files <words> (search the computer).
Never plan right-click menus or typing in File Explorer.
Creating a file and opening it is ONE step: "Create and open file <name> in <folder>".
Desktop steps:
open or switch to an app, type some text, press a key, click a named button,
close a window, draw a <shape> (in Paint), drag something, take a screenshot,
change the volume or pause/play music (media keys, no app needed).
Prefer the keyboard: type a whole number or a whole calculation in one step,
then press enter. Never click digits one by one.
To open an app, the step is simply "Open <app name>". Never use Win+R.
Only add "Press Enter" when it submits something (Calculator, a search box,
an address bar). Never add it after typing text in Notepad or a document.
Plan ONLY what the task asks: never add apps, text or steps the TASK does not
mention. Never add saving, naming, closing or moving steps unless the TASK says so.
Drawing in Paint is: "Open Paint", "Click the colour <name>" (if a colour is
asked), "Draw a <shape>" (add "filled" if asked). Never plan Paint's shape buttons.
The volume is one step: "Set the volume to <n>%" or "Change the volume by <n>%".
Closing an app is one step: "Close <app>". Never plan Task Manager or Ctrl+Alt+Del.
An email is MODE: DESKTOP with 1 or 2 steps: "Draft the email to <address>
(subject, message, attachments)" and, only if the TASK says send, "Send the email".
If the TASK names the user's own browser (Opera, Chrome, Firefox, Brave), they
want THAT browser: MODE: DESKTOP, steps "Open <browser>", "Press Ctrl+L",
"Type <web address>", "Press Enter". Without a browser name, websites are
MODE: BROWSER (the agent's own browser).
Plain text, no explanations.
If the TASK is not a clear computer instruction (for example "good", "thanks",
"okay", "quick", a single word, or words that make no sense together), reply
with exactly: NONE"""


# ---------------------------------------------------------------- PLAN TRACKING
# Plan steps that need a real action (unlike "read the answer").
ACTION_VERBS = ("close", "ferm", "type", "write", "click", "open", "search", "find",
                "draw", "drag", "screenshot", "volume", "pause", "mute",
                "draft", "send", "email", "mail",
                "press", "go to", "switch", "calculate", "scroll")


def plan_steps(plan: str):
    """'1. Open Wikipedia' lines -> [(1, 'Open Wikipedia'), ...]"""
    return [(int(m.group(1)), m.group(2).strip())
            for m in re.finditer(r"^\s*(\d+)[.)]\s*(.+)$", plan, re.MULTILINE)]


def step_number(action):
    """The plan step the model says this action is for, or None."""
    try:
        return int(action.get("step"))
    except (TypeError, ValueError):
        return None


def first_done_too_early(plan: str, actions_done: int):
    """'done' as the very first action, while the plan has real steps -> refuse."""
    if actions_done:
        return None
    for n, text in plan_steps(plan):
        if any(v in text.lower() for v in ACTION_VERBS):
            return n, text
    return None


def unfinished_step(plan: str, last_step):
    """
    First plan step AFTER the last one worked on that still needs an action.
    Checked in code when the model says "done" - small models forget the
    last steps, and the checker model doesn't always notice.
    """
    if last_step is None:  # the model never told us step numbers: can't check
        return None
    for n, text in plan_steps(plan):
        if re.fullmatch(r"\W*press\s+(the\s+)?enter\W*.*", text.lower()) and len(text) < 40:
            continue  # usually already done by "type" with "enter": true
        if n > last_step and any(v in text.lower() for v in ACTION_VERBS):
            return n, text
    return None


def make_plan(task: str) -> str:
    # The planner sees ONLY the task. When it also saw the open windows,
    # it invented tasks from them (e.g. a "Thank you" became 8 steps).
    return ask_model(PLAN_PROMPT, f"TASK: {task}", max_tokens=150)


VERIFY_PROMPT = """You check whether a computer task was really completed.
You are given the task and the text currently shown on screen.
Judge from the TEXT ON SCREEN and the OPEN WINDOWS, not from what the agent claims.
Some results can't be seen on screen: the volume, music, saved or created
files, screenshots. For those, trust the result written in ACTIONS TAKEN.
A button that was clicked often disappears afterwards (e.g. "Skip"): if
ACTIONS TAKEN shows the click worked, that is fine.
A closed app is no longer in OPEN WINDOWS: that means closing worked.
For calculations, work out the correct answer yourself and compare.
If the agent gives an answer (AGENT'S ANSWER), it must be supported by the
TEXT ON SCREEN; an answer that is not on screen is NOT ok.
Reply with JSON only: {"ok": true or false, "reason": "<one short sentence>"}"""


def verify(task: str, title: str, screen_text: str, history, claim: str = "",
           windows=None):
    """Second opinion when the agent says done. Returns (ok, reason)."""
    user = (
        f"TASK: {task}\n\nACTIVE WINDOW: {title}\n\n" +
        ("OPEN WINDOWS:\n" + ("\n".join(f"- {w}" for w in windows) or "(none)") + "\n\n"
         if windows is not None else "") +
        f"TEXT ON SCREEN:\n{screen_text or '(none)'}\n\n"
        "ACTIONS TAKEN:\n" + "\n".join(history[-8:]) + "\n\n" +
        (f"AGENT'S ANSWER: {claim}\n\n" if claim else "") +
        "Was the TASK completed correctly?"
    )
    reply = ask_model(VERIFY_PROMPT, user, max_tokens=80)
    result = parse_json(reply)
    if result is None or "ok" not in result:
        return True, "could not check"  # don't block forever on a bad reply
    return bool(result.get("ok")), str(result.get("reason", ""))


def decide(eyes, task, plan, title, windows, elements_text, history, img):
    user_text = (
        f"TASK: {task}\n\n"
        f"PLAN:\n{plan}\n\n"
        f"ACTIVE WINDOW: {title}\n\n"
        "OPEN WINDOWS:\n" + ("\n".join(f"- {w}" for w in windows) or "(none)") + "\n\n"
        f"ELEMENTS:\n{elements_text or '(none)'}\n\n"
        "PREVIOUS ACTIONS:\n" + ("\n".join(history[-8:]) if history else "none") +
        "\n\nFollow the PLAN. Which plan step are you on? Give the next action, "
        "or done if every plan step is finished. JSON only."
    )
    msg = {"role": "user", "content": user_text}
    if img is not None:
        msg["images"] = [eyes._encode(img)]
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, msg],
        "stream": False,
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 200},
    }
    r = requests.post(OLLAMA_URL, json=payload, timeout=180)
    r.raise_for_status()
    return r.json()["message"]["content"].strip()


def parse_json(reply: str):
    """The first {...} object in a reply, or None."""
    reply = re.sub(r"```(?:json)?", "", reply)
    start, end = reply.find("{"), reply.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(reply[start:end + 1])
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def parse_action(reply: str):
    data = parse_json(reply)
    return data if data and "action" in data else None


# ---------------------------------------------------------------- SAFETY
def names_match(said: str, real: str) -> bool:
    """Did the model click the element it THINKS it's clicking?"""
    said, real = said.lower().strip(), real.lower().strip()
    if not said:
        return True  # model gave no name; nothing to check
    return said[:25] in real or real[:25] in said


TERMINAL_WORDS = ["invite de commandes", "command prompt", "powershell",
                  "terminal", "cmd.exe", "windows terminal"]


def sensitivity(action, mapping, title=""):
    """Returns a reason string if the action is sensitive, else None."""
    kind = action.get("action")
    if kind == "email_send":  # an email can't be unsent: ALWAYS ask, reading it back
        return "send this email: " + gmail.summary()
    file_reason = files.sensitivity(action)
    if file_reason:
        return file_reason
    # Typing in a terminal or the Run box can RUN COMMANDS -> always ask first
    is_terminal = any(w in title.lower() for w in TERMINAL_WORDS)
    is_run_box = title.strip().lower() in ("exécuter", "run")
    media = kind == "press" and str(action.get("key", "")).lower() in MEDIA_KEYS
    if kind in ("type", "press", "hotkey") and (is_terminal or is_run_box) and not media:
        what = f"type '{action.get('text', '')}'" if kind == "type" else "press keys"
        return f"{what} in the terminal '{title}', which could run a command"
    if kind == "close_window":
        return f"close the window '{action.get('name', '')}', unsaved work could be lost"
    if kind in ("click", "double_click", "right_click"):
        el = mapping.get(action.get("id"))
        name = (el or {}).get("name", "").lower()
        if any(w in name for w in SENSITIVE_WORDS):
            return f"click on '{el['name']}'"
    if kind == "type":
        text = str(action.get("text", "")).lower()
        if any(w in text for w in ("password", "mot de passe")):
            return "type something that looks like a password"
    if kind == "drag" and any(w in title.lower() for w in
                              ("explorateur de fichiers", "file explorer")):
        return "drag in File Explorer, which MOVES files"
    if kind == "drag":
        names = " ".join(str((mapping.get(action.get(k)) or {}).get("name", "")).lower()
                         for k in ("from_id", "to_id"))
        if any(w in names for w in ("corbeille", "recycle bin", "trash")):
            return "drag something to the Recycle Bin"
    if kind == "press" and str(action.get("key", "")).lower() in SENSITIVE_KEYS:
        return "press Delete"
    if kind == "hotkey":
        keys = {str(k).lower() for k in action.get("keys", [])}
        if keys in SENSITIVE_HOTKEYS:
            return f"press {' + '.join(action['keys'])}"
    return None


# ---------------------------------------------------------------- ACT
def execute(action, mapping, hands: Hands, agent_hwnd: int) -> str:
    """Do the action. Returns a short result string for the history."""
    kind = action.get("action")

    # Reject actions with missing fields, so the model learns and retries
    # (an empty "type" used to be reported as "typed" and confused it).
    required = {"click": "id", "double_click": "id", "right_click": "id",
                "create_file": "name", "find_files": "query", "open_folder": "folder",
                "list_folder": "folder", "draw": "shape", "drag": "from_id",
                "email_draft": "to", "type": "text", "press": "key",
                "hotkey": "keys", "open_app": "name", "switch_to": "name",
                "close_window": "name"}
    field = required.get(kind)
    if kind == "open_file" and not (action.get("name") or action.get("path")):
        return "ERROR: 'open_file' needs a \"path\" or a \"folder\" and \"name\"."
    if field and action.get(field) in (None, "", []):
        return f"ERROR: '{kind}' needs a \"{field}\" field. Nothing was done."

    try:
        media = kind == "press" and str(action.get("key", "")).lower() in MEDIA_KEYS
        if media:
            hands.press(str(action["key"]).lower())
            return "pressed"

        if kind in ("type", "press", "hotkey") and is_agent_window(foreground_hwnd(), agent_hwnd):
            return ("ERROR: the active window is the agent's own terminal. "
                    "Use open_app or switch_to first.")

        if kind in ("type", "press") and any(
                w in window_title(foreground_hwnd()).lower()
                for w in ("explorateur de fichiers", "file explorer")):
            return ("ERROR: typing in File Explorer selects and OPENS files by accident. "
                    "Nothing was done. Use find_files / open_file / open_folder instead.")

        if kind in files.FILE_ACTIONS:
            return files.run(action)

        if kind == "draw":
            if is_agent_window(foreground_hwnd(), agent_hwnd):
                return "ERROR: the agent's own window is in front. Open or switch to Paint first."
            return draw.draw(action["shape"], action.get("size", "medium"),
                             action.get("where", "center"), action.get("tool", "pencil"),
                             bool(action.get("fill", False)))

        if kind == "drag":
            a, b = mapping.get(action.get("from_id")), mapping.get(action.get("to_id"))
            if a is None or b is None:
                return "ERROR: from_id and to_id must both be ids from the current list"
            hands.drag(a["x"], a["y"], b["x"], b["y"])
            return f"dragged '{a['name']}' onto '{b['name']}'"

        if kind == "wait":
            time.sleep(min(max(float(action.get("seconds", 1)), 0.5), 10))
            return "waited"

        if kind == "email_draft":
            att = action.get("attachments") or []
            att = [att] if isinstance(att, str) else att
            return gmail.draft(hands, action["to"], str(action.get("subject", "")),
                               str(action.get("body", "")), att)
        if kind == "email_send":
            return gmail.send(hands)

        if kind == "volume":
            return volume.set_volume(action.get("level"), action.get("change"),
                                     action.get("mute"))

        if kind in ("click", "double_click", "right_click"):
            el = mapping.get(action.get("id"))
            if (el and el["name"].lower() in PAINT_SHAPE_BUTTONS
                    and "paint" in window_title(foreground_hwnd()).lower()):
                return ('ERROR: do not click Paint\'s shape buttons. Click the colour, then '
                        'use {"action": "draw", "shape": "<shape>", "fill": true}.')
            el = mapping.get(action.get("id"))
            if el is None:
                return f"ERROR: id {action.get('id')} is not in the current list"
            if not names_match(str(action.get("name", "")), el["name"]):
                return (f"ERROR: id {action['id']} is '{el['name']}', not "
                        f"'{action.get('name')}'. Ids changed - use the current list."
                        + suggest(action.get("name", ""), [(i, e["name"]) for i, e in mapping.items()]))
            hands.click(el["x"], el["y"], double=(kind == "double_click"),
                        button="right" if kind == "right_click" else "left")
            return f"clicked '{el['name']}'"

        if kind in ("switch_to", "close_window"):
            name = str(action.get("name", "")).strip()
            # The model sometimes copies the TASKBAR button's name:
            # "Paint - 1 fenêtre en cours d’exécution épinglé" -> "Paint"
            name = re.sub(r"\s*-\s*\d+\s+(fen[eê]tres?|running window).*$", "", name,
                          flags=re.IGNORECASE)
            name = re.sub(r"\s+(épinglé|pinned)$", "", name, flags=re.IGNORECASE).strip()
            win = hands.focus_window(f"(?i).*{re.escape(name)}.*", timeout=3) if name else None
            if win is None:
                return (f"ERROR: no open window matches '{name}'. If the app is not "
                        "open, use open_app instead.")
            if kind == "close_window":
                hands.hotkey("alt", "f4")
                time.sleep(1.0)
                return f"closed '{name}'"
            return f"switched to '{win.window_text()}'"

        if kind == "type":
            hands.type_text(str(action.get("text", "")))
            return "typed"
        if kind == "press":
            hands.press(str(action.get("key", "enter")).lower())
            return "pressed"
        if kind == "hotkey":
            hands.hotkey(*[str(k).lower() for k in action.get("keys", [])])
            return "pressed"
        if kind == "open_app":
            hands.open_app(str(action.get("name", "")))
            time.sleep(2.0)
            return f"opened (active window is now '{window_title(foreground_hwnd())}')"
        if kind == "scroll":
            hands.scroll(int(action.get("amount", -5)))
            return "scrolled"
        if kind == "look":
            return "screenshot will be attached next turn"
        return (f"ERROR: unknown action '{kind}'. Valid actions: open_app, switch_to, "
                "close_window, click, double_click, right_click, type, press, hotkey, "
                "scroll, look, create_file, open_file, open_folder, list_folder, find_files, "
                "draw, drag, wait, screenshot, done")
    except Exception as exc:  # report errors back to the model instead of crashing
        return f"ERROR: {exc}"


# ---------------------------------------------------------------- THE LOOP
def suggest(name, items) -> str:
    """' Did you mean: [7] "Tulip"' - elements whose label matches what the model meant."""
    words = [w for w in re.findall(r"\w+", str(name).lower()) if len(w) > 2]
    hits = [(i, label) for i, label in items
            if words and any(w[:5] in str(label).lower() for w in words)][:4]
    return (" Did you mean: " + ", ".join(f'[{i}] "{label[:40]}"' for i, label in hits)
            if hits else "")


def progress_key(action):
    """
    Identity of a "progress" action (one that should only ever happen once per
    task), or None. File actions are keyed by the real path, so "Images" and
    "Pictures" count as the same folder.
    """
    kind = action.get("action")
    if kind in ("create_file", "open_file", "open_folder"):
        folder, path = files._target(action)
        return (kind, path or folder) if folder else None
    if kind == "open_app":
        return (kind, str(action.get("name", "")).strip().lower())
    if kind in ("email_draft", "email_send"):  # never prepare or send twice
        return (kind,)
    return None


def screen_text(mapping) -> str:
    """The Text elements currently on screen, e.g. the Calculator display."""
    return "\n".join(e["name"] for e in mapping.values()
                     if e["type"] == "Text" and e["where"] == "window")


# ---------------------------------------------------------------- SHORTCUTS
# Simple, common commands are recognised in code: instant and always right.
# (The model kept clicking the taskbar's volume button instead of "volume".)
_NUM = r"(\d{1,3})\s*(?:%|percent|pour\s*cent)?"


def fast_path(task: str):
    """(description, function) for a simple command, or None."""
    t = task.lower().strip(" .!?")
    if len(t.split()) > 12 or re.search(r"\b(and|then|puis|et)\b", t):
        return None  # several things to do: let the planner handle it
    m = re.search(r"volume\b.*?\b(?:to|at|à)\s+" + _NUM, t) or \
        re.search(r"\b(?:set|put)\b.*?\b(?:to|at)\s+" + _NUM + r".*\bvolume", t)
    if m and "volume" in t:
        lvl = int(m.group(1))
        return f"set the volume to {lvl}%", lambda: volume.set_volume(level=lvl)
    up = re.search(r"\b(increase|raise|turn up|louder|volume up|augmente)", t)
    down = re.search(r"\b(decrease|lower|turn down|quieter|volume down|baisse)", t)
    if (up or down) and ("volume" in t or "sound" in t or "louder" in t or "quieter" in t):
        by = re.search(r"\bby\s+" + _NUM, t)
        amt = int(by.group(1)) if by else 10
        amt = amt if up else -amt
        return f"change the volume by {amt:+d}%", lambda: volume.set_volume(change=amt)
    if re.search(r"\bunmute\b", t):
        return "unmute", lambda: volume.set_volume(mute=False)
    if re.search(r"\bmute\b", t) and "unmute" not in t:
        return "mute", lambda: volume.set_volume(mute=True)
    if re.search(r"\b(next|skip)\b.*\b(song|track|music)\b", t):
        return "next track", lambda: (hands_press("nexttrack"), "skipped to the next track")[1]
    if re.search(r"\b(previous|last)\b.*\b(song|track)\b", t):
        return "previous track", lambda: (hands_press("prevtrack"), "went back a track")[1]
    if re.fullmatch(r"(pause|play|resume)( (the )?(music|song|video|track))?", t):
        return "play/pause", lambda: (hands_press("playpause"), "pressed play/pause")[1]
    if re.search(r"\b(take|make|grab)\b.*\bscreenshot\b|capture d.écran", t):
        return "screenshot", lambda: files.run({"action": "screenshot"})
    return None


def hands_press(key):
    import pyautogui
    pyautogui.press(key)


# Actions whose result already proves success (the checker can't see them on screen)
SELF_VERIFYING = {"volume", "screenshot", "create_file", "list_folder", "find_files",
                  "email_draft", "email_send"}


def run_task(task, eyes, els, hands, speak, confirm, agent_hwnd, always_screenshot=False):
    shortcut = fast_path(task)
    if shortcut:
        what, run = shortcut
        print(f"SHORTCUT: {what}")
        result = run()
        print(f"Result: {result}")
        speak(("Done: " + result) if not result.startswith("ERROR") else
              "Sorry, that didn't work. " + result)
        return

    history = []
    last_ok = None  # (kind, result) of the last successful action
    want_screenshot = always_screenshot
    rejections = 0
    last_step, nagged = None, set()
    actions_done = 0
    done_progress, blocked = set(), 0  # finished 'progress' actions, never redone

    # 1) PLAN first - much easier for a small model than improvising
    if len(re.findall(r"\w+", task)) < 2:  # "Quick!" - most likely misheard
        speak("I didn't catch a task there. Could you say it again?")
        return

    t = time.time()
    plan = make_plan(task)
    print(f"\nPLAN ({time.time() - t:.1f} s):\n{plan}")
    if plan.strip().upper().startswith("NONE") or plan.strip().upper().endswith("NONE"):
        speak("I didn't catch a task there. Could you say it again?")
        return

    # Web task? Hand it to the browser agent (Step 6)
    if re.search(r"MODE:\s*BROWSER", plan, re.IGNORECASE):
        from browser import run_web_task  # imported only when needed
        return run_web_task(task, plan, speak, confirm)

    for step in range(1, MAX_STEPS + 1):
        if CANCEL.is_set():
            speak("Okay, I stopped.")
            return
        print(f"\n--- Step {step} ---")
        title, windows, elements_text, mapping = observe(els, agent_hwnd)
        img = eyes.screenshot()[0] if want_screenshot else None
        print(f"Window: {title}  |  {len(mapping)} elements" + ("  |  +screenshot" if img else ""))

        t = time.time()
        reply = decide(eyes, task, plan, title, windows, elements_text, history, img)
        action = parse_action(reply)
        print(f"Brain ({time.time() - t:.1f} s): {reply}")

        if action is None:
            history.append(f"{step}. (invalid reply) -> ERROR: reply with one JSON object")
            continue

        if action["action"] == "done":
            pending = (first_done_too_early(plan, actions_done)
                       or unfinished_step(plan, last_step))
            if pending and pending[0] not in nagged:
                nagged.add(pending[0])
                n, text = pending
                print(f"Plan check: REJECTED - step {n} '{text}' not done yet")
                history.append(f"{step}. done -> REJECTED: plan step {n} \"{text}\" "
                               f"has not been done yet. Do it now (\"step\": {n}).")
                continue
            # 2) CHECK before believing "done" - unless the last action's own
            # result already proves it (volume, screenshot, created file...)
            if last_ok and last_ok[0] in SELF_VERIFYING:
                ok, why = True, f"confirmed by the action itself ({last_ok[1]})"
            else:
                seen = screen_text(mapping)
                ok, why = verify(task, title, seen, history, action.get("message", ""),
                                 windows)
            print(f"Check: {'OK' if ok else 'REJECTED'} - {why}")
            if ok:
                speak(action.get("message", "Done."))
                return
            rejections += 1
            if rejections >= 2:
                speak(f"I couldn't finish this correctly. {why}")
                return
            history.append(
                f"{step}. done -> REJECTED by the checker: {why} "
                "The task is NOT finished. Fix it (in Calculator, press esc to clear, "
                "then type the whole calculation and press enter)."
            )
            continue

        # Already did this exact "progress" step? Don't redo it (checked BEFORE
        # asking you, so you're never asked to overwrite the file it just made).
        key = progress_key(action)
        if key and key in done_progress:
            blocked += 1
            print(f"Result: already done - not repeated ({blocked})")
            if blocked >= 2:
                speak("I kept trying to redo steps that were already finished, so I "
                      "stopped. The task looks complete - please check.")
                return
            history.append(f"{step}. {action['action']} -> ALREADY DONE earlier, not "
                           "repeated. Go to the next PLAN step, or reply done if all "
                           "steps are finished.")
            continue

        reason = sensitivity(action, mapping, title)
        if reason and not confirm(f"I'm about to {reason}. Should I go ahead?"):
            speak("Okay, I won't do that. Stopping here.")
            return

        result = execute(action, mapping, hands, agent_hwnd)
        if not result.startswith("ERROR"):
            last_ok = (action["action"], result)
        if key and not result.startswith("ERROR"):
            done_progress.add(key)
        if not result.startswith("ERROR"):
            actions_done += 1
        if not result.startswith("ERROR") and step_number(action) is not None:
            last_step = max(last_step or 0, step_number(action))
        short = {k: v for k, v in action.items() if k != "thought"}
        history.append(f"{step}. {json.dumps(short, ensure_ascii=False)} -> {result}")
        print(f"Result: {result}")

        want_screenshot = always_screenshot or action["action"] == "look"

        # Repetition checks, on real actions only (not NOTE lines)
        actions = [h.split(". ", 1)[1] for h in history if not h.startswith("NOTE")]
        if len(actions) >= 3 and actions[-1] == actions[-2] == actions[-3]:
            speak("I seem to be stuck repeating the same thing, so I'm stopping.")
            return
        if len(actions) >= 2 and actions[-1] == actions[-2]:
            # repeated once: remind the model before it gets stuck
            history.append("NOTE: you just did the same action twice. It already "
                           "worked. If every plan step is finished, reply done.")

        time.sleep(1.0)  # let the screen update before looking again

    speak("I reached my step limit without finishing. Stopping here.")


# ---------------------------------------------------------------- MAIN
CANCEL_WORDS = ("cancel", "never mind", "nevermind", "forget it", "annuler", "laisse tomber")
QUIT_WORDS = {"quit", "exit", "stop", "goodbye", "bye", "that's all", "au revoir",
              "quits", "quid", "quitte", "quitter"}  # common mishearings of "quit"
THANKS = {"thanks", "thank you", "thank you very much", "merci", "merci beaucoup"}
CHITCHAT = THANKS | {"good", "great", "okay", "ok", "nice", "cool", "perfect",
                     "awesome", "well done", "good job", "bien", "super", "parfait"}
YES_WORDS = {"yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "oui", "go"}
NO_WORDS = {"no", "nope", "non", "stop", "cancel", "don't"}


if __name__ == "__main__":
    voice = "--voice" in sys.argv
    always_screenshot = "--always-screenshot" in sys.argv

    # The window you start the agent from (VS Code / terminal) is protected:
    # the agent will never type into it.
    agent_hwnd = foreground_hwnd()

    eyes = ScreenVision(model=MODEL, max_width=1280)
    els, hands = Elements(), Hands()

    if voice:
        from stt import SpeechToText
        from tts import TextToSpeech

        stt, tts = SpeechToText(model_size="base", device="cpu"), TextToSpeech()
        speak = tts.speak

        def confirm(question):
            speak(question + " Say yes or no.")
            heard = stt.listen()
            print(f"  (heard: {heard!r})")
            words = set(re.findall(r"[a-zà-ÿ']+", heard.lower()))
            return bool(words & YES_WORDS) and not (words & NO_WORDS)

        def get_task():
            speak("What should I do?")
            return stt.listen()
    else:
        def speak(text):
            print(f"\nAgent: {text}")

        def confirm(question):
            return input(f"\nAgent: {question} (y/n): ").strip().lower().startswith("y")

        def get_task():
            return input("\nTask (Enter to quit): ").strip()

    print("SAFETY: move the mouse into any screen corner to stop instantly.")
    while True:
        task = get_task()
        print(f"Task: {task!r}")
        said = task.lower().strip(" .!?,")
        if voice and len(said) < 2:
            speak("I didn't hear anything.")
            continue
        if not task or said in QUIT_WORDS:
            speak("Goodbye!")
            break
        if is_cancel(said):
            speak("Okay, cancelled.")
            continue
        if said in CHITCHAT:  # caught in code: never sent to the planner
            speak("You're welcome!" if said in THANKS else "Okay! What should I do next?")
            continue
        try:
            run_task(task, eyes, els, hands, speak, confirm, agent_hwnd, always_screenshot)
        except requests.exceptions.ConnectionError:
            speak("I can't reach the model. Is Ollama running?")
        except requests.exceptions.Timeout:
            speak("The model took too long to answer. Let's try again.")
        except KeyboardInterrupt:
            # Ctrl+C now cancels just this task (press it twice quickly to quit)
            speak("Task cancelled.")