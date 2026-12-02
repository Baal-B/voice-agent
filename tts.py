"""
Step 2 - The agent's MOUTH
Text to speech, fully offline and free.

On Windows it talks to the built-in Windows voice (SAPI) directly, creating
ONE voice object per thread and reusing it. (The first version created a new
pyttsx3 engine for every sentence; in long sessions those weren't released and
Windows eventually ran out of memory: "ressources mémoire insuffisantes".)
Elsewhere, or if that fails, it falls back to pyttsx3.

Run it:   python tts.py
"""
import sys
import threading

_local = threading.local()  # one voice per thread (Windows COM objects are per-thread)


class TextToSpeech:
    def __init__(self, rate: int = 175, volume: float = 1.0, voice_index: int = 0):
        self.rate = rate            # words per minute (pyttsx3 style)
        self.volume = volume        # 0.0 - 1.0
        self.voice_index = voice_index

    # ---------- Windows: SAPI directly
    def _sapi(self):
        voice = getattr(_local, "voice", None)
        if voice is None:
            import win32com.client  # comes with pywin32 (installed with pywinauto)
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            voices = voice.GetVoices()
            if self.voice_index < voices.Count:
                voice.Voice = voices.Item(self.voice_index)
            voice.Rate = max(-10, min(10, round((self.rate - 175) / 25)))  # 175 wpm ~ 0
            voice.Volume = int(self.volume * 100)
            _local.voice = voice
        return voice

    def list_voices(self):
        if sys.platform == "win32":
            voices = self._sapi().GetVoices()
            for i in range(voices.Count):
                print(f"[{i}] {voices.Item(i).GetDescription()}")
            return
        import pyttsx3
        engine = pyttsx3.init()
        for i, v in enumerate(engine.getProperty("voices")):
            print(f"[{i}] {v.name}")

    def speak(self, text: str):
        """Say `text` out loud and wait until it's finished. Never raises."""
        if not text:
            return
        print(f"Agent: {text}")
        try:
            if sys.platform == "win32":
                self._sapi().Speak(text)  # synchronous: returns when finished
                return
        except Exception as exc:
            print(f"(Windows voice failed: {exc!r} - trying pyttsx3)")
            _local.voice = None
        try:
            import pyttsx3
            engine = getattr(_local, "engine", None) or pyttsx3.init()
            _local.engine = engine
            engine.setProperty("rate", self.rate)
            engine.setProperty("volume", self.volume)
            engine.say(text)
            engine.runAndWait()
        except Exception as exc:  # the voice must never crash the agent
            print(f"(could not speak: {exc!r})")


if __name__ == "__main__":
    tts = TextToSpeech()
    print("Voices on this computer:")
    tts.list_voices()
    tts.speak("Hello! I am your voice assistant. Step two is working.")
    for i in range(3):  # several sentences in a row: this used to leak memory
        tts.speak(f"Sentence number {i + 1}.")