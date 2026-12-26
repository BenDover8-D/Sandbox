import os
import plistlib
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import zapusk  # noqa: E402
import zhurnal  # noqa: E402


def test_falls_and_opens_again():
    codes, waits = iter([1, 1, 1, 1, 1, 0]), []
    zapusk.guard(lambda: next(codes), waits.append, lambda: 0)
    assert waits == [10, 30, 60, 300, 300]  # а на обычном закрытии остановился


def test_long_work_starts_count_again():
    codes, waits, now = iter([1, 1, 1, 0]), [], iter([0, 1, 10, 20, 30, 9000, 9001, 9002])
    zapusk.guard(lambda: next(codes), waits.append, lambda: next(now))
    assert waits == [10, 30, 10]


def test_mac_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'darwin')
    monkeypatch.setattr(zapusk, 'AGENT', str(tmp_path / 'a' / 'x.plist'))
    monkeypatch.setattr(zapusk, 'MAIN', '/A/Поручение экспедитору.app/Contents/Resources/app/main.py')
    zapusk.mend()
    assert zapusk.state() == {'can': True, 'on': False, 'windows': False}  # сам автозапуск не включается
    zapusk.set(True)
    d = plistlib.load(open(zapusk.AGENT, 'rb'))
    assert zapusk.state()['on'] and d['RunAtLoad'] and d['ProgramArguments'][2] == '/A/Поручение экспедитору.app'
    monkeypatch.setattr(zapusk, 'MAIN', '/B/П.app/Contents/Resources/app/main.py')
    zapusk.mend()
    assert plistlib.load(open(zapusk.AGENT, 'rb'))['ProgramArguments'][2] == '/B/П.app'
    zapusk.set(False)
    zapusk.set(False)
    assert not zapusk.state()['on']


def test_not_installed():
    if sys.platform == 'linux':
        zapusk.set(True)
        assert zapusk.state() == {'can': False, 'on': False, 'windows': False}


def test_journal_keeps_no_words(tmp_path, monkeypatch):
    monkeypatch.setattr(zhurnal.llm, 'data_dir', lambda: str(tmp_path))
    assert zhurnal.read() == ''
    try:
        raise ValueError('ООО «Ромашка», ставка 100')
    except ValueError:
        zhurnal.fault('поручение')
    assert 'ValueError test_zapusk.py:' in zhurnal.read() and 'Ромашка' not in zhurnal.read()
    monkeypatch.setattr(zhurnal, 'MOST', 300)
    for i in range(100):
        zhurnal.note(f'строка {i}')
    assert os.path.getsize(zhurnal.path()) < 2000 and zhurnal.read().endswith('строка 99\n')
