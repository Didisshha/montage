"""Soft, short, tonal sound effects in the spirit of the «Важно» reference: sparse pings/pops that sit UNDER the voice.
usage: python3 make_soft_sfx.py OUT_DIR   (writes WAVs; use OUT_DIR as SFX_DIR for render.py)
Names: ping_soft (1.3 kHz blip, 0.28 s), pop_soft (round 'bloop', 0.09 s), tick_soft (very light tick, 0.03 s),
       intro_soft (0.9 s two-tone rise for the hook), end_soft (0.7 s falling two-tone for the last line)."""
import os, sys, wave, numpy as np
SR = 48000
t_ = lambda d: np.arange(int(SR * d)) / SR


def env(d, a=0.004, r=None):
    t = t_(d); r = r or d * 0.9
    return np.minimum(1, t / a) * np.exp(-t / (r / 4.5))


def tone(f, d, a=0.004, harm=(1.0, 0.18)):
    t = t_(d); x = sum(h * np.sin(2 * np.pi * f * (k + 1) * t) for k, h in enumerate(harm))
    return x * env(d, a)


def norm(x, peak=1.0):
    return (x / (np.max(np.abs(x)) + 1e-9) * peak).astype(np.float32)


def lowpass(x, fc):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, fc, "lowpass", fs=SR, output="sos"), x)


lib = {
    "ping_soft": norm(tone(1318.5, 0.28, 0.005)),
    "pop_soft": norm(lowpass(np.sin(2 * np.pi * np.cumsum(260 + 700 * np.exp(-t_(0.09) * 60)) / SR) * env(0.09, 0.002, 0.08), 3000)),
    "tick_soft": norm(lowpass(np.random.default_rng(5).standard_normal(int(SR * 0.03)) * env(0.03, 0.001, 0.025), 2500)),
    "intro_soft": norm(np.r_[tone(659.3, 0.35, 0.01)[:int(SR * 0.35)], tone(987.8, 0.55, 0.01)]),
    "end_soft": norm(np.r_[tone(987.8, 0.3, 0.01)[:int(SR * 0.3)], tone(659.3, 0.45, 0.01)]),
}
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
for name, x in lib.items():
    with wave.open(os.path.join(out, name + ".wav"), "w") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
print(len(lib), "soft sounds ->", out)
