"""
Step 3 - The agent's EYES
Take a screenshot, send it to a local vision-language model (Qwen3-VL via
Ollama) and ask it either to describe the screen or to find an element.

Before running:
    1. Ollama is installed and running (it starts with Windows by default)
    2. ollama pull qwen3-vl:2b-instruct-q4_K_M

Run it:   python vision.py
"""
import base64
import ctypes
import io
import json
import re
import sys
import time

import mss
import requests
from PIL import Image, ImageDraw


# --- Windows display-scaling fix -------------------------------------------
# If Windows is set to 125% / 150% scaling, screenshots and mouse positions
# use different coordinate systems unless the program says it is "DPI aware".
# Without this, the agent clicks in the wrong place. Keep this at the top.
def make_dpi_aware():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


make_dpi_aware()

OLLAMA_URL = "http://localhost:11434/api/chat"


class ScreenVision:
    def __init__(self, model: str = "qwen3-vl:2b-instruct-q4_K_M", max_width: int = 1280):
        """
        model:     use an *instruct* tag: it answers directly. A "thinking" model
                   reasons at length first, which is slow and can look frozen.
        max_width: screenshots are shrunk to this width before sending.
                   Smaller = faster and less GPU memory, but harder to read tiny text.
        """
        self.model = model
        self.max_width = max_width

    # ---------- capturing the screen ----------
    def screenshot(self):
        """Grab the main monitor. Returns (image, monitor_info)."""
        MSS = getattr(mss, "MSS", None) or mss.mss  # newer mss renamed it
        with MSS() as sct:
            mon = sct.monitors[1]  # 1 = main monitor (0 = all monitors combined)
            shot = sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return img, mon

    def _encode(self, img: Image.Image) -> str:
        if img.width > self.max_width:
            ratio = self.max_width / img.width
            img = img.resize((self.max_width, int(img.height * ratio)), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode()

    # ---------- talking to the model ----------
    def ask(self, prompt: str, img: Image.Image, max_tokens: int = 300) -> str:
        """
        max_tokens caps how long the model may talk, so it can never run on
        forever (that was the "freeze": the model kept generating with no limit).
        """
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt, "images": [self._encode(img)]}],
            "stream": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens},
        }
        print("  (looking at the screen...)", flush=True)
        r = requests.post(OLLAMA_URL, json=payload, timeout=120)
        r.raise_for_status()
        return r.json()["message"]["content"].strip()

    # ---------- what the agent can do with its eyes ----------
    def describe(self, question: str | None = None) -> str:
        img, _ = self.screenshot()
        prompt = question or (
            "This is a screenshot of a Windows computer. In 2-3 short sentences, "
            "say which app or website is open and what the user could do next."
        )
        return self.ask(prompt, img)

    def locate(self, element: str, img=None, mon=None):
        """
        Find a UI element (e.g. "the Chrome search bar", "the Save button").
        Returns (x, y) in real screen pixels, ready for a mouse click, or None.
        """
        if img is None:
            img, mon = self.screenshot()
        # Qwen3-VL's own "grounding" wording (what it was trained on).
        # No example numbers: small models copy them instead of looking.
        prompt = (
            f"Locate {element} in this screenshot, "
            "output its bbox coordinates using JSON format."
        )
        reply = self.ask(prompt, img, max_tokens=80)
        print(f"  model replied: {reply}")
        box = parse_box(reply)
        if box is not None:
            x1, y1, x2, y2 = box
            # A box covering a big chunk of the screen means the model gave up
            # (it answered "the whole screen" for the Start button).
            if (x2 - x1) > 400 or (y2 - y1) > 400:
                print("  -> box is far too big, treating as 'not found'")
                return None
        point = parse_point(reply)
        if point is None:
            return None
        nx, ny = point
        # convert 0-1000 scale -> real pixels on the monitor
        x = mon["left"] + int(nx / 1000 * mon["width"])
        y = mon["top"] + int(ny / 1000 * mon["height"])
        return x, y

    @staticmethod
    def mark(img: Image.Image, mon, xy, path: str | None = None):
        """Draw a red circle where the model thinks the element is (for checking)."""
        import os
        if path is None:
            # a new file each time, so a locked/syncing file (OneDrive) can't crash us
            os.makedirs("shots", exist_ok=True)
            path = os.path.join("shots", f"guess_{time.strftime('%H%M%S')}.png")
        img = img.copy()
        x, y = xy[0] - mon["left"], xy[1] - mon["top"]
        d = ImageDraw.Draw(img)
        for r in (12, 14, 16):
            d.ellipse((x - r, y - r, x + r, y + r), outline="red")
        img.save(path)
        return path


def parse_box(reply: str):
    """Return [x1, y1, x2, y2] if the reply contains a bounding box, else None."""
    m = re.search(r'"bbox(?:_2d)?"\s*:\s*\[([^\]]+)\]', reply)
    if not m:
        return None
    try:
        nums = [float(n) for n in m.group(1).split(",")]
    except ValueError:
        return None
    return nums if len(nums) == 4 else None


def parse_point(reply: str):
    """Pull (x, y) out of the model's reply, even if it's a bit messy."""
    # remove ```json ... ``` fences the model likes to add
    reply = re.sub(r"```(?:json)?", "", reply).strip()
    try:
        data = json.loads(reply)
        if isinstance(data, list) and data:
            data = data[0]
        if not data.get("found", True):
            return None
        if "x" in data and "y" in data:
            return float(data["x"]), float(data["y"])
        for key in ("point", "point_2d", "bbox", "bbox_2d"):
            v = data.get(key)
            if isinstance(v, list) and len(v) == 2:
                return float(v[0]), float(v[1])
            if isinstance(v, list) and len(v) == 4:  # box -> its center
                return (v[0] + v[2]) / 2, (v[1] + v[3]) / 2
    except (json.JSONDecodeError, AttributeError, TypeError, ValueError):
        pass
    nums = re.findall(r"-?\d+(?:\.\d+)?", reply)
    if len(nums) >= 2:
        return float(nums[0]), float(nums[1])
    return None


if __name__ == "__main__":
    # Try both and compare! 4b is smarter but may not fully fit your 4 GB GPU.
    MODEL = "qwen3-vl:2b-instruct-q4_K_M"
    # MODEL = "qwen3-vl:4b-instruct-q4_K_M"

    # 1920 = your full screen resolution. Tiny taskbar icons are easier to see
    # at full size, at the cost of a few extra seconds. Try 1280 vs 1920.
    eyes = ScreenVision(model=MODEL, max_width=1920)

    print("Switch to any window you like. Taking a screenshot in 3 seconds...")
    time.sleep(3)
    t = time.time()
    print("\nWhat I see:", eyes.describe())
    print(f"(took {time.time() - t:.1f} s)")

    print("\nNow test finding things. Type an element, e.g. 'the Windows Start button'.")
    print("Press Enter on an empty line to quit.")
    while True:
        target = input("\nFind: ").strip()
        if not target:
            break
        print("Switch back to your window... (3 seconds)")
        time.sleep(3)
        img, mon = eyes.screenshot()
        t = time.time()
        xy = eyes.locate(target, img, mon)
        if xy is None:
            print("Not found.")
            continue
        path = eyes.mark(img, mon, xy)
        print(f"Found at {xy} in {time.time() - t:.1f} s. Open {path} to check the red circle.")
