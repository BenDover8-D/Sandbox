"""Озвучка карточек ленты и псалмов: audio/c/<книга>-<глава>-<стих>.mp3, audio/p/<псалом>.mp3, audio/marks.json.

Нужны ffmpeg, pip install sherpa-onnx numpy и распакованная модель Supertonic 3 (код MIT, веса OpenRAIL-M):
https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2
Запуск: python tools/build_audio.py МОДЕЛЬ [голос 0-9] [c|p]. Без последнего параметра озвучивает и карточки (c), и псалмы (p).
Готовые файлы не пересоздаёт, если текст и голос не изменились.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "audio"
MODEL = Path(sys.argv[1])
VOICE, SPEED, STEPS, PAUSE = int(sys.argv[2]) if len(sys.argv) > 2 else 0, 0.9, 10, 0.5
ONLY = sys.argv[3] if len(sys.argv) > 3 else ""
tts = None


def clean(t):
    return re.sub(r"\s+", " ", re.sub(r"[\[\]«»„“\"]", "", t)).strip()


def start():
    global tts
    import sherpa_onnx as so
    f = {k: str(MODEL / f"{k}.int8.onnx") for k in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")}
    tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(num_threads=1, supertonic=so.OfflineTtsSupertonicModelConfig(
        **f, tts_json=str(MODEL / "tts.json"), unicode_indexer=str(MODEL / "unicode_indexer.bin"), voice_style=str(MODEL / "voice.bin")))))


def speak(text):
    import sherpa_onnx as so
    g = so.GenerationConfig()
    g.sid, g.speed, g.num_steps, g.extra = VOICE, SPEED, STEPS, {"lang": "ru"}
    out = tts.generate(clean(text), g)
    return out.sample_rate, np.array(out.samples, dtype="float32")


def build(job):
    """Возвращает начало каждой части в секундах."""
    target, parts = job
    marks, data, total = [], [], 0
    for part in parts:
        rate, x = speak(part)
        x = np.concatenate([x, np.zeros(int(rate * PAUSE), "float32")])
        marks.append(round(total / rate, 1))
        total += len(x)
        data.append(x)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-", "-af", "loudnorm=I=-17:TP=-1.5",
                    "-ar", "24000", "-b:a", "40k", "-map_metadata", "-1", "-f", "mp3", str(temp)], input=np.concatenate(data).tobytes(), check=True)
    os.replace(temp, target)
    return marks


def main():
    feed = json.loads((ROOT / "data/feed.json").read_text())["cards"]
    psalms = json.loads((ROOT / "data/b/19.json").read_text())
    jobs = {f"c/{c['b']}-{c['c']}-{c['v']}": [c["text"]] for c in feed}
    jobs |= {f"p/{i}": verses for i, verses in enumerate(psalms, 1)}
    assert len(jobs) == len(feed) + len(psalms), "две карточки с одним адресом"
    index = OUT / "marks.json"
    old = json.loads(index.read_text()) if index.exists() else {"sums": {}, "p": {}}
    sums = {k: hashlib.sha256("\n".join([f"supertonic3 {VOICE} {SPEED} {STEPS}", *v]).encode()).hexdigest()[:12] for k, v in jobs.items()}
    todo = [k for k in jobs if k.startswith(ONLY) and (old["sums"].get(k) != sums[k] or not (OUT / f"{k}.mp3").exists())]

    def write():
        index.parent.mkdir(exist_ok=True)
        index.write_text(json.dumps(old, separators=(",", ":"), sort_keys=True))

    with ProcessPoolExecutor(os.cpu_count(), initializer=start) as pool:
        for k, marks in zip(todo, pool.map(build, ((OUT / f"{k}.mp3", jobs[k]) for k in todo))):
            old["sums"][k] = sums[k]
            if k.startswith("p/"):
                old["p"][k[2:]] = marks
            write()
    print("создано", len(todo), "всего", len(jobs))


if __name__ == "__main__":
    main()
