"""
Step 10 - EMAIL through Gmail in your own browser (Opera)

Works like a person would, but with as little clicking as possible:
  1. a special Gmail address opens a NEW MESSAGE already filled in
     (to, subject, body) - no hunting for fields
  2. attachments: click "Joindre des fichiers", type the file's full path in
     the Windows "Ouvrir" box, wait until Gmail shows the file
  3. sending is a SEPARATE step that always asks you first, then presses
     Ctrl+Enter (Gmail's send shortcut) and looks for "Message envoyé"

(This file is called gmail.py, not email.py: "email" is a Python module name.)
"""
import os
import re
import time
from urllib.parse import quote

EMAIL_BROWSER = "Opera"  # your browser where Gmail is logged in

ATTACH_BUTTON = ["joindre des fichiers", "attach files", "joindre"]
SEND_BUTTON = ["envoyer", "send"]
SENT_NOTICE = ["message envoyé", "message sent", "envoi en cours", "sending"]

LAST_DRAFT = {}  # what was prepared, so "send" can read it back to you first


def clean_address(text: str) -> str:
    """'prof at school dot com' (as Whisper hears it) -> 'prof@school.com'."""
    t = str(text).strip().lower()
    t = re.sub(r"\s+(at|arobase)\s+", "@", t)
    t = re.sub(r"\s+(dot|point)\s+", ".", t)
    return t.replace(" ", "")


def valid_address(addr: str) -> bool:
    return re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}", addr) is not None


def _find(names, timeout=10.0):
    """Wait for an element (in the active window) whose name starts with one of `names`."""
    from hands import Elements
    end = time.time() + timeout
    while time.time() < end:
        for e in Elements().list(limit=800):
            n = e["name"].lower()
            if e["where"] == "window" and any(n.startswith(w) for w in names):
                return e
        time.sleep(0.7)
    return None


def _resolve_attachment(name: str):
    """A full path, or a file name found in your folders. Returns (path, error)."""
    import files
    p = str(name).strip().strip('"')
    if os.path.isabs(p):
        return (p, None) if os.path.isfile(p) else (None, f"file not found: {p}")
    hits = [h for h in files.find_files(p) if os.path.isfile(h)]
    exact = [h for h in hits if os.path.basename(h).lower() == p.lower()]
    if len(exact) == 1:
        return exact[0], None
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, f"no file named like '{p}' found in your folders"
    return None, (f"several files match '{p}': " + " | ".join(hits[:5]) +
                  ". Use the full path in attachments.")


def draft(hands, to, subject="", body="", attachments=None) -> str:
    """Open a filled-in new Gmail message in the browser and attach files. Never sends."""
    to = clean_address(to)
    if not valid_address(to):
        return f"ERROR: '{to}' doesn't look like an email address. Ask the user to type it."

    paths = []
    for a in attachments or []:
        path, err = _resolve_attachment(a)
        if err:
            return f"ERROR: attachment problem - {err}"
        paths.append(path)

    # 1) the browser, a new tab, and the pre-filled "new message" address
    win = hands.focus_window(f"(?i).*{EMAIL_BROWSER}.*", timeout=2)
    if win is None:
        hands.open_app(EMAIL_BROWSER)
        win = hands.focus_window(f"(?i).*{EMAIL_BROWSER}.*", timeout=15)
        if win is None:
            return f"ERROR: could not open {EMAIL_BROWSER}"
    hands.hotkey("ctrl", "t")
    time.sleep(0.8)
    hands.hotkey("ctrl", "l")
    time.sleep(0.3)
    url = ("https://mail.google.com/mail/?view=cm&fs=1"
           f"&to={quote(to)}&su={quote(subject)}&body={quote(body)}")
    hands.type_text(url)
    hands.press("enter")

    # 2) wait for Gmail's message window (its Send button appears)
    if _find(SEND_BUTTON, timeout=25) is None:
        return ("ERROR: Gmail's new-message page didn't appear. Is Gmail logged in "
                f"in {EMAIL_BROWSER}?")

    # 3) attachments, one by one
    for path in paths:
        btn = _find(ATTACH_BUTTON, timeout=5)
        if btn is None:
            return "ERROR: couldn't find Gmail's 'Joindre des fichiers' button"
        hands.click(btn["x"], btn["y"])
        dialog = hands.focus_window(r"(?i)^(ouvrir|open)$", timeout=10)
        if dialog is None:
            return "ERROR: the Windows file box ('Ouvrir') didn't open"
        time.sleep(0.5)
        hands.type_text(path)
        hands.press("enter")
        hands.focus_window(f"(?i).*{EMAIL_BROWSER}.*", timeout=5)
        if _find([os.path.basename(path).lower()], timeout=30) is None:
            return f"ERROR: Gmail didn't show the attachment {os.path.basename(path)}"

    LAST_DRAFT.clear()
    LAST_DRAFT.update(to=to, subject=subject, body=body,
                      attachments=[os.path.basename(p) for p in paths])
    return "draft ready in Gmail (NOT sent yet): " + summary()


def summary() -> str:
    if not LAST_DRAFT:
        return "(no draft)"
    d = LAST_DRAFT
    body = d["body"] if len(d["body"]) < 160 else d["body"][:157] + "..."
    att = ", ".join(d["attachments"]) or "none"
    return f"to {d['to']}, subject '{d['subject']}', message '{body}', attachments: {att}"


def send(hands) -> str:
    """Send the draft that is open in the browser. (The agent asks you BEFORE calling this.)"""
    if not LAST_DRAFT:
        return "ERROR: there is no prepared email. Use email_draft first."
    if hands.focus_window(f"(?i).*{EMAIL_BROWSER}.*", timeout=3) is None:
        return f"ERROR: {EMAIL_BROWSER} isn't open any more"
    if _find(SEND_BUTTON, timeout=5) is None:
        return "ERROR: the Gmail message window isn't on screen any more"
    hands.hotkey("ctrl", "enter")  # Gmail's built-in send shortcut
    notice = _find(SENT_NOTICE, timeout=12)
    gone = _find(SEND_BUTTON, timeout=1) is None
    if notice or gone:
        sent = summary()
        LAST_DRAFT.clear()
        return "email sent: " + sent
    return "ERROR: I pressed send but couldn't see Gmail's 'Message envoyé' notice. Check Gmail."