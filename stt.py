"""
Step 1 - The agent's EARS
Record your voice from the microphone and turn it into text with Whisper.

Run it:   python stt.py
Say something, and it prints what it heard. Say "quit" to stop.
"""
import queue
import sys

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000  # Whisper expects 16 kHz mono audio


class SpeechToText:
    def __init__(self, model_size: str = "base", device: str = "cpu", language: str | None = "en"):
        """
        model_size: "tiny" (fastest) -> "base" -> "small" -> "medium" (most accurate, slowest)
        device:     "cpu", or "cuda" if you have an NVIDIA GPU
        language:   "en" forces English (better for short commands); None = auto-detect
        """
        compute_type = "int8" if device == "cpu" else "float16"
        print(f"Loading Whisper '{model_size}' model (the first run downloads it)...")
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.language = language

    def record(self) -> np.ndarray:
        """Push-to-talk: press Enter to start, Enter again to stop."""
        chunks: queue.Queue = queue.Queue()

        def on_audio(indata, frames, time, status):
            if status:
                print(status, file=sys.stderr)
            chunks.put(indata.copy())

        input("\nPress Enter, then speak your command...")
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=on_audio):
            input("[Recording] Press Enter when you're done.")

        audio = []
        while not chunks.empty():
            audio.append(chunks.get())
        if not audio:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(audio).flatten()

    def transcribe(self, audio: np.ndarray) -> str:
        if audio.size < SAMPLE_RATE * 0.3:  # under 0.3 s = nothing useful
            return ""
        segments, _info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=5,
            vad_filter=True,  # skips silence, reduces made-up words
            condition_on_previous_text=False,
            # A hint for Whisper: commands are in English, but French words
            # (app names, text to type) may appear. Improves "j'ai réussi" etc.
            initial_prompt=(
                "Commands for a computer assistant, in English, sometimes with "
                "French words: Bloc-notes, Calculatrice, j'ai réussi, bonjour, merci."
            ),
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    def listen(self) -> str:
        """Record one utterance and return the text."""
        return self.transcribe(self.record())


if __name__ == "__main__":
    stt = SpeechToText(model_size="base")
    while True:
        text = stt.listen()
        print(f"You said: {text!r}")
        if text.lower().strip(" .!?") in {"quit", "exit", "stop"}:
            print("Bye!")
            break