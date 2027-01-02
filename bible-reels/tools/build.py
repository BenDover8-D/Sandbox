#!/usr/bin/env python3
"""Собирает data/ из Zefania XML (Синодальный перевод, изд. 1956).

python3 -I tools/build.py путь/к/SF_2009-01-20_RUS_RST.xml
Исходник хранит еврейскую нумерацию. Псалмы переводятся по меткам «(21:1)»,
остальные книги переразбиваются на главы по tools/canon.json (числа стихов
синодального канона, сверены с таблицей canon_synodal библиотеки SWORD).
"""
import json, re, sys
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
CANON = json.loads((ROOT / "tools/canon.json").read_text("utf-8"))
NAMES = """Бытие|Быт;Исход|Исх;Левит|Лев;Числа|Чис;Второзаконие|Втор;Иисус Навин|Нав;Судьи|Суд;Руфь|Руф;1-я Царств|1Цар;2-я Царств|2Цар;3-я Царств|3Цар;4-я Царств|4Цар;1-я Паралипоменон|1Пар;2-я Паралипоменон|2Пар;Ездра|Езд;Неемия|Неем;Есфирь|Есф;Иов|Иов;Псалтирь|Пс;Притчи|Притч;Екклесиаст|Еккл;Песнь Песней|Песн;Исаия|Ис;Иеремия|Иер;Плач Иеремии|Плач;Иезекииль|Иез;Даниил|Дан;Осия|Ос;Иоиль|Иоил;Амос|Ам;Авдий|Авд;Иона|Ион;Михей|Мих;Наум|Наум;Аввакум|Авв;Софония|Соф;Аггей|Агг;Захария|Зах;Малахия|Мал;От Матфея|Мф;От Марка|Мк;От Луки|Лк;От Иоанна|Ин;Деяния|Деян;К Римлянам|Рим;1-е Коринфянам|1Кор;2-е Коринфянам|2Кор;К Галатам|Гал;К Ефесянам|Еф;К Филиппийцам|Флп;К Колоссянам|Кол;1-е Фессалоникийцам|1Фес;2-е Фессалоникийцам|2Фес;1-е Тимофею|1Тим;2-е Тимофею|2Тим;К Титу|Тит;К Филимону|Флм;К Евреям|Евр;Иакова|Иак;1-е Петра|1Пет;2-е Петра|2Пет;1-е Иоанна|1Ин;2-е Иоанна|2Ин;3-е Иоанна|3Ин;Иуды|Иуд;Откровение|Откр"""
NAMES = [n.split("|") for n in NAMES.split(";")]
# Порядок русских изданий: соборные послания идут перед посланиями Павла.
ORDER = [*range(1, 45), *range(59, 66), *range(45, 59), 66]
TITLE = re.compile(
    r"^(Псал(ом|мы?)\b|Начальнику хора|Молитва (Моисея|Давида|страждущего|его)|Песнь|Хвала Давида|Учение|"
    r"Плачевная|Аллилуия|\(|На (\[|духов|струнн|восьми|музык|Шошан|Гефском|Махалаф)|По смерти Лабена|"
    r"При появлении|Раба Господня Давида|В воспоминание|(Писание )?Давида\b|Соломона\.|О Соломоне|О голубице|"
    r"Сынов Кореевых|Кореевых сынов|Не погуби|Идифума|Асафа)")
TITLE_2ND = {17: 1, 50: 2, 51: 2, 53: 2, 59: 2}  # сколько первых стихов занимает надписание


def read(path):
    books = {}
    for b in ET.parse(path).getroot().iter("BIBLEBOOK"):
        n, chs = int(b.get("bnumber")), {}
        for ch in b.findall("CHAPTER"):
            c = int(ch.get("cnumber"))
            for v in ch.findall("VERS"):
                text = " ".join("".join(v.itertext()).replace("|", " ").split())
                text = re.sub(r"(?<=[а-яА-Я])–(?=[а-яА-Я])", "-", text)
                text = re.sub(r"^Псалом (?=Воспойте)", "Псалом. ", text)  # опечатка исходника, Пс 97:1
                cc, vv = c, int(v.get("vnumber"))
                if n == 19 and (m := re.match(r"\((\d+):(\d+)\)\s*", text)):
                    cc, vv, text = int(m[1]), int(m[2]), text[m.end():]
                chs.setdefault(cc, {})[vv] = text
        for c, vs in chs.items():
            assert sorted(vs) == list(range(1, len(vs) + 1)), (n, c, "пропуск стихов")
        assert sorted(chs) == list(range(1, len(chs) + 1)), (n, "пропуск глав")
        flat = [chs[c][v] for c in sorted(chs) for v in sorted(chs[c])]
        canon = CANON[str(n)]
        assert len(flat) == sum(canon), (n, "число стихов не сходится с каноном")
        it = iter(flat)
        books[n] = [[next(it) for _ in range(k)] for k in canon]
    assert len(books) == 66 and len(books[19]) == 150
    return books


def untitled(text):
    """Стих без надписания псалма («Псалом Давида.»)."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    while parts and TITLE.search(parts[0]):
        parts.pop(0)
    return " ".join(parts)


def incipit(num, ps):
    """Первая строка псалма."""
    body = ps[TITLE_2ND.get(num, 0):]
    line = clean(next(filter(None, map(untitled, body))))
    return line if len(line) <= 80 else line[:80].rsplit(" ", 1)[0].rstrip(",;:–- ") + "…"


def clean(t):
    return re.sub(r"[\[\]]", "", t)


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")


def main():
    books = read(sys.argv[1])
    for n, chs in books.items():
        dump(ROOT / f"data/b/{n}.json", chs)
    dump(ROOT / "data/index.json", {
        "books": [{"n": n, "t": NAMES[n-1][0], "a": NAMES[n-1][1], "c": len(books[n])} for n in ORDER],
        "psalms": [incipit(i, p) for i, p in enumerate(books[19], 1)],
    })
    src = json.loads((ROOT / "tools/feed.src.json").read_text("utf-8"))
    cards = []
    for b, c, v1, v2, topic, scene, note, more in src["cards"]:
        verses = books[b][c-1][v1-1:v2]
        assert len(verses) == v2 - v1 + 1, (b, c, v1, v2)
        if b == 19:
            verses = [x for x in map(untitled, verses) if x]
        mb, mc, mv = map(int, more.split(":"))
        assert books[mb][mc-1][mv-1]
        cards.append(dict(b=b, c=c, v=v1, e=v2, topic=topic, scene=scene, note=note,
                          more=None if (mb, mc) == (b, c) else [mb, mc, mv], text=clean(" ".join(verses))))
    dump(ROOT / "data/feed.json", {"topics": src["topics"], "cards": cards, "sets": src["sets"]})
    print(sum(len(c) for b in books.values() for c in b), "стихов,", len(cards), "карточек")


if __name__ == "__main__":
    main()
