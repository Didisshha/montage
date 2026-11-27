"""Word timestamps for a short window of the source (re-decoded with a names prompt), plus a 20 ms energy profile.
usage: winwords.py SRC t0 t1 'prompt' """
import sys, subprocess, numpy as np
from faster_whisper import WhisperModel
src, t0, t1, prompt = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t0), "-t", str(t1 - t0), "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
a = np.frombuffer(raw, np.float32)
m = WhisperModel("medium", device="cpu", compute_type="int8")
segs, _ = m.transcribe(a * 1.0, language="ru", beam_size=8, initial_prompt=prompt, word_timestamps=True, temperature=0)
for s in segs:
    print(" ".join(f"{w.word.strip()}@{t0 + w.start:.2f}-{t0 + w.end:.2f}" for w in s.words))
h = 320
for i in range(0, len(a) - h, 400):
    db = 20 * np.log10(np.sqrt((a[i:i + h] ** 2).mean()) + 1e-9)
    print(f"{t0 + i / 16000:8.3f} {db:6.1f} " + "#" * max(0, int((db + 70) / 2)))
