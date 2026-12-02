"""
Step 9 - DRAWING
The model only says WHAT to draw ({"action": "draw", "shape": "star"}).
This code does the precise part:
  1. finds the blank drawing area: the largest white rectangle in the active
     window (works for Paint's canvas and similar white canvases)
  2. draws the shape with real mouse strokes: press, move along a path, release

Shapes are made of "strokes" (lines drawn without lifting the pen), in a box
from -1 to 1 (x to the right, y DOWN, like the screen).

Test the shapes without a computer to draw on:   python draw.py
(saves draw_preview.png showing every shape)
"""
import ctypes
import math
import time

import numpy as np


# ---------------------------------------------------------------- SHAPES
def _arc(cx, cy, rx, ry, a0=0.0, a1=2 * math.pi, n=48):
    return [(cx + rx * math.cos(a0 + (a1 - a0) * k / n),
             cy + ry * math.sin(a0 + (a1 - a0) * k / n)) for k in range(n + 1)]


def _poly(points, closed=True):
    return list(points) + ([points[0]] if closed else [])


def _regular(k, r=1.0, rot=-math.pi / 2, cx=0.0, cy=0.0):
    return _poly([(cx + r * math.cos(rot + 2 * math.pi * i / k),
                   cy + r * math.sin(rot + 2 * math.pi * i / k)) for i in range(k)])


def circle():
    return [_arc(0, 0, 1, 1)]


def square():
    return [_poly([(-1, -1), (1, -1), (1, 1), (-1, 1)])]


def rectangle():
    return [_poly([(-1, -0.6), (1, -0.6), (1, 0.6), (-1, 0.6)])]


def triangle():
    return [_poly([(0, -1), (1, 0.8), (-1, 0.8)])]


def star():
    pts = [((1 if i % 2 == 0 else 0.42) * math.cos(-math.pi / 2 + math.pi * i / 5),
            (1 if i % 2 == 0 else 0.42) * math.sin(-math.pi / 2 + math.pi * i / 5))
           for i in range(10)]
    return [_poly(pts)]


def heart():
    pts = []
    for k in range(61):
        t = 2 * math.pi * k / 60
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((x / 17, y / 17 + 0.1))
    return [pts]


def house():
    return [_poly([(-0.8, -0.1), (0.8, -0.1), (0.8, 1), (-0.8, 1)]),   # walls
            _poly([(-1, -0.1), (0, -1), (1, -0.1)], closed=False),      # roof
            _poly([(-0.2, 1), (-0.2, 0.45), (0.2, 0.45), (0.2, 1)], closed=False),  # door
            _poly([(0.35, 0.15), (0.65, 0.15), (0.65, 0.4), (0.35, 0.4)])]          # window


def smiley():
    return [_arc(0, 0, 1, 1),
            _arc(-0.35, -0.3, 0.12, 0.12, n=16), _arc(0.35, -0.3, 0.12, 0.12, n=16),
            _arc(0, 0.05, 0.55, 0.45, 0.15 * math.pi, 0.85 * math.pi, n=24)]


def sun():
    strokes = [_arc(0, 0, 0.45, 0.45)]
    for i in range(8):
        a = 2 * math.pi * i / 8
        strokes.append([(0.6 * math.cos(a), 0.6 * math.sin(a)),
                        (0.95 * math.cos(a), 0.95 * math.sin(a))])
    return strokes


def flower():
    strokes = [[(0, 0.2), (0, 1)],                                       # stem
               _arc(-0.2, 0.65, 0.2, 0.08, 0, 2 * math.pi, n=20)]         # leaf
    for i in range(6):
        a = 2 * math.pi * i / 6
        strokes.append(_arc(0.38 * math.cos(a), -0.35 + 0.38 * math.sin(a), 0.22, 0.22, n=20))
    strokes.append(_arc(0, -0.35, 0.18, 0.18, n=20))                    # centre
    return strokes


def tree():
    return [_poly([(-0.15, 1), (-0.15, 0.3), (0.15, 0.3), (0.15, 1)], closed=False),
            _arc(0, -0.25, 0.7, 0.6)]


def spiral():
    return [[(t / (6 * math.pi) * math.cos(t), t / (6 * math.pi) * math.sin(t))
             for t in np.linspace(0, 6 * math.pi, 120)]]


def wave():
    return [[(x, 0.4 * math.sin(x * 2.5 * math.pi)) for x in np.linspace(-1, 1, 60)]]


def line():
    return [[(-1, 0), (1, 0)]]


def cat():
    return [_arc(0, 0.15, 0.8, 0.7),                                      # head
            _poly([(-0.72, -0.15), (-0.62, -0.95), (-0.25, -0.5)], closed=False),  # ears
            _poly([(0.72, -0.15), (0.62, -0.95), (0.25, -0.5)], closed=False),
            _arc(-0.3, 0.0, 0.1, 0.13, n=16), _arc(0.3, 0.0, 0.1, 0.13, n=16),    # eyes
            _poly([(-0.07, 0.25), (0.07, 0.25), (0, 0.33)]),                         # nose
            [(-0.25, 0.42), (-0.12, 0.5), (0, 0.4), (0.12, 0.5), (0.25, 0.42)],      # mouth
            [(-0.25, 0.3), (-0.95, 0.2)], [(-0.25, 0.38), (-0.95, 0.45)],            # whiskers
            [(0.25, 0.3), (0.95, 0.2)], [(0.25, 0.38), (0.95, 0.45)]]


SHAPES = {
    "circle": circle, "square": square, "rectangle": rectangle, "triangle": triangle,
    "star": star, "heart": heart, "house": house, "smiley": smiley, "sun": sun,
    "flower": flower, "tree": tree, "spiral": spiral, "wave": wave, "line": line,
    "cat": cat,
}
# other words people (or the model) use, English + French
ALIASES = {"rond": "circle", "cercle": "circle", "oval": "circle", "carré": "square",
           "box": "square", "étoile": "star", "coeur": "heart", "cœur": "heart",
           "maison": "house", "smile": "smiley", "smiley face": "smiley", "face": "smiley",
           "soleil": "sun", "fleur": "flower", "arbre": "tree", "chat": "cat",
           "kitty": "cat", "kitten": "cat", "vague": "wave", "ligne": "line"}
# Paint's button names (French + English). Several guesses each: the first
# one found in the window is clicked. Check real names with list_elements.py.
TOOL_NAMES = {
    "pencil": ["Crayon", "Pencil"],
    "brush": ["Pinceaux", "Pinceau", "Brushes", "Brush"],
    "fill": ["Remplissage", "Remplir avec une couleur", "Remplir", "Pot de peinture",
             "Fill with color", "Fill"],
}
# Shapes with a closed inside that the paint bucket can fill
FILLABLE = {"circle", "square", "rectangle", "triangle", "star", "heart", "smiley",
            "sun", "house", "cat"}
SIZES = {"small": 0.35, "medium": 0.6, "large": 0.85, "big": 0.85}
PLACES = {"center": (0, 0), "centre": (0, 0), "left": (-0.5, 0), "right": (0.5, 0),
          "top": (0, -0.5), "bottom": (0, 0.5), "top-left": (-0.5, -0.5),
          "top-right": (0.5, -0.5), "bottom-left": (-0.5, 0.5), "bottom-right": (0.5, 0.5)}


def shape_strokes(name):
    key = str(name or "").strip().lower()
    key = ALIASES.get(key, key)
    return SHAPES[key]() if key in SHAPES else None


# ---------------------------------------------------------------- FIND THE CANVAS
def largest_white_rect(img: np.ndarray, cell: int = 8, threshold: int = 253):
    """
    Largest rectangle made only of (near-)white cells in an RGB image.
    Returns (left, top, right, bottom) in image pixels, or None.
    """
    h, w = img.shape[0] // cell, img.shape[1] // cell
    if h == 0 or w == 0:
        return None
    cells = img[:h * cell, :w * cell, :3].reshape(h, cell, w, cell, 3)
    white = cells.min(axis=(1, 3, 4)) >= threshold  # EVERY pixel in the cell is white

    best, best_area = None, 0
    heights = np.zeros(w, dtype=int)
    for row in range(h):  # classic "largest rectangle in a histogram", row by row
        heights = np.where(white[row], heights + 1, 0)
        stack = []
        for col in range(w + 1):
            cur = heights[col] if col < w else 0
            start = col
            while stack and stack[-1][1] >= cur:
                start, height = stack.pop()
                area = height * (col - start)
                if area > best_area:
                    best_area = area
                    best = (start, row - height + 1, col, row + 1)
            stack.append((start, cur))
    if best is None:
        return None
    c0, r0, c1, r1 = best
    return c0 * cell, r0 * cell, c1 * cell, r1 * cell


def active_window_rect():
    r = (ctypes.c_long * 4)()
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
    return tuple(r)  # left, top, right, bottom


# ---------------------------------------------------------------- REAL MOUSE EVENTS
# pyautogui.moveTo() JUMPS the cursor (SetCursorPos). Windows 11 Paint doesn't
# treat those jumps as dragging, so nothing was drawn. SendInput sends real
# "the mouse moved" events, exactly like a physical mouse.
def _send_mouse(flags, x=0, y=0):
    from ctypes import wintypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):  # only so the union has the right size
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    ev = INPUT(0, _U(mi=MOUSEINPUT(x, y, 0, flags, 0, 0)))  # 0 = INPUT_MOUSE
    ctypes.windll.user32.SendInput(1, ctypes.byref(ev), ctypes.sizeof(INPUT))


MOVE, LEFTDOWN, LEFTUP, ABSOLUTE, VIRTUALDESK = 0x0001, 0x0002, 0x0004, 0x8000, 0x4000


def mouse_move(x, y):
    """Real mouse-move event to screen pixel (x, y), all monitors supported."""
    gsm = ctypes.windll.user32.GetSystemMetrics
    vx, vy, vw, vh = gsm(76), gsm(77), gsm(78), gsm(79)  # the whole virtual screen
    nx = int((x - vx) * 65535 / max(vw - 1, 1))
    ny = int((y - vy) * 65535 / max(vh - 1, 1))
    _send_mouse(MOVE | ABSOLUTE | VIRTUALDESK, nx, ny)


def smooth(path, step=6):
    """Add points so the mouse never jumps more than `step` pixels at a time."""
    out = [path[0]]
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        n = max(1, int(max(abs(x2 - x1), abs(y2 - y1)) / step))
        out += [(round(x1 + (x2 - x1) * k / n), round(y1 + (y2 - y1) * k / n))
                for k in range(1, n + 1)]
    return out


def grab(rect):
    """Screenshot of a screen rectangle as an RGB numpy array."""
    import mss
    l, t, r, b = rect
    MSS = getattr(mss, "MSS", None) or mss.mss
    with MSS() as sct:
        return np.array(sct.grab({"left": l, "top": t, "width": r - l, "height": b - t}))[:, :, [2, 1, 0]]


def changed_pixels(before, after) -> int:
    return int((np.abs(before.astype(int) - after.astype(int)).sum(axis=2) > 60).sum())


def save_debug(rect, paths, path="shots/draw_debug.png"):
    """Screenshot of the active window with the canvas we found and the planned strokes."""
    import os
    from PIL import Image, ImageDraw
    os.makedirs("shots", exist_ok=True)
    wl, wt, wr, wb = active_window_rect()
    img = Image.fromarray(grab((wl, wt, wr, wb)))
    d = ImageDraw.Draw(img)
    l, t, r, b = rect
    d.rectangle([l - wl, t - wt, r - wl, b - wt], outline=(0, 160, 255), width=3)
    for p in paths:
        d.line([(x - wl, y - wt) for x, y in p], fill=(255, 0, 200), width=2)
    img.save(path)
    return path


_CANVAS_CACHE = {}  # window position -> canvas found on the first drawing


def find_canvas(min_size: int = 120):
    """
    The blank drawing area of the active window, in screen pixels, or None.
    Remembered per window: once something is drawn the canvas is no longer all
    white, and searching again would only find the empty space left over.
    """
    import mss
    left, top, right, bottom = active_window_rect()
    key = (ctypes.windll.user32.GetForegroundWindow(), left, top, right, bottom)
    if key in _CANVAS_CACHE:
        return _CANVAS_CACHE[key]
    if right - left < min_size or bottom - top < min_size:
        return None
    MSS = getattr(mss, "MSS", None) or mss.mss
    with MSS() as sct:
        shot = sct.grab({"left": left, "top": top, "width": right - left,
                         "height": bottom - top})
        img = np.array(shot)[:, :, [2, 1, 0]]  # BGRA -> RGB
    rect = largest_white_rect(img)
    if rect is None:
        return None
    x1, y1, x2, y2 = rect
    if x2 - x1 < min_size or y2 - y1 < min_size:
        return None
    _CANVAS_CACHE[key] = (left + x1, top + y1, left + x2, top + y2)
    return _CANVAS_CACHE[key]


# ---------------------------------------------------------------- DRAW
def _layout(canvas, size, where):
    """Centre point and radius of the shape inside the canvas."""
    l, t, r, b = canvas
    margin = 0.08
    l, r = l + (r - l) * margin, r - (r - l) * margin
    t, b = t + (b - t) * margin, b - (b - t) * margin
    half_w, half_h = (r - l) / 2, (b - t) / 2
    ox, oy = PLACES.get(str(where).lower(), (0, 0))
    radius = min(half_w, half_h) * SIZES.get(str(size).lower(), 0.6)
    if ox or oy:  # off-centre: smaller so it stays inside its half
        radius = min(radius, min(half_w, half_h) * 0.45)
    cx, cy = l + half_w + ox * half_w, t + half_h + oy * half_h
    return cx, cy, radius, (l, t, r, b)


def plan_points(strokes, canvas, size="medium", where="center"):
    """Convert unit strokes into screen points inside the canvas."""
    cx, cy, radius, (l, t, r, b) = _layout(canvas, size, where)
    out = []
    for stroke in strokes:
        pts = [(min(max(cx + x * radius, l), r), min(max(cy + y * radius, t), b))
               for x, y in stroke]
        out.append([(int(round(x)), int(round(y))) for x, y in pts])
    return out


def click_tool(kind: str):
    """Click Paint's pencil / brush / fill button by its name. Returns its name or None."""
    import pyautogui
    from hands import Elements

    wanted = [n.lower() for n in TOOL_NAMES[kind]]
    # Real buttons only: Paint also has a GROUP called "Pinceaux" around the button
    items = [e for e in Elements().list()
             if e["where"] == "window" and e["type"] != "Group"]
    # Exact names first: "Remplissage" (the bucket), not "Remplissage de la forme"
    for exact in (True, False):
        for e in items:
            name = e["name"].lower()
            if any(name == w if exact else name.startswith(w) for w in wanted):
                pyautogui.click(e["x"], e["y"])
                time.sleep(0.3)
                return e["name"]
    return None


def draw(shape, size="medium", where="center", tool="pencil", fill=False) -> str:
    """Draw a shape in the active window's blank area. Returns a result string."""
    import pyautogui

    strokes = shape_strokes(shape)
    if strokes is None:
        return (f"ERROR: unknown shape '{shape}'. Shapes: {', '.join(SHAPES)}.")
    canvas = find_canvas()
    if canvas is None:
        return ("ERROR: no blank white drawing area found in the active window. "
                "Open Paint (open_app) and make sure its canvas is visible.")
    paths = plan_points(strokes, canvas, size, where)

    # Select a drawing tool first: if one of Paint's SHAPE tools (rectangle...)
    # is still selected, a stroke would become one big rectangle.
    notes = []
    tool = "brush" if str(tool).lower() in ("brush", "pinceau", "pinceaux") else "pencil"
    picked = click_tool(tool)
    if picked is None:
        notes.append(f"(no {tool} button found, drew with the current tool)")

    before = grab(canvas)
    try:
        for path in paths:
            pts = smooth(path)
            mouse_move(*pts[0])
            time.sleep(0.05)
            _send_mouse(LEFTDOWN)           # press...
            time.sleep(0.05)
            for x, y in pts[1:]:            # ...move like a hand...
                mouse_move(x, y)
                time.sleep(0.006)
            time.sleep(0.03)
            _send_mouse(LEFTUP)             # ...release
            time.sleep(0.08)
    finally:
        _send_mouse(LEFTUP)

    # Did anything actually appear? (Before, success was assumed - and was wrong.)
    time.sleep(0.3)
    if changed_pixels(before, grab(canvas)) < 30:
        dbg = save_debug(canvas, paths)
        return ("ERROR: the drawing did not appear on the canvas (nothing changed). "
                f"A picture of where I tried to draw was saved to {dbg}.")
    key = ALIASES.get(str(shape).lower(), str(shape).lower())
    if fill:
        if key not in FILLABLE:
            notes.append(f"(a {shape} has no closed inside to fill)")
        elif click_tool("fill") is None:
            notes.append("(no fill / paint-bucket button found)")
        else:
            cx, cy, _, _ = _layout(canvas, size, where)
            before_fill = grab(canvas)
            # a REAL click: Paint's canvas ignores pyautogui's "jump" clicks
            mouse_move(int(cx), int(cy))
            time.sleep(0.1)
            _send_mouse(LEFTDOWN)
            time.sleep(0.05)
            _send_mouse(LEFTUP)
            time.sleep(0.5)
            if changed_pixels(before_fill, grab(canvas)) < 200:
                notes.append("(the fill did not appear - the outline may have a gap)")
            click_tool("pencil")  # back to the pencil for the next drawing
    filled = " and filled it" if fill and not any("fill" in n for n in notes) else ""
    return (f"drew a {size} {shape} at the {where} of the drawing area{filled} "
            + " ".join(notes)).strip()


if __name__ == "__main__":  # preview every shape as an image (no mouse used)
    from PIL import Image, ImageDraw
    names = list(SHAPES)
    cols, cell = 5, 220
    img = Image.new("RGB", (cols * cell, ((len(names) + cols - 1) // cols) * cell), "white")
    d = ImageDraw.Draw(img)
    for i, name in enumerate(names):
        x0, y0 = (i % cols) * cell, (i // cols) * cell
        for path in plan_points(SHAPES[name](), (x0, y0, x0 + cell, y0 + cell - 20), "large"):
            d.line(path, fill="black", width=3)
        d.text((x0 + 8, y0 + cell - 18), name, fill=(90, 90, 90))
    img.save("draw_preview.png")
    print("saved draw_preview.png")