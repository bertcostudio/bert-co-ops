"""Makes original background music for the videos, so every track is ours to use (no licences, $0).

  python social/make_music.py            # writes social/music/bc-*.m4a (generated tracks are parked in social/music-pending/ until alberto vets them) (cheerful 30-second loops)

Small synth in numpy: plucked arpeggios, soft pads, bass, and a light kick/hat groove, in a few keys and tempos.
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 44100
OUT = Path(__file__).resolve().parent / "music"

NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}


def freq(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def chord(root: str, minor: bool, octave: int = 4) -> list[int]:
    r = 12 * (octave + 1) + NOTE[root]
    return [r, r + (3 if minor else 4), r + 7]


def pluck(f: float, dur: float, bright: float = 0.5) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    env = np.exp(-t * 6.0) * np.minimum(1, t * 400)
    w = np.sin(2 * np.pi * f * t) + bright * 0.5 * np.sin(4 * np.pi * f * t) + bright * 0.25 * np.sin(6 * np.pi * f * t)
    return w * env


def pad(fs: list[float], dur: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    env = np.minimum(1, t / 0.3) * np.minimum(1, (dur - t) / 0.3)
    w = sum(np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 1.003 * t) for f in fs)
    return w * env / len(fs)


def kick(dur: float = 0.25) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    f = 110 * np.exp(-t * 25) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14)


def hat(rng: np.random.Generator, dur: float = 0.06) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    n = rng.standard_normal(len(t))
    n = np.diff(n, prepend=0)  # crude high-pass
    return n * np.exp(-t * 60) * 0.25


def add(buf: np.ndarray, x: np.ndarray, at: float, gain: float) -> None:
    i = int(at * SR)
    j = min(len(buf), i + len(x))
    if i < len(buf):
        buf[i:j] += gain * x[: j - i]


def song(key: str, bpm: int, prog: list[tuple[int, bool]], seconds: float, seed: int, pattern: list[int]) -> np.ndarray:
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    bar = 4 * beat
    n = int(SR * seconds)
    L = np.zeros(n)
    R = np.zeros(n)
    root = NOTE[key]
    names = list(NOTE)
    bars = int(seconds / bar) + 1
    for b in range(bars):
        deg, minor = prog[b % len(prog)]
        cname = names[(root + deg) % 12]
        notes = chord(cname, minor, 4)
        t0 = b * bar
        p = pad([freq(m - 12) for m in notes], bar)
        add(L, p, t0, 0.10)
        add(R, p, t0, 0.10)
        bass = pluck(freq(notes[0] - 24), beat * 0.9, 0.2)
        for k in (0, 2):
            add(L, bass, t0 + k * beat, 0.35)
            add(R, bass, t0 + k * beat, 0.35)
        arp = notes + [notes[0] + 12]
        for s in range(8):
            m = arp[pattern[s % len(pattern)] % len(arp)] + 12
            x = pluck(freq(m), beat * 0.6, 0.6)
            pan = 0.35 + 0.3 * (s % 2)
            add(L, x, t0 + s * beat / 2, 0.16 * (1 - pan) * 2)
            add(R, x, t0 + s * beat / 2, 0.16 * pan * 2)
        if b > 0:  # drums come in after the first bar
            for k in range(4):
                add(L, kick(), t0 + k * beat, 0.45)
                add(R, kick(), t0 + k * beat, 0.45)
            for k in range(8):
                h = hat(rng)
                g = 0.5 if k % 2 else 0.25
                add(L, h, t0 + k * beat / 2, g)
                add(R, h, t0 + k * beat / 2, g * 0.8)
    st = np.stack([L, R], axis=1)
    fade = int(SR * 1.0)
    st[:fade] *= np.linspace(0, 1, fade)[:, None]
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    st /= np.max(np.abs(st)) + 1e-9
    return st * 0.85


TRACKS = [
    ("bc-wizard-shop", "C", 112, [(0, False), (7, False), (9, True), (5, False)], [0, 1, 2, 3, 2, 1, 0, 2]),
    ("bc-sunny-mug", "G", 118, [(0, False), (5, False), (7, False), (5, False)], [0, 2, 1, 3, 0, 2, 1, 3]),
    ("bc-cozy-chapter", "F", 96, [(0, False), (9, True), (5, False), (7, False)], [0, 1, 2, 1, 3, 2, 1, 2]),
    ("bc-happy-paws", "D", 124, [(0, False), (7, False), (5, False), (7, False)], [0, 2, 3, 2, 1, 2, 3, 2]),
    ("bc-little-magic", "A", 104, [(0, True), (8, False), (3, False), (10, False)], [0, 1, 2, 3, 1, 2, 3, 0]),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for i, (name, key, bpm, prog, pat) in enumerate(TRACKS):
        st = song(key, bpm, prog, 32.0, seed=i, pattern=pat)
        wav = OUT / f"{name}.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((st * 32767).astype("<i2").tobytes())
        m4a = OUT / f"{name}.m4a"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "aac", "-b:a", "160k", str(m4a)],
                       check=True)
        wav.unlink()
        print(m4a.name)


if __name__ == "__main__":
    main()
