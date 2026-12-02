"""
Step 7 - FILES
Direct file actions done in Python: create, open, list, open folder.
Much more reliable than right-click menus in File Explorer: one step each,
and the model only decides WHAT to create and WHERE.

Used by brain.py automatically. Test alone:   python files.py
"""
import ctypes
import os
import re
import time
import uuid

# Windows "known folders": asking Windows where they really are also works
# when OneDrive has moved them (e.g. Pictures -> OneDrive\Images).
KNOWN_FOLDER_IDS = {
    "desktop":   "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "pictures":  "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music":     "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos":    "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}
FALLBACK_NAMES = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
                  "pictures": "Pictures", "music": "Music", "videos": "Videos"}

# What the user (or model) might call each folder, English + French
ALIASES = {
    "desktop": "desktop", "bureau": "desktop",
    "documents": "documents", "document": "documents", "docs": "documents",
    "mes documents": "documents",
    "downloads": "downloads", "download": "downloads",
    "téléchargements": "downloads", "telechargements": "downloads",
    "pictures": "pictures", "picture": "pictures", "images": "pictures",
    "image": "pictures", "photos": "pictures", "mes images": "pictures",
    "music": "music", "musique": "music",
    "videos": "videos", "video": "videos", "vidéos": "videos",
}

# Opening these RUNS a program -> always ask first
RISKY_EXTENSIONS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse",
                    ".msi", ".scr", ".com", ".lnk", ".reg", ".hta", ".wsf", ".py"}

FILE_ACTIONS = {"create_file", "open_file", "open_folder", "list_folder", "find_files",
                "screenshot"}

# Folders find_files never searches inside (huge, hidden or not yours)
SKIP_DIRS = {".venv", "venv", "node_modules", "__pycache__", ".git", "appdata",
             "browser_profile", "site-packages", "$recycle.bin"}


def known_folder_path(key: str) -> str:
    """Real path of a Windows known folder (Pictures, Documents, ...)."""
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                        ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

        u = uuid.UUID(KNOWN_FOLDER_IDS[key])
        guid = GUID(u.time_low, u.time_mid, u.time_hi_version,
                    (ctypes.c_ubyte * 8)(*u.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            return path
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), FALLBACK_NAMES[key])


def resolve_folder(name: str):
    """'Images', 'the downloads folder', 'C:\\...' or a subfolder like 'dl' -> real path."""
    raw = str(name or "").strip().strip('"\'')
    if not raw:
        return None
    if os.path.isabs(raw) and os.path.isdir(raw):
        return raw
    # "Pictures/Images" (two names for one folder) or "Pictures/dl" (a subfolder)
    if re.search(r"[\\/]", raw) and not os.path.isabs(raw):
        parts = [p for p in re.split(r"[\\/]", raw) if p.strip()]
        base = resolve_folder(parts[0])
        if base:
            same = ALIASES.get(parts[0].lower().strip())
            rest = [p for p in parts[1:] if same is None or ALIASES.get(p.lower().strip()) != same]
            candidate = os.path.join(base, *rest)
            if os.path.isdir(candidate):
                return candidate
        return resolve_folder(parts[-1])
    n = raw.lower()
    n = re.sub(r"^(the|my|le|la|les|mes|dossier)\s+", "", n)
    n = re.sub(r"\s+(folder|dossier)$", "", n).strip()
    if n in ALIASES:
        return known_folder_path(ALIASES[n])
    # a subfolder of one of the known folders, e.g. "dl" inside Pictures
    for key in KNOWN_FOLDER_IDS:
        candidate = os.path.join(known_folder_path(key), raw)
        if os.path.isdir(candidate):
            return candidate
    return None


def clean_file_name(name: str) -> str:
    """Safe file name; adds .txt if there is no extension."""
    base = os.path.basename(str(name or "").strip().strip('"\''))
    base = re.sub(r'[<>:"/\\|?*]', "_", base)
    if not os.path.splitext(base)[1]:
        base += ".txt"
    return base


def _target(action):
    if action.get("action") == "screenshot":
        return known_folder_path("pictures"), None
    # a full path (e.g. one returned by find_files) wins over folder + name
    path = str(action.get("path", "")).strip().strip('"')
    if path and os.path.isabs(path):
        return os.path.dirname(path), path
    folder = resolve_folder(action.get("folder", "documents"))
    if folder is None:
        return None, None
    if action.get("action") in ("create_file", "open_file"):
        return folder, os.path.join(folder, clean_file_name(action.get("name", "")))
    return folder, None


def sensitivity(action):
    """Reason string if this file action needs the user's yes, else None."""
    kind = action.get("action")
    if kind not in FILE_ACTIONS:
        return None
    _, path = _target(action)
    if kind == "create_file" and path and os.path.exists(path):
        return f"overwrite the existing file '{path}'"
    if kind == "open_file" and path and os.path.splitext(path)[1].lower() in RISKY_EXTENSIONS:
        return f"open '{os.path.basename(path)}', which would RUN a program"
    return None


def find_files(query: str, folder=None, limit: int = 15, max_seconds: float = 6.0):
    """Files/folders whose name contains `query`, searching your usual folders."""
    q = query.lower().strip().strip('"')
    if folder:
        roots = [resolve_folder(folder)]
    else:
        roots = [known_folder_path(k) for k in ("desktop", "documents", "downloads",
                                                 "pictures", "music", "videos")]
    found, start = [], time.time()
    for root in [r for r in roots if r and os.path.isdir(r)]:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(".") and d.lower() not in SKIP_DIRS]
            for name in dirnames + filenames:
                if q in name.lower():
                    found.append(os.path.join(dirpath, name))
            if len(found) >= limit or time.time() - start > max_seconds:
                return found[:limit]
    return found[:limit]


def run(action) -> str:
    """Do a file action. Returns a short result string for the history."""
    kind = action.get("action")
    if kind == "screenshot":
        import mss
        folder = os.path.join(known_folder_path("pictures"), "Screenshots")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("screenshot_%Y-%m-%d_%H-%M-%S.png"))
        MSS = getattr(mss, "MSS", None) or mss.mss
        with MSS() as sct:
            sct.shot(mon=1, output=path)
        return f"saved a screenshot to {path}"
    if kind == "find_files":
        hits = find_files(str(action.get("query", "")), action.get("folder"))
        if not hits:
            return f"no files or folders named like '{action.get('query')}' found"
        return (f"found {len(hits)}: " + " | ".join(hits) +
                ' (to open one: {"action": "open_file", "path": "<full path>"})')
    folder, path = _target(action)
    if folder is None:
        return (f"ERROR: folder '{action.get('folder')}' not found. Known folders: "
                "Pictures (Images), Documents, Desktop (Bureau), "
                "Downloads (Téléchargements), Music, Videos, or a full path.")
    try:
        if kind == "create_file":
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(action.get("text", "")))
            if action.get("open"):
                os.startfile(path)  # opens in the default app (Notepad for .txt)
                time.sleep(2.0)
                return f"created and opened {path}"
            return f"created {path}"
        if kind == "open_file":
            if not os.path.exists(path):
                files = sorted(os.listdir(folder))[:20]
                return f"ERROR: {os.path.basename(path)} not found. Folder contains: {', '.join(files)}"
            os.startfile(path)
            time.sleep(2.0)
            return f"opened {path}"
        if kind == "open_folder":
            os.startfile(folder)
            time.sleep(1.5)
            return f"opened folder {folder}"
        if kind == "list_folder":
            names = sorted(os.listdir(folder))
            shown = ", ".join(names[:30]) + (f" (+{len(names) - 30} more)" if len(names) > 30 else "")
            return f"{folder} contains: {shown or '(empty)'}"
    except OSError as exc:
        return f"ERROR: {exc}"
    return f"ERROR: unknown file action '{kind}'"


if __name__ == "__main__":
    for key in KNOWN_FOLDER_IDS:
        print(f"{key:<10} -> {known_folder_path(key)}")
    print("\n'Images' resolves to:", resolve_folder("Images"))
    print(run({"action": "list_folder", "folder": "Images"}))