"""Озвучка голосом владельца через ElevenLabs. Те же файлы и audio/marks.json, что у build_audio.py.

Запуск: python tools/build_voice.py c/ [лимит кредитов]   (c/ - карточки, p/ - псалмы, p/22 - один псалом)
Переменные: ELEVENLABS_API_KEY и ELEVENLABS_VOICE (ID голоса). Нужен платный тариф: записи бесплатного нельзя использовать в платном приложении.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "audio"
ROOT = OUT.parent
VOICE, MODEL = os.environ["ELEVENLABS_VOICE"], "eleven_multilingual_v2"
SETTINGS = {"stability": 0.6, "similarity_boost": 0.8, "speed": 0.85}
PAUSE = 0.6


def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"[\[\]«»„“\"]", "", t)).strip()


def speak(text):
    body = json.dumps({"text": clean(text), "model_id": MODEL, "voice_settings": SETTINGS}).encode()
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE}?output_format=mp3_44100_128", body,
                                 {"Content-Type": "application/json", "User-Agent": "glas-audio/1.0", "xi-api-key": os.environ.get("ELEVENLABS_API_KEY", "")})
    with urllib.request.urlopen(req, timeout=120) as r:
        mp3, cost = r.read(), int(r.headers.get("character-cost") or 0)
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ar", "44100", "-ac", "1", "-"], input=mp3, check=True, capture_output=True).stdout
    return pcm, cost


def build(key, parts):
    target, marks, data, cost = OUT / f"{key}.mp3", [], b"", 0
    for part in parts:
        pcm, c = speak(part)
        marks.append(round(len(data) / 88200, 1))
        data += pcm + b"\0\0" * int(44100 * PAUSE)
        cost += c
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "44100", "-ac", "1", "-i", "-", "-af", "loudnorm=I=-17:TP=-1.5",
                    "-ar", "44100", "-b:a", "64k", "-map_metadata", "-1", "-f", "mp3", str(temp)], input=data, check=True)
    os.replace(temp, target)
    return marks, cost


def main():
    only, budget = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 5000
    jobs = {f"c/{c['b']}-{c['c']}-{c['v']}": [c["text"]] for c in json.loads((ROOT / "data/feed.json").read_text())["cards"]}
    jobs |= {f"p/{i}": v for i, v in enumerate(json.loads((ROOT / "data/b/19.json").read_text()), 1)}
    index, spent = OUT / "marks.json", 0
    old = json.loads(index.read_text())
    sums = {k: hashlib.sha256(json.dumps([VOICE, MODEL, SETTINGS, PAUSE, v]).encode()).hexdigest()[:12] for k, v in jobs.items()}
    todo = [k for k in jobs if (k.startswith(only) if only.endswith("/") else k == only) and old["sums"].get(k) != sums[k]]
    with ThreadPoolExecutor(3) as pool:
        for i in range(0, len(todo), 3):
            if spent >= budget:
                print("остановлено: лимит кредитов")
                break
            for k, (marks, cost) in zip(todo[i:i + 3], pool.map(lambda k: build(k, jobs[k]), todo[i:i + 3])):
                spent += cost
                old["sums"][k] = sums[k]
                if k.startswith("p/"):
                    old["p"][k[2:]] = marks
                index.write_text(json.dumps(old, separators=(",", ":"), sort_keys=True))
    print("озвучено", sum(old["sums"].get(k) == sums[k] for k in todo), "из", len(todo), "кредитов", spent)


if __name__ == "__main__":
    main()
