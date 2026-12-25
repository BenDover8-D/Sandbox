"""Китайский: упрощённые и традиционные иероглифы как одно и то же, чтение латиницей, даты, виды документов и просьбы на китайском.
Отвечает программа всегда по-русски: здесь китайский только читается."""
import functools
import os
import re

HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
RUN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]+')
GAP = re.compile(r'(?<=[\u4e00-\u9fff，。、；：（）《》])[ \t]+(?=[\u4e00-\u9fff，。、；：（）《》])')
WIDE = {c: c - 0xfee0 for c in range(0xff01, 0xff5f)} | {0x3000: 32}
DIGIT = {c: str(i) for i, c in enumerate('〇一二三四五六七八九')} | {'零': '0', '○': '0'}
FIRM = re.compile(r'股份有限(?:责任)?公司|有限责任公司|有限公司|(?:集团)?公司|集团')
OWNER = re.compile(r'[\u4e00-\u9fff()]{2,40}(?:公司|集团|工厂|商行|经营部|事务所)')  # название компании целиком
YMD = re.compile(r'(?<!\d)((?:19|20)\d\d)\s?年\s?(\d{1,2})\s?月(?:\s?(\d{1,2})\s?[日号])?')

# вид документа: как он назван по-китайски. Порядок важен: «补充协议» раньше «协议»
KINDS = (('дополнительное соглашение', '补充协议书?|补充合同|变更协议'), ('акт сверки', '对账单|对账函|对帐单|往来对账|对账'), ('упаковочный лист', '装箱单|包装单|箱单'), ('декларация', '报关单'),
         ('доверенность', '授权委托书|授权书'), ('заявка', '(?:货运|运输|托运|订舱|货物运输|代理)委托书|委托单|托运单|订舱单|运输申请|订单|委托书'), ('накладная', '提单|联运单|国际货协运单|货协运单|运单|送货单'),
         ('инвойс', '商业发票|形式发票|增值税(?:专用|普通)?发票|电子发票|发票'), ('платёжное поручение', '付款凭证|电汇凭证|汇款单|付款回单|银行回单|付款单|水单'), ('акт', '验收单|验收报告|验收证明|完工(?:证明|确认书?)|服务确认[书单]|结算单'),
         ('счёт', '付款通知书?|请款单|缴费通知单?|账单|帐单'), ('лист согласования', '审批[表单]|会签单'), ('приложение', '附件|附录|附表'), ('письмо', '通知函|告知函|说明函|信函|公函|函件|函'),
         ('справка', '证明书?'), ('договор', '合同书?|协议书?|合约'))
TITLE = [(k, re.compile(rf'(?:^|[^\u4e00-\u9fff])[\u4e00-\u9fff()]{{0,24}}?(?:{v})(?![\u4e00-\u9fff]|\s*[)»"”])')) for k, v in KINDS]
MANY = {'акт': 'акты', 'счёт': 'счета', 'договор': 'договоры', 'инвойс': 'инвойсы', 'накладная': 'накладные'}
MONTH = 'январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split()
FILL = re.compile('请问|请|帮我|帮忙|我们?需要|我们?想要|我们?要|需要|麻烦|查找|查询|寻找|搜索|找一下|找到|找出|找|发给我|发我|给我|看一下|看看|一下|一份|一张|文件|文档|资料|关于|之间|签订|签署|有没有|哪里|在哪儿?|谢谢|编号|号码|的|吗')


@functools.cache
def _table():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'han.txt'), encoding='utf-8') as f:
        _, old, new, *rows = f.read().rstrip('\n').split('\n')
    return str.maketrans(old, new), {c: k for k, chars in (r.split(' ') for r in rows) for c in chars}


def has(text):
    return bool(HAN.search(text))


def _date(m):
    """二〇二六年三月十二日 → 2026年3月12日"""
    def number(s):
        s = re.sub('廿', '二十', s)
        if '十' in s:
            a, b = s.split('十')[:2]
            return str(int(DIGIT.get(a, '1')) * 10 + int(DIGIT.get(b, '0')))
        return ''.join(DIGIT.get(c, c) for c in s)
    return ''.join(number(x) if i % 2 == 0 else x for i, x in enumerate(re.split('([年月日号])', m[0])))


def simple(text):
    """Упрощённые иероглифы, обычные цифры и знаки, даты цифрами."""
    if not has(text):
        return text
    text = GAP.sub('', text.translate(_table()[0]).translate(WIDE).replace('　', ' '))
    return re.sub(r'[〇○零一二三四五六七八九]{4}年(?:[一二三四五六七八九十]{1,3}月(?:[一二三四五六七八九十廿]{1,3}[日号])?)?', _date, text)


def glued(text):
    """Распознанный скан: между иероглифами появляются лишние пробелы."""
    return GAP.sub('', text) if len(re.findall('[\u4e00-\u9fff] (?=[\u4e00-\u9fff])', text)) > 0.2 * len(HAN.findall(text)) > 1 else text


def latin(word):
    """Чтение: 大连 → dalian."""
    return ''.join(_table()[1].get(c, '') for c in word)


def pairs(text):
    """Пары соседних иероглифов: слова в китайском не разделены, поэтому ищутся парами. Форма собственности не в счёт."""
    return [m[0][i:i + 2] for m in RUN.finditer(FIRM.sub(' ', text)) for i in range(len(m[0]) - 1)]


def names(text):
    """Названия компаний и их чтение латиницей: так «Dalian» и «Далянь» найдут 大连."""
    out = []
    for m in OWNER.finditer(simple(text)):
        out.append(m[0])
        for run in RUN.findall(FIRM.sub(' ', m[0])):
            out += [latin(run[i:i + n]) for n in (2, 3) for i in range(len(run) - n + 1)]
    return out


def kind(line):
    """Вид документа, если строка похожа на китайский заголовок."""
    line = simple(line).strip()
    if has(line) and len(line) < 90 and not re.search('[。；]|根据|按照|依据', line):
        return next((k for k, r in TITLE if r.search(line)), '')
    return ''


def request(query, today=None):
    """Просьба на китайском: вид документа, время и слова вроде «все» и «последний» заменяются русскими, название компании остаётся."""
    if not has(query):
        return query
    q = simple(query)
    many = bool(re.search('所有|全部|列表|清单|哪些|各个', q))
    q = re.sub('所有|全部|列表|清单|哪些|各个', ' ', q)
    q = YMD.sub(lambda m: f' {int(m[3]):02}.{int(m[2]):02}.{m[1]} ' if m[3] else f' {MONTH[(int(m[2]) - 1) % 12]} {m[1]} ', q)
    number = lambda s: int(s) if s.isdigit() else int(_date(re.match('.*', s)) or 0)
    for rx, new in ((r'((?:20)\d\d)年?第?([一二三四1-4])季度', lambda m: f' за {number(m[2])} квартал {m[1]} '), (r'第?([一二三四1-4])季度', lambda m: f' за {number(m[1])} квартал '), (r'((?:20)\d\d)年?([上下])半年', lambda m: f' за {"12"[m[2] == "下"]} полугодие {m[1]} '),
                    ('上半年', ' за 1 полугодие '), ('下半年', ' за 2 полугодие '), ('上个?季度', ' за прошлый квартал '), ('本季度', ' за этот квартал '), ('上个?月', ' за прошлый месяц '), ('[本这]个?月', ' за этот месяц '), ('去年', ' за прошлый год '), ('今年', ' за этот год '),
                    ('上个?(?:周|星期|礼拜)', ' за прошлую неделю '), ('[本这]个?(?:周|星期|礼拜)', ' за эту неделю '), ('昨[天日]', ' вчера '), ('今[天日]', ' сегодня '), (r'((?:20)\d\d)年度?', r' за \1 год '),
                    (r'(1[0-2]|[1-9]|十[一二]?|[一二三四五六七八九])月份?', lambda m: f' {MONTH[number(m[1]) - 1]} '), ('最新|最近|最后', ' последний ')):
        q = re.sub(rx, new, q)
    for k, v in KINDS:
        q, n = re.subn(rf'(?:{v})', f' {MANY.get(k, k) if many else k} ', q)
        if n:
            break
    q = re.sub(r'(?:^|(?<=\s))[和与跟同]|[和与跟](?=\s|$)|第(?=\d)|(?<=\d)号', ' ', FILL.sub(' ', q))
    return re.sub(r'\s+', ' ', FIRM.sub(' ', q)).strip() + (' все' if many else '')
