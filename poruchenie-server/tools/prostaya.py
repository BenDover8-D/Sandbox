"""Проверка на Windows: копия программы ИИ без новых команд процессора запускается и отвечает. Запуск из установленной программы: python prostaya.py"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.environ['LOCALAPPDATA'], 'Programs', 'Poruchenie', 'app'))
import llm  # noqa: E402

engine = llm.Engine()
engine.simple, t = True, time.time()
r = engine.ask(llm.find_model(), 'Отвечай только JSON.', 'Сколько будет два плюс три? Ответ цифрой в поле otvet.', {'otvet': {'type': 'string'}}, lambda *a: None, lambda: False)
print(f'копия без новых команд процессора: {sorted(n[9:-4] for n in os.listdir(os.path.join(llm.data_dir(), "llama-prostaya")) if n.startswith("ggml-cpu-"))}, ответ {r} за {time.time() - t:.0f} с')
engine.stop()
assert '5' in r['otvet']
