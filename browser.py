"""
Step 6 - The BROWSER agent
Same Plan -> Act -> Check loop as the desktop brain, but for websites.
Playwright reads the page's structure directly (every link, button and text
field with its label), the web version of Windows UI Automation.

It drives Microsoft Edge (already on your laptop), with its own separate
profile in the "browser_profile" folder, so it never touches your normal
browser's logins.

Run it alone:   python browser.py           (type web tasks to test)
Or through:     python brain.py --voice     (web tasks are sent here automatically)
"""
import json
import re
import time
from urllib.parse import quote_plus

from playwright.sync_api import Error as PWError
from playwright.sync_api import sync_playwright

import brain  # reuses ask_model, parse_action, verify, names_match

MAX_STEPS = 12
MAX_ELEMENTS = 60

# Runs inside the web page: finds visible clickable/typeable things,
# tags each with data-agent-id so we can click it later, returns their labels.
ELEMENTS_JS = r"""
() => {
  document.querySelectorAll('[data-agent-id]').forEach(e => e.removeAttribute('data-agent-id'));
  const sel = 'a[href], button, input:not([type=hidden]), textarea, select, summary,' +
              '[role=button], [role=link], [role=tab], [role=menuitem], [role=checkbox],' +
              '[role=searchbox], [role=combobox], [contenteditable=true]';
  const out = [];
  let id = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') continue;
    const tag = el.tagName.toLowerCase();
    const type = String(el.type || el.getAttribute('role') || '');
    let label;
    if (type === 'password') {
      label = el.placeholder || 'password field';   // never read a password's value
    } else {
      label = el.getAttribute('aria-label') || el.innerText || el.value ||
              el.placeholder || el.title || el.alt || el.name || '';
    }
    label = String(label).replace(/\s+/g, ' ').trim().slice(0, 60);
    if (!label && !['input', 'textarea', 'select'].includes(tag)) continue;
    el.setAttribute('data-agent-id', id);
    out.push({id, tag, type, label});
    id++;
    if (id >= %d) break;
  }
  return out;
}
""" % MAX_ELEMENTS

# Clicking these needs the user's yes (English + French)
SENSITIVE_WEB_WORDS = [
    "buy", "acheter", "pay", "payer", "checkout", "commander", "place order",
    "order now", "submit", "soumettre", "send", "envoyer", "post", "publier",
    "delete", "supprimer", "sign in", "log in", "login", "se connecter",
    "connexion", "subscribe", "s'abonner", "confirm", "confirmer", "donate",
]

WEB_PROMPT = """You control a web browser to complete the user's TASK.
Each turn you receive: the TASK, the PLAN, the current URL and page title, a
numbered list of ELEMENTS on the page, the PAGE TEXT, and your PREVIOUS ACTIONS.

Reply with exactly ONE JSON object and nothing else:
{"thought": "<one short sentence>", "step": <number of the PLAN step this is for>,
 "action": "<action name>", ...extra fields}

Actions:
{"action": "search", "query": "<words>"}            web search
{"action": "goto", "url": "<web address>"}
{"action": "click", "id": <id>, "name": "<the element's label>"}
{"action": "type", "id": <id>, "name": "<label>", "text": "<text>", "enter": true}
{"action": "press", "key": "Enter"}
{"action": "scroll", "direction": "down"}            or "up"
{"action": "back"}
{"action": "close_tab"}                              close the current tab
{"action": "close_browser"}                          close the whole browser
{"action": "done", "message": "<the answer or a short summary for the user>"}

Rules:
1. ONE action per reply. Ids change EVERY turn: use the current list and copy
   the element's label as "name".
2. To find information: search, then read the PAGE TEXT. Only open a result if
   the answer is not already in the PAGE TEXT.
3. When the PAGE TEXT contains the answer, reply done and put the answer in
   "message", using only facts from the PAGE TEXT.
4. Never log in, buy, pay, post or send anything unless the TASK asks for it.
5. Do not repeat an action that already worked. "type" with "enter": true has
   ALREADY pressed Enter - never press Enter again after it.
6. This browser is yours: if the TASK says to close the browser (Edge,
   Chrome, "the browser"), use close_browser.
7. To search the web or "type something in the browser", use the search action.
   Never go to google.com: it blocks automated browsers.
8. If the URL is about:blank (an empty page), start with search or goto.
9. This is your own browser. If the TASK mentions another browser (Opera,
   Chrome...), never visit that browser's website: just do the task here.
   To open a web address, use goto (there is no address bar to type in)."""


BROWSER_LANGUAGE = "en-US"  # language websites see; "fr-FR" for French Wikipedia etc.


class WebBrowser:
    def __init__(self, profile_dir: str = "browser_profile"):
        self._pw = sync_playwright().start()
        options = dict(headless=False, no_viewport=True, locale=BROWSER_LANGUAGE,
                       args=["--start-maximized"])
        try:
            # Edge is already installed on Windows -> nothing to download
            self.ctx = self._pw.chromium.launch_persistent_context(
                profile_dir, channel="msedge", **options)
        except PWError:
            # fallback: Playwright's own Chromium (run: playwright install chromium)
            self.ctx = self._pw.chromium.launch_persistent_context(profile_dir, **options)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        # Notice when the browser is closed (by you or by the agent)
        self.closed = False
        self.ctx.on("close", lambda *_: setattr(self, "closed", True))

    def current_page(self):
        """Follow new tabs: always work on the newest open tab."""
        pages = [p for p in self.ctx.pages if not p.is_closed()]
        self.page = pages[-1] if pages else self.ctx.new_page()
        return self.page

    def observe(self):
        """Returns (url, title, elements, page_text)."""
        page = self.current_page()
        try:
            page.wait_for_load_state("domcontentloaded", timeout=8000)
        except PWError:
            pass
        try:
            items = page.evaluate(ELEMENTS_JS)
        except PWError:
            items = []
        try:
            text = " ".join(page.inner_text("body", timeout=3000).split())
        except PWError:
            text = ""
        try:
            title = page.title()
        except PWError:
            title = ""
        return page.url, title, items, text[:2500]

    def element(self, el_id):
        return self.page.locator(f'[data-agent-id="{el_id}"]').first


_BROWSER = None


def get_browser() -> WebBrowser:
    """One browser for the whole session; reopened if you closed it."""
    global _BROWSER
    try:
        if _BROWSER is not None and not getattr(_BROWSER, "closed", False):
            _BROWSER.current_page()
            return _BROWSER
    except Exception:
        pass
    if _BROWSER is not None:  # it was closed: clean up before reopening
        try:
            _BROWSER._pw.stop()
        except Exception:
            pass
    print("(opening the browser...)")
    _BROWSER = WebBrowser()
    return _BROWSER


def close_browser():
    """Close the agent's browser. The next web task opens a fresh one."""
    global _BROWSER
    if _BROWSER is not None:
        try:
            _BROWSER.ctx.close()
            _BROWSER._pw.stop()
        except Exception:
            pass
        _BROWSER = None


CAPTCHA_WORDS = ("unusual traffic", "not a robot", "captcha", "verify you are human",
                 "are you a robot", "prove you're human", "confirm you are human")


def is_captcha(url: str, text: str, n_elements: int) -> bool:
    """A page asking to prove we're human. We must NEVER try to get around it."""
    if "/sorry/" in url:  # Google's "unusual traffic" page
        return True
    return n_elements < 15 and any(w in text.lower() for w in CAPTCHA_WORDS)


# ---------------------------------------------------------------- SAFETY
def web_sensitivity(action, by_id, url):
    kind = action.get("action")
    if kind in ("click", "type"):
        el = by_id.get(action.get("id")) or {}
        label = el.get("label", "").lower()
        if kind == "type" and el.get("type") == "password":
            return "type into a password field"
        if kind == "click" and any(w in label for w in SENSITIVE_WEB_WORDS):
            return f"click '{el['label']}' on {url}"
    return None


# ---------------------------------------------------------------- ACT
def execute(web: WebBrowser, action, by_id) -> str:
    kind = action.get("action")
    required = {"search": "query", "goto": "url", "click": "id", "type": "text", "press": "key"}
    field = required.get(kind)
    if field and action.get(field) in (None, ""):
        return f"ERROR: '{kind}' needs a \"{field}\" field. Nothing was done."
    try:
        if kind == "search":
            web.page.goto("https://duckduckgo.com/?q=" + quote_plus(str(action["query"])))
            return "searched"
        if kind == "goto":
            url = str(action["url"]).strip()
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            if re.match(r"https?://(www\.)?google\.[a-z.]+(/|/search.*)?$", url):
                return ("ERROR: Google blocks automated browsers (CAPTCHA). Nothing was "
                        "done. Use {\"action\": \"search\", \"query\": \"...\"} instead.")
            web.page.goto(url)
            return f"opened {url}"
        if kind in ("click", "type"):
            el = by_id.get(action.get("id"))
            if el is None:
                return f"ERROR: id {action.get('id')} is not in the current list"
            if not brain.names_match(str(action.get("name", "")), el["label"]):
                return (f"ERROR: id {action['id']} is '{el['label']}', not "
                        f"'{action.get('name')}'. Ids changed - use the current list."
                        + brain.suggest(action.get("name", ""), [(i, e["label"]) for i, e in by_id.items()]))
            loc = web.element(el["id"])
            if kind == "click":
                loc.click(timeout=5000)
                time.sleep(1.5)  # links may open a new tab or load a page
                return f"clicked '{el['label']}'"
            loc.fill(str(action["text"]), timeout=5000)
            if action.get("enter"):
                loc.press("Enter")
                time.sleep(1.5)
            return f"typed into '{el['label']}'"
        if kind == "press":
            key = str(action["key"])
            key = key[:1].upper() + key[1:]  # enter -> Enter, escape -> Escape
            web.page.keyboard.press(key)
            return "pressed"
        if kind == "scroll":
            web.page.mouse.wheel(0, -700 if action.get("direction") == "up" else 700)
            return "scrolled"
        if kind == "back":
            web.page.go_back()
            return "went back"
        if kind == "close_tab":
            web.page.close()
            if not [p for p in web.ctx.pages if not p.is_closed()]:
                web.ctx.new_page()  # keep one empty tab so the browser stays usable
            return "closed the tab"
        return f"ERROR: unknown action '{kind}'"
    except PWError as exc:
        msg = str(exc).splitlines()[0]
        if "not an <input>" in msg:
            return ("ERROR: that element is not a text field, so nothing was typed. "
                    "To open a web address use goto.")
        return f"ERROR: {msg[:150]}"


# ---------------------------------------------------------------- THE LOOP
def run_web_task(task, plan, speak, confirm):
    web = get_browser()
    history, rejections = [], 0
    last_step, nagged = None, set()
    actions_done = 0
    for step in range(1, MAX_STEPS + 1):
        if brain.CANCEL.is_set():
            speak("Okay, I stopped.")
            return
        print(f"\n--- Web step {step} ---")
        try:
            if getattr(web, "closed", False):
                raise PWError("browser closed")
            url, title, items, text = web.observe()
        except PWError:
            # The browser window was closed (e.g. by hand): reopen and carry on
            print("(the browser was closed - reopening it)")
            web = get_browser()
            history.append("NOTE: the browser was closed and has been reopened on "
                           "an empty page. Continue the PLAN from where it is needed.")
            url, title, items, text = web.observe()
        if is_captcha(url, text, len(items)):
            speak("This page wants me to prove I'm human, a CAPTCHA. I won't try to get "
                  "around that. You can solve it yourself in the browser, or ask me to "
                  "use another site.")
            return
        by_id = {e["id"]: e for e in items}
        print(f"Page: {title[:60]}  |  {url[:70]}  |  {len(items)} elements")

        elements_text = "\n".join(
            f"[{e['id']}] \"{e['label']}\" ({e['tag']}{'/' + e['type'] if e['type'] else ''})"
            for e in items)
        user = (
            f"TASK: {task}\n\nPLAN:\n{plan}\n\n"
            f"URL: {url}\nTITLE: {title}\n\n"
            f"ELEMENTS:\n{elements_text or '(none)'}\n\n"
            f"PAGE TEXT:\n{text[:1500] or '(empty)'}\n\n"
            "PREVIOUS ACTIONS:\n" + ("\n".join(history[-8:]) if history else "none") +
            "\n\nGive the next action, or done if the TASK is finished. JSON only."
        )
        t = time.time()
        reply = brain.ask_model(WEB_PROMPT, user, max_tokens=200)
        action = brain.parse_action(reply)
        print(f"Brain ({time.time() - t:.1f} s): {reply}")

        if action is None:
            history.append(f"{step}. (invalid reply) -> ERROR: reply with one JSON object")
            continue

        if action["action"] == "done":
            pending = (brain.first_done_too_early(plan, actions_done)
                       or brain.unfinished_step(plan, last_step))
            if pending and pending[0] not in nagged:
                nagged.add(pending[0])
                n, text = pending
                print(f"Plan check: REJECTED - step {n} '{text}' not done yet")
                history.append(f"{step}. done -> REJECTED: plan step {n} \"{text}\" "
                               f"has not been done yet. Do it now (\"step\": {n}).")
                continue
            ok, why = brain.verify(task, title, f"URL: {url}\n{text}", history,
                                 action.get("message", ""))
            print(f"Check: {'OK' if ok else 'REJECTED'} - {why}")
            if ok:
                speak(action.get("message", "Done."))
                return
            rejections += 1
            if rejections >= 2:
                speak(f"I couldn't confirm the answer on the page. {why}")
                return
            history.append(f"{step}. done -> REJECTED by the checker: {why} "
                           "Find the answer in the PAGE TEXT or open a result.")
            continue

        if action["action"] == "close_browser":
            close_browser()
            speak("I closed the browser.")
            return

        reason = web_sensitivity(action, by_id, url)
        if reason and not confirm(f"I'm about to {reason}. Should I go ahead?"):
            speak("Okay, I won't do that. Stopping here.")
            return

        result = execute(web, action, by_id)
        if not result.startswith("ERROR"):
            actions_done += 1
        if not result.startswith("ERROR") and brain.step_number(action) is not None:
            last_step = max(last_step or 0, brain.step_number(action))
        short = {k: v for k, v in action.items() if k != "thought"}
        history.append(f"{step}. {json.dumps(short, ensure_ascii=False)} -> {result}")
        print(f"Result: {result}")

        actions = [h.split(". ", 1)[1] for h in history if not h.startswith("NOTE")]
        if len(actions) >= 3 and actions[-1] == actions[-2] == actions[-3]:
            speak("I seem to be stuck repeating the same thing, so I'm stopping.")
            return
        if len(actions) >= 2 and actions[-1] == actions[-2]:
            history.append("NOTE: you just did the same action twice. If the TASK "
                           "is finished, reply done.")

    speak("I reached my step limit without finishing. Stopping here.")


if __name__ == "__main__":
    def speak(text):
        print(f"\nAgent: {text}")

    def confirm(question):
        return input(f"\nAgent: {question} (y/n): ").strip().lower().startswith("y")

    while True:
        task = input("\nWeb task (Enter to quit): ").strip()
        if not task:
            break
        plan = brain.make_plan(task)
        print(f"\nPLAN:\n{plan}")
        if "MODE: DESKTOP" in plan.upper():
            print("\nThat's a desktop task. Run 'python brain.py' for those "
                  "(it handles both desktop and web tasks).")
            continue
        run_web_task(task, plan, speak, confirm)
    close_browser()