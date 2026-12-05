"""Transcreve um áudio local (ogg/opus etc.) em português.
Uso: transcribe-venv\\Scripts\\python.exe transcribe.py <caminho_do_audio> [modelo]
Modelo padrão: small (CPU, int8). Imprime o texto em UTF-8 e salva <audio>.txt ao lado.
"""
import sys, io
from faster_whisper import WhisperModel

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
path = sys.argv[1]
model_name = sys.argv[2] if len(sys.argv) > 2 else "small"
model = WhisperModel(model_name, device="cpu", compute_type="int8")
import subprocess, numpy as np
raw = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", path,
                      "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
segments, info = model.transcribe(audio, language="pt", vad_filter=True)
text = " ".join(s.text.strip() for s in segments).strip()
open(path + ".txt", "w", encoding="utf-8").write(text)
print(text)
