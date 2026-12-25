"""Экзамен поиска документов: вымышленный архив и просьбы, в которых компания названа по-другому. Сколько нужных документов поиск ставит первым сам и сколько с ИИ.
Запуск: ekzamen_poisk.py МОДЕЛЬ [ЧАСТЬ ИЗ], где МОДЕЛЬ это 4b, 35b, адрес сервера с ИИ или «без» (только слова)."""
import os
import sys
import tempfile
import time

sys.path[:0] = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'), os.path.dirname(os.path.abspath(__file__))]
import arhiv  # noqa: E402
import llm  # noqa: E402
import poisk  # noqa: E402
import remote  # noqa: E402

NAMES = {'север':0,'рельсы':1,'магистраль':2,'алатау':3,'дельта':4,'байкал':5,'урал':6,'чжэнчжоу':7,'циндао':8,'кедр':9,'селятино':10,'ип':11,'волга':12,'достык':13,'янтарь':14,'тихий':15,'омега':16,'сибирь':17,'шанхай':18,'парус':19,'гранит':20,'хоргос':21,'вектор':22,'лазурит':23}
HARD = [  # (просьба, вид документа, компания): слов мало, название в переводе, с опечаткой или описано
('договор с Pacific Stevedoring','договор','тихий'),('акт сверки с тихоокеанцами','акт сверки','тихий'),('доверенность Pacific Stevedoring','доверенность','тихий'),
('допник с шанхай фикшн','дополнительное соглашение','шанхай'),('контракт с китайцами из Чжэнчжоу','договор','чжэнчжоу'),('контракт с заводом резины из Циндао','договор','циндао'),
('договор с Demo Rubber','договор','циндао'),('сверка с казахами из Хоргоса','акт сверки','хоргос'),('договор с мебельщиками','договор','кедр'),('сверка с Кедром по мебели','акт сверки','кедр'),
('договор с канцелярией','договор','лазурит'),('допник с охранной фирмой','дополнительное соглашение','вектор'),('договор на терминал в Селятино','договор','селятино'),('договор с предпринимателем Пробниковым','договор','ип'),
('доп соглашение с IE Probnikov','дополнительное соглашение','ип'),('сверка Северный экспресс','акт сверки','север'),('письмо Северного экспресса про новый расчётный счёт','письмо','север'),('кто менял реквизиты: Алатау','письмо','алатау'),
('договр с релсами','договор','рельсы'),('контракт Baikal Transit','договор','байкал'),('контракт с Golden Delta','договор','дельта'),('дог. Урал Метал','договор','урал'),('сверка Янтарьфрахт','акт сверки','янтарь'),
('Amber Freight договор','договор','янтарь'),('сверка с Sail Broker','акт сверки','парус'),('доп.согл. Гранит-Склад','дополнительное соглашение','гранит'),('договор с Khorgos Gate LLP','договор','хоргос'),
('сверку по волге контейнерам','акт сверки','волга'),('договор ТОО Достык-Логистик','договор','достык'),('допник Vector Security','дополнительное соглашение','вектор'),('сверка с Омега-сервисом','акт сверки','омега'),
('договор Siberia Wagon','договор','сибирь'),('допник с сибирскими вагонами','дополнительное соглашение','сибирь'),('договор на магистраль, восточный','договор','магистраль'),('контракт с машиностроителями из Китая','договор','чжэнчжоу'),
('письмо от шанхайцев о смене счёта','письмо','шанхай'),('доверенность на водителя от Урала','доверенность','урал'),('доверенность от Пикчер Шиппинг','доверенность','шанхай')]


def ai(name):
    if name == 'без':
        return None, None
    if name.startswith('http'):
        server = remote.Remote()
        server.check(name, '')
        server.turn_on()
        return llm.Engine(server), {**server.card(), 'id': server.now['model'], 'strict': True}
    model = next(m for m in llm.MODELS if m['id'] == name)
    model['path'] = os.path.join(llm.models_dir(), model['file'])
    if not os.path.exists(model['path']):
        llm.Download()._fetch(model)
    llm.Engine.threads = lambda self: os.cpu_count()
    return llm.Engine(), model


class Known(poisk.Search):
    """Поиск по готовому архиву, без папок на диске."""

    def __init__(self, engine, model, index):
        self.engine, self.index, self.roots, self.stopped, self.job, self.fixed = engine, index, [], False, None, model


def main():
    docs = arhiv.corpus(1)
    index, by = poisk.Index(os.path.join(tempfile.mkdtemp(), 'poisk.sqlite')), {}
    for d in docs:
        index.name('архив', d['path'], 1, d['id'])
        index.put(i := index.db.execute('SELECT id FROM files WHERE path = ?', (d['path'],)).fetchone()[0], d['path'], d['text'])
        by[i] = d
    engine, model = ai(sys.argv[1])
    part, of = map(int, sys.argv[2:4] or (0, 1))
    tasks = [(q, {d['id'] for d in docs if d['kind'] == kind and d['firm'] == NAMES[who]}) for q, kind, who in HARD]
    tasks = [t for t in tasks if t[1]] + [(q, right) for q, right, _ in arhiv.questions(docs, 9)[:20]]
    words = picked = 0
    tasks = tasks[part::of]
    for query, right in tasks:
        t, found = time.time(), index.find(query, 8)
        a = bool(found) and by[found[0]['id']]['id'] in right
        words, line = words + a, ''
        if model:
            s = Known(engine, model, index)
            s.job = {'cancel': False, 'results': [], 'why': '', 'error': '', 'ai': False, 'stage': ''}
            s._pick(s.job, model, query, found)
            top = s.job['results'][0] if s.job['results'] else None
            b = bool(top) and by[top['id']]['id'] in right
            picked, line = picked + b, f' | с ИИ {"да" if b else "НЕТ"}, {time.time() - t:.0f} с: {s.job["why"] or s.job["error"]}'
        print(f'{query} | словами {"да" if a else "нет"}{line}', flush=True)
    print(f'ИТОГ {sys.argv[1]}: из {len(tasks)} первым словами {words}' + (f', с ИИ {picked}' if model else ''))
    if engine:
        engine.stop()


if __name__ == '__main__':
    main()
