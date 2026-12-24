"""Делает пустой шаблон из рабочей таблицы поручений: python make_template.py таблица.xlsx shablon.xlsx

Все данные компании удаляются, остаются формулы и проверки.
"""
import sys
import openpyxl

src, dst = sys.argv[1:3]
wb = openpyxl.load_workbook(src)
del wb['Начало']


def clear(sheet, cols, rows):
    for r in rows:
        for c in cols:
            wb[sheet][f'{c}{r}'].value = None


clear('Экспедиторы', 'ABCDEG', range(5, 55))
clear('Контрагенты', 'ABCDEF', range(5, 55))
clear('Грузы', 'ABCDEF', range(5, 55))
clear('Услуги', 'AB', range(5, 55))
clear('Перевозки', 'CDEFGHIJKLMNOPQRSTUV', range(5, 35))
clear('Контейнеры', 'ABC', range(5, 1005))
wb['Постоянные']['B5'].value = None
wb['Постоянные']['A2'].value = 'Подставляются в каждое поручение.'
wb['Поручение']['B2'].value = None

NF = '"НЕ НАЙДЕНО"'
po = wb['Поручение']
cell = lambda c: f'INDEX(Перевозки!${c}$5:${c}$34,$I$2)'
# Пустая ячейка не должна превращаться в «00.01.1900» или в ноль.
need = {'Готовность груза к отгрузке': 'HI', 'Доставка груза': 'JK', 'Маршрут следования груза': 'L',
        'Грузовых мест': 'N', 'Вес партии': 'OP', 'Количество': 'R', 'Стоимость всего, руб. (справочно)': 'RU'}
done = set()
for r in range(3, 60):
    label = po[f'A{r}'].value
    if label in need:
        f = po[f'B{r}'].value
        blank = ','.join(f'{cell(c)}=""' for c in need[label])
        po[f'B{r}'].value = f'=IF(OR({blank}),{NF},{f[1:]})'
        done.add(label)
    elif label == 'Регистрационный номер':
        pass
assert done == set(need), set(need) - done
for r in range(3, 160):
    f = po[f'D{r}'].value
    if isinstance(f, str) and f.startswith('=IF(AND(') and cell('S') in f:
        po[f'D{r}'].value = f.replace(f',{cell("S")},', f',IF({cell("S")}="","",{cell("S")}),')

for r in range(5, 35):
    c = wb['Проверка'][f'G{r}']
    c.value = f'=IF(OR(Перевозки!O{r}="",Перевозки!P{r}=""),"",{c.value[1:]})'
for r in range(5, 55):
    c = wb['Грузы'][f'G{r}']
    c.value = f'=IF(D{r}={NF},"",{c.value[1:]})'
wb.active = wb.sheetnames.index('Поручение')
wb.save(dst)
