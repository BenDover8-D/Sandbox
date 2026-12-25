"""Китайские документы для поручения: известные слова, даты и единицы по-русски ещё до ИИ, названия компаний латиницей. Всё вымышлено."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'app'), os.path.join(ROOT, 'tools')]
import ekzamen  # noqa: E402
import kitai  # noqa: E402
import um  # noqa: E402


@pytest.mark.parametrize('was, now', [
    ('净重：43200公斤', 'Вес нетто: 43200 кг'), ('箱型箱量：2个40英尺高箱', 'Количество и тип контейнеров: 2 х 40HC'), ('备货日期：2028年4月5日至4月7日', 'Дата готовности груза: 05.04.2028 – 07.04.2028'),
    ('到货日期：2028年5月20日之前', 'Срок доставки: до 20.05.2028'), ('装货日期：4月17日', 'Дата погрузки: 17.04'), ('发货人：大连蓝鲸电机有限公司', 'Грузоотправитель: Dalian Lanjing Motor Co., Ltd (大连蓝鲸电机有限公司)'),
    ('发货人：青岛绿田食品有限公司 Qingdao Green Field Foods Co., Ltd', 'Грузоотправитель: 青岛绿田食品有限公司 Qingdao Green Field Foods Co., Ltd'), ('地址：辽宁省大连市甘井子区示例路18号', 'Адрес: Liaoning, Dalian, Ganjingzi District, Shili Road, 18'),
    ('线路：大连—满洲里—沃尔西诺', 'Маршрут: Далянь — Маньчжурия — Ворсино'), ('发货人 Shipper: Test Co., Ltd', '发货人 Shipper: Test Co., Ltd'), ('Вес нетто: 10 кг', 'Вес нетто: 10 кг')])
def test_words_of_an_order(was, now):
    assert kitai.russian(was) == now
    assert kitai.russian(now) == now  # второй раз ничего не портится


def test_chinese_request_keeps_right_answers():
    want, docs = ekzamen.load('h1')
    right = {'sender_name': 'Dalian Lanjing Motor Co., Ltd (大连蓝鲸电机有限公司)', 'cargo': 'электродвигатели трёхфазные', 'net_kg': '43200', 'gross_kg': '45696', 'places': '96', 'containers': '2',
             'ready_from': '05.04.2028', 'ready_to': '07.04.2028', 'delivery_to': '20.05.2028', 'tnved': '8501523000', 'rate': '341500'}
    f = um.rules({k: right.get(k, '') for k in want['fields']}, docs, want['company'])['fields']
    assert {k: f[k]['value'] for k in right} == right
    assert f['cargo']['status'] == 'check' and '三相交流电动机' in f['cargo']['note']
    assert f['sender_country']['value'] == 'Китай' and f['route']['value']
    left = um.rules({**dict.fromkeys(want['fields'], ''), **right, 'cargo': '三相交流电动机'}, docs, want['company'])['fields']['cargo']
    assert left['status'] == 'check' and 'по-китайски' in left['note']
