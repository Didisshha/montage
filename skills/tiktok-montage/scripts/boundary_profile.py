"""Energy profile (25 ms steps) around given times of the source, with the transcript's word boundaries.
Use it to place every phrase boundary: Whisper's word times are often 0.1-0.3 s off, and a deep dip can be a plosive
closure INSIDE a word (e.g. «Олим|пиада»), so look at the whole picture before choosing.
usage: python3 boundary_profile.py SRC words.json t1 [t2 ...]   (prints +-0.35 s around each t)"""
import sys, json, subprocess, numpy as np
src, wj = sys.argv[1], sys.argv[2]
a = np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout, np.float32)
ws = [w for s in json.load(open(wj, encoding="utf-8")) for w in s["words"]]
h = 320
for t in map(float, sys.argv[3:]):
    print(f"--- around {t}")
    for k in range(-14, 15):
        tt = t + k * 0.025; i = int(tt * 16000); db = 20 * np.log10(np.sqrt((a[i:i + h] ** 2).mean()) + 1e-9)
        near = [w["w"] for w in ws if (w.get("s", w.get("start")) <= tt + 0.0125) and (w.get("e", w.get("end")) >= tt - 0.0125)]
        print(f"{tt:8.3f} {db:6.1f} " + "#" * max(0, int((db + 70) / 2)) + ("   " + ",".join(near) if near else ""))
