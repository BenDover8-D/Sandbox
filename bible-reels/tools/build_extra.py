#!/usr/bin/env python3
"""Добавляет неканонические книги, псалом 151 и Книгу Еноха. Запускать после build.py.

python3 -I tools/build_extra.py путь/к/texts.json
texts.json: {"название страницы": [номер версии, викитекст]}, страницы русской Викитеки.
Число стихов сверяется с каноном Synodal библиотеки SWORD.
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# номер, страница, название, сокращение, стихи по главам
BOOKS = [
    (67, "Вторая книга Ездры", "2-я Ездры", "2Езд", [58, 31, 24, 63, 70, 34, 15, 92, 55]),
    (68, "Книга Товита", "Товит", "Тов", [22, 14, 17, 21, 22, 18, 17, 21, 6, 13, 18, 22, 18, 15]),
    (69, "Книга Иудифи", "Иудифь", "Иудиф", [16, 28, 10, 15, 24, 21, 32, 36, 14, 23, 23, 20, 20, 19, 14, 25]),
    (70, "Книга Премудрости Соломона", "Премудрость Соломона", "Прем", [16, 24, 19, 20, 24, 27, 30, 21, 19, 21, 27, 28, 19, 31, 19, 29, 20, 25, 21]),
    (71, "Книга Премудрости Иисуса, сына Сирахова", "Сирах", "Сир", [30, 18, 31, 35, 18, 37, 39, 22, 23, 34, 34, 18, 32, 27, 20, 31, 31, 33, 28, 31, 31, 31, 37, 37, 29, 27, 33, 30, 31, 27, 37, 25, 33, 26, 23, 29, 34, 39, 42, 32, 29, 26, 36, 27, 31, 23, 31, 28, 18, 31, 38]),
    (72, "Послание Иеремии", "Послание Иеремии", "ПослИер", [72]),
    (73, "Книга пророка Варуха", "Варух", "Вар", [22, 35, 38, 37, 9]),
    (74, "Первая книга Маккавейская", "1-я Маккавейская", "1Мак", [64, 70, 60, 61, 68, 63, 50, 32, 73, 89, 74, 53, 53, 49, 41, 24]),
    (75, "Вторая книга Маккавейская", "2-я Маккавейская", "2Мак", [36, 33, 40, 50, 27, 31, 42, 36, 29, 38, 38, 45, 26, 46, 39]),
    (76, "Третья книга Маккавейская", "3-я Маккавейская", "3Мак", [25, 24, 22, 16, 36, 37, 20]),
    (77, "Третья книга Ездры", "3-я Ездры", "3Езд", [40, 48, 36, 52, 56, 59, 70, 63, 47, 60, 46, 51, 58, 48, 63, 78]),
]
ENOCH = 78


def clean(t):
    t = re.sub(r"<!--.*?-->|<ref[^>]*/>|<ref.*?</ref>", "", t, flags=re.S)
    while (new := re.sub(r"\{\{[^{}]*\}\}", "", t)) != t:
        t = new
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"<[^>]+>|'{2,}|^=+.*=+$", "", t, flags=re.M)
    t = " ".join(t.replace("&nbsp;", " ").replace("\xa0", " ").split())
    assert t and not re.search(r"[{}<>|]|&\w+;|\[\[|==", t), t[:200]
    return t


def split(text, pattern):
    """[(метка, текст до следующей метки)]"""
    ms = list(re.finditer(pattern, text, re.M))
    return [(m.groups(), text[m.end():n.start() if n else None]) for m, n in zip(ms, [*ms[1:], None])]


def body(text):
    """Без примечаний и ссылок в конце страницы."""
    return re.split(r"^== *Примечания|^\{\{Библия \(RST\)", text, flags=re.M)[0]


def bible(text):
    chs = {}
    for (c, v), t in split(body(text), r"\{\{стих\|глава=(\d+)\|стих=(\d+)\}\}"):
        ch = chs.setdefault(int(c), [])
        assert int(v) == len(ch) + 1, (c, v, "сбой нумерации")
        ch.append(clean(t))
    assert list(chs) == list(range(1, len(chs) + 1))
    return list(chs.values())


def enoch(text):
    """Главы 1-59, затем отделы 10-20: так размечено само издание."""
    text = body(text[text.index("=== Первый отдел"):])
    cut = text.index("=== Десятый отдел")
    chs = []
    for (c,), t in split(text[:cut], r"\{\{глава\|(\d+)\|(?:\{\{\w+\|\d+\}\}\.?|[IVXL.]+)\}\}"):
        assert int(c) == len(chs) + 1, c
        first = re.split(r"\{\{стих\|", t)[0]
        vs = [clean(first)]
        for (cc, v), x in split(t, r"\{\{стих\|(\d+)\|(\d+)\}\}"):
            if int(v) != len(vs) + 1 or cc != c:
                print("  Енох: в источнике", f"{cc}:{v}, по порядку {c}:{len(vs) + 1}")
            vs.append(clean(x))
        chs.append(vs)
    assert len(chs) == 59
    for (c,), t in split(text[cut:], r"\{\{глава\|(\d+)\}\}"):
        assert int(c) == len(chs) - 49, c
        vs = []
        for (v,), x in split(t, r"^(\d+)\.?\s*(?=\D)"):
            if int(v) != len(vs) + 1:
                print("  Енох: в источнике отдел", f"{c}:{v}, по порядку {len(vs) + 1}")
            vs.append(clean(x))
        chs.append(vs)
    assert len(chs) == 70
    return chs


def dump(path, obj):
    (ROOT / path).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")


def main():
    src = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    index = json.loads((ROOT / "data/index.json").read_text("utf-8"))
    index["books"] = [b for b in index["books"] if b["n"] <= 66]
    for n, page, title, short, canon in BOOKS:
        rev, text = src[page]
        chs = bible(text)
        assert [len(c) for c in chs] == canon, (page, [(i + 1, len(c), k) for i, (c, k) in enumerate(zip(chs, canon)) if len(c) != k])
        if n == 71:  # предисловие к греческому переводу стоит в источнике перед первым стихом
            pre = clean(re.search(r"\nПредисловие(.*?)\{\{стих\|", text, re.S)[1])
            chs[0][0] = f"[Предисловие. {pre}] {chs[0][0]}"
        dump(f"data/b/{n}.json", chs)
        index["books"].append({"n": n, "t": title, "a": short, "c": len(chs), "k": 1})
    chs = enoch(src["Книга Еноха"][1])
    dump(f"data/b/{ENOCH}.json", chs)
    # o: после скольких глав счёт переходит на отделы
    index["books"].append({"n": ENOCH, "t": "Книга Еноха", "a": "Енох", "c": len(chs), "k": 2, "o": 59})

    psalms = json.loads((ROOT / "data/b/19.json").read_text("utf-8"))[:150]
    extra = [clean(t) for _, t in split(body(src["Псалтирь"][1]), r"\{\{стих\|глава=(151)\|стих=(\d+)\}\}")]
    assert len(extra) == 7
    extra[0] = "[Псалом Давида на единоборство с Голиафом.] " + extra[0]  # в источнике надписание стоит перед стихами
    extra[6] = extra[6].removesuffix("]")
    dump("data/b/19.json", [*psalms, extra])
    index["psalms"] = [*index["psalms"][:150], "Я был меньший между братьями моими"]
    next(b for b in index["books"] if b["n"] == 19)["c"] = 151
    dump("data/index.json", index)
    print("книг:", len(index["books"]), "стихов Еноха:", sum(map(len, chs)))


if __name__ == "__main__":
    main()
