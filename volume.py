"""
Exact volume control.

The model can't SEE the volume, so pressing "volume down" a few times and
hoping was guesswork. This sets an exact level and reports the real result.

Uses pycaw (Windows audio API) when installed: pip install pycaw
Without it, falls back to the media keys: press "down" 50 times (= 0%),
then "up" level/2 times (each press is 2% on Windows).
"""


def _endpoint():
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    speakers = AudioUtilities.GetSpeakers()
    ep = getattr(speakers, "EndpointVolume", None)  # newer pycaw
    if ep is not None:
        return ep
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def get_volume():
    """(percent, muted) or None if pycaw isn't available."""
    try:
        ep = _endpoint()
        return round(ep.GetMasterVolumeLevelScalar() * 100), bool(ep.GetMute())
    except Exception:
        return None


def set_volume(level=None, change=None, mute=None) -> str:
    """level: 0-100 exact.  change: +/- percent.  mute: True/False."""
    try:
        ep = _endpoint()
        if mute is not None:
            ep.SetMute(1 if mute else 0, None)
        if level is not None or change is not None:
            now = ep.GetMasterVolumeLevelScalar() * 100
            target = float(level) if level is not None else now + float(change)
            target = min(max(target, 0), 100)
            ep.SetMasterVolumeLevelScalar(target / 100, None)
            if mute is None:
                ep.SetMute(0, None)  # setting a level also un-mutes
        pct, muted = get_volume()
        return f"volume is now {pct}%" + (" (muted)" if muted else "")
    except ImportError:
        return _with_keys(level, change, mute)
    except Exception as exc:
        return f"ERROR: could not change the volume: {exc}"


def _with_keys(level, change, mute) -> str:
    import pyautogui
    if mute is not None:
        pyautogui.press("volumemute")
        return "toggled mute (install pycaw for exact control: pip install pycaw)"
    if level is not None:
        pyautogui.press("volumedown", presses=50, interval=0.01)
        pyautogui.press("volumeup", presses=round(float(level) / 2), interval=0.01)
        return f"volume set to about {level}% (install pycaw for exact control)"
    steps = round(abs(float(change)) / 2)
    pyautogui.press("volumeup" if float(change) > 0 else "volumedown", presses=steps,
                    interval=0.01)
    return f"volume changed by about {change}% (install pycaw for exact control)"


if __name__ == "__main__":
    print("current:", get_volume())