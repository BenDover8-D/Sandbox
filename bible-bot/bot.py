"""Бот продаёт доступ к приложению (звёзды Telegram или СБП через lava.top) и сам выдаёт код."""
import asyncio
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Update
from telegram.error import Forbidden, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          PreCheckoutQueryHandler, filters)

import codes
import lava
import tribute

DATA = Path(os.environ.get("DATA_DIR", Path(__file__).parent / "data"))
APP_URL = os.environ.get("APP_URL", "https://bendover8-d.github.io/Sandbox/bible-reels/")
SUPPORT = os.environ.get("SUPPORT", "")
PUBLIC = os.environ.get("PUBLIC_DIR", "")  # папка, которую раздаёт веб-сервер
OWNER = int(os.environ.get("OWNER_ID") or 0)
PLANS = {
    "month": {"name": "Месяц", "days": 30, "stars": int(os.environ.get("STARS_MONTH") or 150),
              "rub": int(os.environ.get("RUB_MONTH") or 199), "offer": os.environ.get("LAVA_OFFER_MONTH", "")},
    "year": {"name": "Год", "days": 365, "stars": int(os.environ.get("STARS_YEAR") or 1000),
             "rub": int(os.environ.get("RUB_YEAR") or 1490), "offer": os.environ.get("LAVA_OFFER_YEAR", "")},
}
LAVA_KEY = os.environ.get("LAVA_API_KEY", "")
TRIBUTE_KEY = os.environ.get("TRIBUTE_API_KEY", "")
TRIBUTE_PORT = int(os.environ.get("TRIBUTE_PORT") or 8081)
TRIBUTE_DONATE = os.environ.get("TRIBUTE_DONATE", "https://t.me/tribute/app?startapp=dY2T")
# Tribute добавляет сбор с покупателя, а в API итога нет. Здесь цена товара и итог для кнопки, округлённый вверх
TRIBUTE_TOTALS = dict(pair.split(":") for pair in (os.environ.get("TRIBUTE_TOTALS") or "150:200,1130:1500").split(","))
SIGNS = {"XTR": "⭐", "RUB": "₽", "USD": "$", "EUR": "€"}
# Цена месяца и года: по ней считаем срок за поддержку
PRICES = {"XTR": (PLANS["month"]["stars"], PLANS["year"]["stars"]), "RUB": (PLANS["month"]["rub"], PLANS["year"]["rub"]),
          "USD": (2.5, 18), "EUR": (2.5, 18)}
GIFTS, GIFT_MAX = (50, 100, 250, 500), 10000
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
HOUR = 3600
log = logging.getLogger("glas")


def gift_days(amount, currency="XTR"):
    """Сколько дней подписки даёт поддержка: по цене месяца, а от суммы за год - по цене года."""
    if currency not in PRICES:
        return 0
    month, year = PRICES[currency]
    return int(amount * PLANS["year"]["days"] // year if amount >= year else amount * PLANS["month"]["days"] // month)


def gift_min():
    """Наименьшее число звёзд, которое открывает доступ хотя бы на день."""
    return -(-PLANS["month"]["stars"] // PLANS["month"]["days"])


def money_text(amount, currency):
    return f"{amount:g} {SIGNS.get(currency, currency)}" if amount % 1 == 0 and amount < 1e6 else f"{amount:.2f} {SIGNS.get(currency, currency)}"


def days_text(n):
    word = "дней" if n % 100 in range(11, 15) else {1: "день", 2: "дня", 3: "дня", 4: "дня"}.get(n % 10, "дней")
    return f"{n} {word}"


def sbp_on(plan):
    return bool(LAVA_KEY and PLANS[plan]["offer"])


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, plan TEXT NOT NULL,
            amount INTEGER NOT NULL, currency TEXT NOT NULL,
            charge TEXT UNIQUE, until INTEGER NOT NULL, created INTEGER NOT NULL, refunded INTEGER NOT NULL DEFAULT 0)""")
        self.db.execute("CREATE TABLE IF NOT EXISTS emails(user_id INTEGER PRIMARY KEY, email TEXT NOT NULL)")
        # status: open - ждём оплату, done - код отправлен, closed - не оплачен
        self.db.execute("""CREATE TABLE IF NOT EXISTS invoices(
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, plan TEXT NOT NULL, price REAL NOT NULL, url TEXT NOT NULL,
            created INTEGER NOT NULL, checked INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open')""")
        # Запросы на возврат: open - ждёт владельца, no - отказано
        self.db.execute("CREATE TABLE IF NOT EXISTS refunds(order_id INTEGER PRIMARY KEY, status TEXT NOT NULL)")
        if "reason" not in [c[1] for c in self.db.execute("PRAGMA table_info(refunds)")]:
            self.db.execute("ALTER TABLE refunds ADD COLUMN reason TEXT NOT NULL DEFAULT ''")
        # Раньше пожертвования лежали отдельно, теперь это обычные заказы с планом gift
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='gifts'").fetchone():
            with self.db:
                self.db.execute("""INSERT OR IGNORE INTO orders(user_id, plan, amount, currency, charge, until, created, refunded)
                    SELECT user_id, 'gift', amount, 'XTR', charge, created, created, refunded FROM gifts""")
        # Кто и когда впервые нажал «Старт», только для /stats. Прежних покупателей добавляем по дате первой покупки.
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS visitors(user_id INTEGER PRIMARY KEY, first INTEGER NOT NULL)")
            self.db.execute("""INSERT OR IGNORE INTO visitors SELECT user_id, MIN(created) FROM orders
                WHERE user_id IS NOT NULL GROUP BY user_id""")

    def visit(self, user_id, now=None):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO visitors VALUES(?,?)", (user_id, int(now or time.time())))

    def add(self, user_id, plan, amount, currency, charge, now=None, days=None):
        """Записывает покупку. Повтор того же платежа вернёт прежний заказ."""
        now = int(now or time.time())
        with self.db:
            old = self.db.execute("SELECT id, until FROM orders WHERE charge=?", (charge,)).fetchone() if charge else None
            if old:
                return old
            # Продление прибавляется к ещё не закончившемуся сроку.
            start = max(now, (self.latest(user_id) or (0, 0))[1]) if user_id else now
            days = PLANS[plan]["days"] if days is None else days
            until = start + days * codes.DAY if days else now  # подарок меньше чем на день срока не даёт
            cur = self.db.execute("INSERT INTO orders(user_id, plan, amount, currency, charge, until, created) VALUES(?,?,?,?,?,?,?)",
                                  (user_id, plan, amount, currency, charge, until, now))
            return cur.lastrowid, until

    def latest(self, user_id):
        return self.db.execute("SELECT id, until FROM orders WHERE user_id=? AND refunded=0 ORDER BY until DESC LIMIT 1",
                               (user_id,)).fetchone()

    def email(self, user_id, new=None):
        if new:
            with self.db:
                self.db.execute("INSERT INTO emails VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET email=excluded.email", (user_id, new))
        row = self.db.execute("SELECT email FROM emails WHERE user_id=?", (user_id,)).fetchone()
        return row and row[0]

    def add_invoice(self, inv, user_id, plan):
        with self.db:
            self.db.execute("INSERT INTO invoices(id, user_id, plan, price, url, created) VALUES(?,?,?,?,?,?)",
                            (inv["id"], user_id, plan, inv["price"], inv["url"], int(time.time())))

    def invoices(self, where, *args):
        cur = self.db.execute(f"SELECT id, user_id, plan, price, url, created FROM invoices WHERE {where}", args)
        return [dict(zip(("id", "user_id", "plan", "price", "url", "created"), row)) for row in cur]

    def mark(self, inv_id, status="open"):
        with self.db:
            self.db.execute("UPDATE invoices SET status=?, checked=? WHERE id=?", (status, int(time.time()), inv_id))


def publish(data):
    """Выкладывает подписанный список отключённых кодов: приложение сверяется с ним при запуске."""
    if not PUBLIC:
        return False
    now = int(time.time())
    ids = [r[0] for r in data["store"].db.execute("SELECT id FROM orders WHERE refunded=1 AND until>? ORDER BY id", (now - codes.DAY,))]
    tmp = Path(PUBLIC) / ".revoked.tmp"
    tmp.write_text(codes.sign_link(data["key"], {"ids": ids, "t": now}, "rev"))
    tmp.chmod(0o644)
    tmp.replace(Path(PUBLIC) / "revoked.txt")
    return True


def cancel_order(data, num):
    """Отключает код. False - список отключённых кодов обновить не удалось."""
    with data["store"].db as db:
        db.execute("UPDATE orders SET refunded=1 WHERE id=?", (num,))
    try:
        return publish(data)
    except OSError:
        log.exception("не удалось обновить список отключённых кодов")
        return False


async def tell(tg, user_id, text, **kw):
    try:
        await tg.send_message(user_id, text, **kw)
        return True
    except TelegramError:
        log.warning("не удалось написать %s", user_id)
        return False


def date(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m.%Y")


def code_message(ctx, order):
    serial, until = order
    code = codes.make(ctx.bot_data["key"], serial, until)
    text = (f"Доступ открыт до <b>{date(until)}</b>. Спасибо, что поддерживаете проект!\n\n"
            f"Ваш код (нажмите, чтобы скопировать):\n<code>{code}</code>\n\n"
            "Если приложение уже на экране телефона: «Моё» → «Что даёт подписка» → вставьте код.\n"
            "Если открываете в браузере, нажмите кнопку ниже.\n\nПотеряли код? Команда /mycode")
    return text, InlineKeyboardMarkup([[InlineKeyboardButton("Открыть с доступом", url=f"{APP_URL}#/code/{code}")]])


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.bot_data["store"].visit(update.effective_user.id)
    for state in ("refund", "help", "answer"):
        ctx.user_data.pop(state, None)
    if ctx.args == ["donate"]:
        return await donate(update, ctx)
    if ctx.args == ["sponsor"]:  # кнопка на странице для спонсора
        ctx.user_data.clear()
        ctx.user_data["help"] = True
        return await update.effective_message.reply_text("Здравствуйте! Напишите следующим сообщением, чем хотите помочь или что хотите узнать. Разработчик ответит в этом чате.")
    shop = await tribute_shop(ctx.bot_data)
    rows = [[InlineKeyboardButton(f"{p['name']}: {p['stars']} ⭐", callback_data=f"buy:{k}")]
            + ([InlineKeyboardButton(f"{p['name']}: {shop_price(shop[k])}", url=shop[k]["url"])] if k in shop else [])
            + ([InlineKeyboardButton(f"{p['name']}: {p['rub']} ₽, СБП", callback_data=f"sbp:{k}")] if sbp_on(k) else [])
            for k, p in PLANS.items()]
    rows.append([InlineKeyboardButton("Поддержать проект", callback_data="gift:menu")])
    rows.append([InlineKeyboardButton("Открыть приложение", url=APP_URL)])
    rows.append([InlineKeyboardButton("Как добавить на рабочий стол", callback_data="install")])
    rows.append([InlineKeyboardButton("Запрос в поддержку", callback_data="help")])
    await update.effective_message.reply_text(
        "Это бот приложения «Глас»: Библия в ленте.\n\nСейчас это пробная версия: она ещё дорабатывается, и голосом автора озвучены не все псалмы.\n\nВся Библия и псалмы бесплатны. Подписка добавляет Книгу Еноха, подборки псалмов, "
        "озвучку псалмов целиком, план по кафизмам и скачивание всей Библии.\n\nОплата разовая, сама не продлевается."
        + ("\n\nОплата деньгами идёт через Tribute, код бот пришлёт сюда сам." if shop else ""),
        reply_markup=InlineKeyboardMarkup(rows))


async def buy(update: Update, ctx):
    q = update.callback_query
    await q.answer()
    plan = q.data.split(":")[1]
    if plan not in PLANS:
        return
    p = PLANS[plan]
    await ctx.bot.send_invoice(q.from_user.id, title=f"Подписка «Глас»: {p['name'].lower()}",
                               description=f"Доступ на {p['days']} дней. Код придёт сразу после оплаты.",
                               payload=plan, currency="XTR", prices=[LabeledPrice(p["name"], p["stars"])], provider_token="")


def shop_price(item):
    """Итог для покупателя. Если для этой цены он неизвестен, честно пишем «от»."""
    total = TRIBUTE_TOTALS.get(f"{item['price']:g}") if item["currency"] == "RUB" else None
    return money_text(float(total), "RUB") if total else "от " + money_text(item["price"], item["currency"])


async def tribute_shop(data):
    """Товары из Tribute. Обновляем не чаще раза в 5 минут, при сбое оставляем прежние."""
    shop = data.setdefault("shop", {"at": 0, "items": {}})
    if TRIBUTE_KEY and time.time() - shop["at"] > 300:
        shop["at"] = time.time()
        try:
            shop["items"] = await tribute.products(TRIBUTE_KEY)
        except Exception as e:
            log.warning("не удалось получить товары Tribute: %s", type(e).__name__)
    return shop["items"]


async def on_tribute(app, name, event_id, p):
    """Уведомление Tribute: покупка, пожертвование или возврат. Повторы безопасны."""
    store = app.bot_data["store"]
    if name == "digital_product_refunded":
        row = store.db.execute("SELECT id, user_id FROM orders WHERE charge=? AND refunded=0", (f"tribute:p{p['purchase_id']}",)).fetchone()
        if row:
            off = cancel_order(app.bot_data, row[0])
            await tell(app.bot, OWNER, f"Возврат в Tribute: покупка №{row[0]}. " + ("Код отключён." if off else "Код отключить не удалось."))
            if row[1]:
                await tell(app.bot, row[1], f"Покупка №{row[0]} отменена, деньги возвращает Tribute. Ваш код деактивирован.")
        return
    if name not in ("new_digital_product", "new_donation", "recurrent_donation"):
        return
    sale = name == "new_digital_product"
    plan = sale and tribute.plan_of(p.get("product_name"))
    if sale and not plan and "глас" not in (p.get("product_name") or "").lower():
        return  # другой товар того же автора
    charge = f"tribute:p{p['purchase_id']}" if sale else f"tribute:e{event_id}"
    if store.db.execute("SELECT 1 FROM orders WHERE charge=?", (charge,)).fetchone():
        return
    user, currency = p.get("telegram_user_id") or None, p["currency"].upper()
    amount = p["amount"] / 100
    days = PLANS[plan]["days"] if plan else gift_days(amount, currency)
    mail = p.get("email")
    if not user and not mail:
        days = 0  # анонимно: код отправить некому
    order = store.add(user, plan or "gift", int(amount) if amount % 1 == 0 else amount, currency, charge, days=days)
    sent, total = False, money_text(amount, currency)
    if user and days:
        text, kb = code_message(app, order)
        sent = await tell(app.bot, user, text, parse_mode="HTML", reply_markup=kb)
    elif user:
        sent = await tell(app.bot, user, f"Спасибо! Вы поддержали «Глас» на {total}.")
    note = f"Tribute, {'покупка' if sale else 'поддержка'} №{order[0]}: {total}, {days_text(days)}."
    if user and not sent:
        note += " Бот не смог написать этому человеку: пусть откроет бота, нажмёт «Старт» и наберёт /mycode."
    if not user:
        note += (f" Оплачено по почте {mail}. Отправь туда код:\n{codes.make(app.bot_data['key'], *order)}" if days
                 else " Код не отправлен: " + ("валюту или сумму не удалось перевести в дни." if mail else "перевод анонимный."))
    await tell(app.bot, OWNER, "Уведомление владельцу\n" + note)


async def donate(update: Update, ctx):
    """/donate - добровольная поддержка, сумма любая."""
    stars = [InlineKeyboardButton(f"{n} ⭐ · {days_text(gift_days(n))}", callback_data=f"gift:{n}") for n in GIFTS]
    rows = [stars[:2], stars[2:], [InlineKeyboardButton("Своя сумма в звёздах", callback_data="gift:own")]]
    card = ""
    if TRIBUTE_KEY and TRIBUTE_DONATE:
        rows.append([InlineKeyboardButton("Деньгами через Tribute", url=TRIBUTE_DONATE)])
        card = ("\n\n<b>Рублями:</b>\n"
                f"• {PRICES['RUB'][0]} ₽ – {days_text(PLANS['month']['days'])}\n"
                f"• {PRICES['RUB'][1]} ₽ – {days_text(PLANS['year']['days'])}\n\n"
                "Платите рублями? Не включайте «анонимно», иначе бот не узнает, кому отправить код.")
    await update.effective_message.reply_html(
        "Спасибо, что хотите помочь «Гласу»!\n\n"
        "Все деньги идут на разработку приложения.\n\n"
        f"<b>От {gift_min()} ⭐ открывается доступ к полной версии приложения.</b>\n\n"
        "Чем больше сумма, тем дольше он действует.\n\n"
        "<b>Звёздами:</b>\n"
        f"• {gift_min()} ⭐ – {days_text(gift_days(gift_min()))}\n"
        f"• {PLANS['month']['stars']} ⭐ – {days_text(PLANS['month']['days'])}\n"
        f"• {PLANS['year']['stars']} ⭐ – {days_text(PLANS['year']['days'])}" + card,
        reply_markup=InlineKeyboardMarkup(rows))


async def send_gift_invoice(ctx, user_id, amount):
    await ctx.bot.send_invoice(user_id, title="Поддержать «Глас»",
                               description=(f"Помощь на разработку. Откроется полная версия приложения на {days_text(gift_days(amount))}, код придёт сразу." if gift_days(amount)
                                            else f"Помощь на разработку. Полная версия открывается от {gift_min()} ⭐, за эту сумму код не придёт."),
                               payload="gift", currency="XTR", prices=[LabeledPrice("Поддержка", amount)], provider_token="")


async def gift(update: Update, ctx):
    q = update.callback_query
    await q.answer()
    what = q.data.split(":")[1]
    if what == "menu":
        return await donate(update, ctx)
    if what == "own":
        ctx.user_data.clear()
        ctx.user_data["gift"] = True
        return await ctx.bot.send_message(q.from_user.id, f"Напишите число звёзд, от 1 до {GIFT_MAX}. От {gift_min()} ⭐ открывается доступ к полной версии приложения.")
    if what.isdigit() and int(what) in GIFTS:
        await send_gift_invoice(ctx, q.from_user.id, int(what))


async def sbp(update: Update, ctx):
    """Нажали «СБП»: нужна почта (её требует lava.top для чека и доступа), потом ссылка."""
    q = update.callback_query
    await q.answer()
    plan = q.data.split(":")[1]
    if plan not in PLANS or not sbp_on(plan):
        return
    email = ctx.bot_data["store"].email(q.from_user.id)
    if email:
        return await send_link(ctx, q.from_user.id, plan, email)
    ctx.user_data.clear()
    ctx.user_data["plan"] = plan
    await ctx.bot.send_message(q.from_user.id, "Напишите вашу почту: платёжный сервис lava.top пришлёт на неё подтверждение оплаты.")


async def ask_owner(update, ctx, text=""):
    """Запрос в поддержку уходит владельцу. Скриншот или файл пересылаем следом за карточкой."""
    user, msg = update.effective_user, update.message
    text = text or (msg.caption or "").strip() or "Без текста, файл ниже."
    ok = await tell(ctx.bot, OWNER, f"Запрос в поддержку\nОт: {user.full_name} (ID {user.id})\n\n{text[:3500]}",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Ответить", callback_data=f"answer:{user.id}")]]))
    if ok and not msg.text:
        ok = await copy_to(ctx.bot, OWNER, msg)
    if not ok:
        ctx.user_data["help"] = True
        return await msg.reply_text("Не получилось отправить. Попробуйте ещё раз через минуту.")
    await msg.reply_text("Запрос отправлен. Ответ придёт в этот чат.")


async def send_answer(update, ctx, user_id, text=""):
    """Ответ владельца покупателю."""
    msg = update.message
    text = text or (msg.caption or "").strip() or "Смотрите файл ниже."
    ok = await tell(ctx.bot, user_id, f"Ответ поддержки:\n\n{text}",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Написать ещё", callback_data="help")]]))
    if ok and not msg.text:
        ok = await copy_to(ctx.bot, user_id, msg)
    await msg.reply_text("Ответ отправлен." if ok else "Не отправлено: человек мог заблокировать бота.")


async def copy_to(tg, chat, msg):
    try:
        await tg.copy_message(chat, msg.chat_id, msg.message_id, caption="")
        return True
    except TelegramError:
        log.warning("не удалось переслать файл")
        return False


async def got_file(update: Update, ctx):
    """Скриншот или файл: нужен только в переписке с поддержкой."""
    data, album = ctx.user_data, update.message.media_group_id
    if album and data.get("album", (None,))[0] == album:  # остальные снимки того же альбома
        return await copy_to(ctx.bot, data["album"][1], update.message)
    if data.pop("help", False):
        data["album"] = (album, OWNER)
        return await ask_owner(update, ctx)
    if data.get("answer"):
        data["album"] = (album, data["answer"])
        return await send_answer(update, ctx, data.pop("answer"))
    await update.message.reply_text("Чтобы отправить файл в поддержку, сначала нажмите /paysupport")


async def answer_press(update: Update, ctx):
    q = update.callback_query
    if q.from_user.id != OWNER:
        return await q.answer("Эта кнопка не для вас")
    await q.answer()
    ctx.user_data.clear()
    ctx.user_data["answer"] = int(q.data.split(":")[1])
    await ctx.bot.send_message(OWNER, f"Напишите ответ следующим сообщением, его получит пользователь с ID {ctx.user_data['answer']}.\n\nПередумали: /start")


async def got_text(update: Update, ctx):
    plan, text = ctx.user_data.get("plan"), update.message.text.strip()
    if ctx.user_data.get("refund"):
        return await refund_reason(update, ctx, ctx.user_data["refund"], text)
    if ctx.user_data.pop("help", False):
        return await ask_owner(update, ctx, text)
    if ctx.user_data.get("answer"):
        return await send_answer(update, ctx, ctx.user_data.pop("answer"), text)
    if ctx.user_data.get("gift"):
        number = re.sub(r"[\s⭐️]", "", text)
        if not re.fullmatch(r"[0-9]{1,5}", number) or not 1 <= int(number) <= GIFT_MAX:
            return await update.message.reply_text(f"Нужно число от 1 до {GIFT_MAX}, например 70. Передумали: /start")
        del ctx.user_data["gift"]
        return await send_gift_invoice(ctx, update.effective_user.id, int(number))
    if not plan:
        return await update.message.reply_text("Оформить подписку: /start\nПоддержать проект: /donate\nПовторить код: /mycode\nЗапрос в поддержку: /paysupport")
    if len(text) > 200 or not EMAIL.fullmatch(text):
        return await update.message.reply_text("Не похоже на почту. Пример: ivan@mail.ru")
    del ctx.user_data["plan"]
    ctx.bot_data["store"].email(update.effective_user.id, text)
    await send_link(ctx, update.effective_user.id, plan, text)


async def email_cmd(update: Update, ctx):
    """/email ivan@mail.ru - сменить почту."""
    text = ctx.args[0] if ctx.args else ""
    if not EMAIL.fullmatch(text):
        return await update.message.reply_text("Напишите новую почту после команды, например: /email ivan@mail.ru")
    ctx.bot_data["store"].email(update.effective_user.id, text)
    await update.message.reply_text("Почта сохранена.")


async def send_link(ctx, user_id, plan, email):
    store, now = ctx.bot_data["store"], int(time.time())
    recent = store.invoices("user_id=? AND created>? ORDER BY created DESC", user_id, now - HOUR)
    # Свежую неоплаченную ссылку отдаём повторно, чтобы не плодить заказы.
    inv = next(iter(store.invoices("user_id=? AND plan=? AND status='open' AND created>? ORDER BY created DESC", user_id, plan, now - HOUR)), None)
    if not inv:
        if len(recent) >= 5:
            return await ctx.bot.send_message(user_id, "Слишком много попыток. Попробуйте через час или оплатите звёздами: /start")
        back = f"{APP_URL}pay.html?b={ctx.bot.username}&s="
        try:
            inv = await ctx.bot_data["lava"].create(PLANS[plan]["offer"], email, back)
        except lava.LavaError as e:
            log.error("lava.top не создала платёж: %s", e)
            return await ctx.bot.send_message(user_id, "Оплата по СБП сейчас недоступна. Попробуйте позже или оплатите звёздами: /start")
        store.add_invoice(inv, user_id, plan)
    token = codes.sign_link(ctx.bot_data["key"], {"u": inv["url"], "p": inv["price"], "n": PLANS[plan]["name"], "b": ctx.bot.username})
    await ctx.bot.send_message(user_id, f"Подписка «Глас», {PLANS[plan]['name'].lower()}: {inv['price']:g} ₽.\nКод придёт сюда сам, обычно в течение минуты после оплаты.",
                               reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Перейти к оплате по СБП", url=f"{APP_URL}pay.html#{token}")],
                                                                  [InlineKeyboardButton("Я оплатил, проверить", callback_data=f"chk:{inv['id']}")]]))


async def settle(app, inv):
    """Спрашивает у lava.top статус и при оплате отправляет код. Повторный вызов безопасен."""
    store = app.bot_data["store"]
    info = await app.bot_data["lava"].status(inv["id"])
    status = info["status"]
    if status == "COMPLETED":
        if info["currency"] != "RUB" or info["total"] + 0.01 < inv["price"]:
            store.mark(inv["id"], "closed")
            log.error("счёт %s оплачен на другую сумму: %s %s", inv["id"], info["total"], info["currency"])
            await app.bot.send_message(OWNER, f"Счёт {inv['id']} оплачен на другую сумму: {info['total']} {info['currency']}. Код не выдан, проверь вручную.")
            return "WRONG_AMOUNT"
        order = store.add(inv["user_id"], inv["plan"], round(info["total"]), "RUB", f"lava:{inv['id']}")
        text, kb = code_message(app, order)
        try:
            await app.bot.send_message(inv["user_id"], text, parse_mode="HTML", reply_markup=kb)
        except Forbidden:
            log.warning("покупатель заблокировал бота, заказ %s ждёт его в /mycode", order[0])
        store.mark(inv["id"], "done")
        try:
            await app.bot.send_message(OWNER, f"Покупка №{order[0]}: {inv['plan']}, {info['total']:g} ₽ по СБП")
        except TelegramError:
            log.warning("не удалось сообщить владельцу о покупке %s", order[0])
    else:
        store.mark(inv["id"], "closed" if status in ("FAILED", "CANCELLED") else "open")
    return status


async def check(update: Update, ctx):
    q = update.callback_query
    store = ctx.bot_data["store"]
    inv = next(iter(store.invoices("id=? AND user_id=?", q.data.split(":")[1], q.from_user.id)), None)
    if not inv:
        return await q.answer("Заказ не найден. Отправьте /start")
    async with ctx.bot_data["lock"]:
        if store.invoices("id=? AND status='done'", inv["id"]):
            return await q.answer("Оплата получена, код уже отправлен. Повторить: /mycode", show_alert=True)
        try:
            status = await settle(ctx.application, inv)
        except lava.LavaError:
            status = ""
    await q.answer({"COMPLETED": "Оплата получена!", "FAILED": "Платёж не прошёл. Отправьте /start и попробуйте снова.",
                    "CANCELLED": "Платёж отменён. Отправьте /start и попробуйте снова.",
                    "WRONG_AMOUNT": "Сумма не совпала. Напишите в /paysupport"}.get(status, "Оплата пока не поступила. Проверим ещё раз сами."), show_alert=True)


async def poll_once(app, now=None):
    now = int(now or time.time())
    # Первые полчаса проверяем часто, потом раз в 10 минут, через 3 дня перестаём.
    due = app.bot_data["store"].invoices("status='open' AND created>? AND (created>? OR checked<?) ORDER BY created DESC LIMIT 50",
                                         now - 72 * HOUR, now - HOUR // 2, now - 600)
    for inv in due:
        async with app.bot_data["lock"]:
            if not app.bot_data["store"].invoices("id=? AND status='open'", inv["id"]):
                continue
            try:
                await settle(app, inv)
            except (lava.LavaError, TelegramError) as e:
                log.warning("счёт %s проверим позже: %s", inv["id"], e)


async def poll(app):
    while True:
        try:
            await poll_once(app)
        except Exception:
            log.exception("сбой проверки оплат")
        await asyncio.sleep(10)


async def precheckout(update: Update, ctx):
    q = update.pre_checkout_query
    p = PLANS.get(q.invoice_payload)
    right = 1 <= q.total_amount <= GIFT_MAX if q.invoice_payload == "gift" else bool(p) and q.total_amount == p["stars"]
    ok = q.currency == "XTR" and right
    await q.answer(ok=ok, error_message=None if ok else "Цена изменилась. Отправьте /start и попробуйте снова.")


async def paid(update: Update, ctx):
    pay, user = update.message.successful_payment, update.effective_user
    is_gift = pay.invoice_payload == "gift"
    days = gift_days(pay.total_amount) if is_gift else None
    order = ctx.bot_data["store"].add(user.id, pay.invoice_payload, pay.total_amount, "XTR", pay.telegram_payment_charge_id, days=days)
    if days == 0:
        await update.message.reply_text(f"Спасибо! Вы поддержали «Глас» на {pay.total_amount} ⭐.")
    else:
        text, kb = code_message(ctx, order)
        await update.message.reply_html(text, reply_markup=kb)
    if OWNER:
        try:
            await ctx.bot.send_message(OWNER, f"Уведомление владельцу\n{'Поддержка' if is_gift else 'Покупка'} №{order[0]}: {pay.total_amount} ⭐, "
                                              + (PLAN_NAMES[pay.invoice_payload] if not is_gift else days_text(days) if days else "без кода"))
        except TelegramError:
            log.warning("не удалось сообщить владельцу о покупке %s", order[0])


async def mycode(update: Update, ctx):
    order = ctx.bot_data["store"].latest(update.effective_user.id)
    if not order or order[1] < time.time():
        return await update.message.reply_text("Действующей подписки нет. Оформить: /start")
    text, kb = code_message(ctx, order)
    await update.message.reply_html(text, reply_markup=kb)


async def install(update: Update, ctx):
    """Кнопка в /start и команда /install."""
    if update.callback_query:
        await update.callback_query.answer()
    await update.effective_message.reply_html(
        "<b>Как добавить «Глас» на рабочий стол</b>\n"
        "Иконка откроет приложение сразу на весь экран, и читать можно без интернета.\n\n"
        f"Ссылка на приложение (нажмите, чтобы скопировать):\n<code>{APP_URL}</code>\n\n"
        "<b>iPhone</b>\n"
        "1. Откройте ссылку в Safari. Если она открылась внутри Telegram, скопируйте её и вставьте в Safari.\n"
        "2. Нажмите «Поделиться», это квадрат со стрелкой вверх. Если его не видно, нажмите «•••».\n"
        "3. Прокрутите список и выберите «На экран „Домой“».\n"
        "4. Нажмите «Добавить».\n\n"
        "<b>Android</b>\n"
        "1. Откройте ссылку в Chrome.\n"
        "2. Нажмите ⋮ справа вверху.\n"
        "3. Выберите «Добавить на главный экран» или «Установить приложение».\n"
        "4. Подтвердите.\n\n"
        "<b>Есть код подписки?</b> Сначала добавьте иконку, откройте приложение с неё и вставьте код там: «Моё» → «Что даёт подписка». "
        "На iPhone подписка и закладки из Safari на иконку не переносятся.",
        disable_web_page_preview=True, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть приложение", url=APP_URL)]]))


async def support(update: Update, ctx):
    """Кнопка «Запрос в поддержку» и /paysupport: следующее сообщение уйдёт владельцу."""
    if update.callback_query:
        await update.callback_query.answer()
    ctx.user_data.clear()
    ctx.user_data["help"] = True
    await update.effective_message.reply_text(
        "Напишите ваш запрос одним сообщением. Можно приложить скриншот.\n\n"
        "Если вопрос об оплате, укажите дату и сумму.\n\n"
        "Ответ придёт в этот чат. Вернуть деньги: /refund. Передумали: /start"
        + (f"\n\nЕщё можно написать {SUPPORT}" if SUPPORT else ""))


async def terms(update: Update, ctx):
    await update.message.reply_text("Вы покупаете цифровой доступ к дополнительным функциям приложения «Глас» на выбранный срок. "
                                    "Оплата разовая, автопродления нет. Код предназначен для одного человека. Вопросы: /paysupport, возврат: /refund")


def owner_only(fn):
    async def wrap(update: Update, ctx):
        if OWNER and update.effective_user.id == OWNER:
            await fn(update, ctx)
    return wrap


PLAN_NAMES = {"month": "месяц", "year": "год", "gift": "поддержка"}


def order_row(store, num):
    """Действующий заказ. None - такого нет или он уже возвращён."""
    row = store.db.execute("SELECT id, user_id, plan, amount, currency, charge, until, created FROM orders WHERE id=? AND refunded=0", (num,)).fetchone()
    return row and dict(zip(("id", "user_id", "plan", "amount", "currency", "charge", "until", "created"), row))


async def refund_card(ctx, o, asked, name="", reason=""):
    """Карточка для владельца: решение о возврате принимает только он."""
    who = f"{name} (ID {o['user_id']})".strip() if o["user_id"] else "без аккаунта"
    lines = [f"{'Запрос на возврат' if asked else 'Возврат'}: покупка №{o['id']}", f"Кто: {who}"]
    if o["charge"]:
        lines.append(f"Оплачено: {money_text(o['amount'], o['currency'])}, {PLAN_NAMES.get(o['plan'], o['plan'])}, {date(o['created'])}")
    lines.append(f"Код действует до {date(o['until'])}" if o["until"] > o["created"] else "Код не выдавался")
    if reason:
        lines.append(f"\nПричина:\n{reason}")
    yes = "Отключить код"
    if o["charge"] and o["currency"] == "XTR":
        yes = f"Вернуть {o['amount']} ⭐"
    elif o["charge"]:
        yes = "Деньги вернул, отключить код"
        lines.append("\nРубли бот вернуть не может. Сначала верни их в Tribute, потом нажми кнопку.")
    kb = [[InlineKeyboardButton(yes, callback_data=f"refund:yes:{o['id']}")],
          [InlineKeyboardButton("Отказать" if asked else "Не возвращать", callback_data=f"refund:no:{o['id']}")]]
    return await tell(ctx.bot, OWNER, "\n".join(lines), reply_markup=InlineKeyboardMarkup(kb))


async def refund(update: Update, ctx):
    """/refund - покупатель просит возврат. Владелец видит открытые запросы, а /refund 12 открывает любую покупку."""
    store, user, now = ctx.bot_data["store"], update.effective_user.id, int(time.time())
    if user == OWNER:
        if ctx.args:
            o = order_row(store, ctx.args[0])
            return await refund_card(ctx, o, False) if o else await update.message.reply_text("Такой покупки нет или она уже возвращена.")
        for num, why in store.db.execute("SELECT order_id, reason FROM refunds JOIN orders ON id=order_id WHERE status='open' AND refunded=0").fetchall():
            await refund_card(ctx, order_row(store, num), True, reason=why)
    rows = store.db.execute("""SELECT id, plan, amount, currency, created FROM orders WHERE user_id=? AND refunded=0 AND charge IS NOT NULL
        AND (until>? OR created>?) ORDER BY id DESC LIMIT 8""", (user, now, now - 30 * codes.DAY)).fetchall()
    if not rows:
        return await update.message.reply_text("Покупок для возврата не нашли. Если вы платили с другого аккаунта или по почте, напишите нам: /paysupport")
    await update.message.reply_text(
        "За какую покупку вернуть оплату? Дальше попросим описать причину, и разработчик примет решение. После возврата код этой покупки перестанет работать.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(f"№{n}: {PLAN_NAMES.get(plan, plan)}, {money_text(amount, cur)}, {date(at)}", callback_data=f"refund:ask:{n}")]
                                           for n, plan, amount, cur, at in rows]))


async def refund_reason(update: Update, ctx, num, reason):
    """Покупатель описал причину: сохраняем запрос и передаём владельцу."""
    store, user = ctx.bot_data["store"], update.effective_user
    if len(reason) < 10:
        return await update.message.reply_text("Напишите чуть подробнее, хотя бы одно предложение. Передумали: /start")
    del ctx.user_data["refund"]
    o = order_row(store, num)
    if not o or o["user_id"] != user.id or store.db.execute("SELECT 1 FROM refunds WHERE order_id=?", (num,)).fetchone():
        return await update.message.reply_text("По этой покупке запрос уже есть или она возвращена. Вопросы: /paysupport")
    reason = reason[:2000]
    if not await refund_card(ctx, o, True, user.full_name, reason):
        return await update.message.reply_text("Не получилось отправить запрос. Попробуйте ещё раз: /refund")
    with store.db as db:
        db.execute("INSERT OR IGNORE INTO refunds(order_id, status, reason) VALUES(?, 'open', ?)", (num, reason))
    await update.message.reply_text(f"Запрос на возврат покупки №{num} отправлен разработчику. Ответ придёт в этот чат.")


async def refund_press(update: Update, ctx):
    q, store = update.callback_query, ctx.bot_data["store"]
    _, act, num = q.data.split(":")
    o = order_row(store, num)
    mine = bool(o and o["user_id"] == q.from_user.id and o["charge"])
    if q.from_user.id != OWNER and (act != "ask" or o and not mine):
        return await q.answer("Эта кнопка не для вас")
    if not o:
        await q.answer("Эта покупка уже возвращена", show_alert=True)
        return await q.edit_message_reply_markup(None)
    status, why = store.db.execute("SELECT status, reason FROM refunds WHERE order_id=?", (num,)).fetchone() or (None, "")
    if act == "show":
        await q.answer()
        return await refund_card(ctx, o, status == "open", reason=why)
    if act == "ask":
        if not mine or status:
            return await q.answer("Запрос уже отправлен, ждите ответа в этом чате." if status == "open" else
                                  "По этой покупке уже ответили. Если не согласны, напишите: /paysupport", show_alert=True)
        await q.answer()
        ctx.user_data.clear()
        ctx.user_data["refund"] = num
        return await q.edit_message_text(f"Возврат покупки №{num}.\n\nОпишите причину одним сообщением: что случилось или что не подошло. "
                                         "Мы прочитаем и ответим в этом чате.\n\nПередумали: /start")
    if act == "no":
        await q.answer()
        if status == "open":
            with store.db as db:
                db.execute("UPDATE refunds SET status='no' WHERE order_id=?", (num,))
            await tell(ctx.bot, o["user_id"], f"По покупке №{num} в возврате отказано. Код продолжает работать. Если не согласны, напишите нам: /paysupport")
        return await q.edit_message_text(f"Покупка №{num}: " + ("в возврате отказано, покупателю сообщили." if status == "open" else "оставили как есть."))
    stars = o["charge"] and o["currency"] == "XTR"
    if stars:
        try:
            await ctx.bot.refund_star_payment(o["user_id"], o["charge"])
        except TelegramError as e:
            if "ALREADY_REFUNDED" not in str(e).upper():
                log.warning("возврат %s не прошёл: %s", num, e)
                return await q.answer(f"Звёзды не вернулись: {e}"[:190], show_alert=True)
    await q.answer()
    off, coded = cancel_order(ctx.bot_data, num), o["until"] > o["created"]
    await q.edit_message_text(f"Покупка №{num}. " + ("Звёзды возвращены. " if stars else "") +
                              ("" if not coded else f"Код №{num} деактивирован." if off else
                               f"Но код №{num} отключить не удалось: он доработает до конца срока."))
    if o["user_id"] and o["user_id"] != OWNER:
        await tell(ctx.bot, o["user_id"], f"Покупка №{num} отменена" + (", оплата возвращена" if o["charge"] else "") + "." + (" Ваш код деактивирован." if coded else ""))


@owner_only
async def stats(update: Update, ctx):
    """Сводка без владельца: его пробные покупки исказили бы цифры."""
    db, now = ctx.bot_data["store"].db, int(time.time())
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]
    paid_by = "FROM orders WHERE charge IS NOT NULL AND refunded=0 AND user_id IS NOT ?"
    bought = paid_by + " AND plan<>'gift'"
    people, buyers = one("SELECT COUNT(*) FROM visitors WHERE user_id<>?", OWNER), one(f"SELECT COUNT(DISTINCT user_id) {bought}", OWNER)

    def money(since, which=bought):
        rows = db.execute(f"SELECT currency, COUNT(*), SUM(amount) {which} AND created>? GROUP BY currency ORDER BY currency DESC", (OWNER, since))
        return ", ".join(f"{n} шт. на {money_text(total, cur)}" for cur, n, total in rows) or "нет"

    await update.message.reply_text("\n".join([
        f"Статистика на {date(now)}", "",
        f"Нажали «Старт»: {people}",
        f"  из них за 7 дней: {one('SELECT COUNT(*) FROM visitors WHERE user_id<>? AND first>?', OWNER, now - 7 * codes.DAY)}",
        f"Купили: {buyers} чел." + (f" ({buyers / people:.0%})" if people else ""),
        f"Подписка действует: {one(f'SELECT COUNT(DISTINCT user_id) {paid_by} AND until>?', OWNER, now)} чел.", "",
        f"Покупки за всё время: {money(0)}",
        f"Покупки за 30 дней: {money(now - 30 * codes.DAY)}",
        "Поддержка проекта: " + money(0, paid_by + " AND plan='gift'"),
        f"Возвраты: {one('SELECT COUNT(*) FROM orders WHERE charge IS NOT NULL AND refunded=1 AND user_id<>?', OWNER)}",
        f"Кодов выдано вручную: {one('SELECT COUNT(*) FROM orders WHERE charge IS NULL')}", "",
        "Твои действия не считаются. Сколько людей открывают само приложение, бот не видит."]))


@owner_only
async def reply(update: Update, ctx):
    """/reply 12345 текст - ответить покупателю от имени бота."""
    parts = update.message.text.split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        return await update.message.reply_text("Напишите так: /reply ID текст ответа")
    try:
        await ctx.bot.send_message(int(parts[1]), f"Ответ поддержки:\n\n{parts[2]}")
    except TelegramError as e:
        return await update.message.reply_text(f"Не отправлено: {e}")
    await update.message.reply_text("Отправлено.")


@owner_only
async def pubkey(update: Update, ctx):
    await update.message.reply_html(f"Открытый ключ для приложения:\n<code>{codes.public(ctx.bot_data['key'])}</code>")


async def on_error(update, ctx):
    log.error("ошибка при обработке сообщения", exc_info=ctx.error)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # иначе токен попадёт в журнал
    if not os.environ.get("BOT_TOKEN") or not OWNER:
        raise SystemExit("Заполни BOT_TOKEN и OWNER_ID в .env")
    DATA.mkdir(parents=True, exist_ok=True)
    async def started(app):
        menu = [("start", "Оформить подписку"), ("mycode", "Повторить мой код"), ("install", "Добавить на рабочий стол"), ("donate", "Поддержать проект"),
                ("refund", "Запросить возврат"), ("paysupport", "Запрос в поддержку"), ("terms", "Условия")]
        try:
            await app.bot.set_my_commands(menu + [("email", "Сменить почту для оплаты")] if LAVA_KEY else menu)
        except TelegramError:
            log.warning("не удалось обновить меню команд")
        if LAVA_KEY:
            app.bot_data["poll"] = asyncio.create_task(poll(app))
        if TRIBUTE_KEY:
            app.bot_data["hook"] = tribute.serve(TRIBUTE_KEY, lambda *event: on_tribute(app, *event), TRIBUTE_PORT)

    async def stopping(app):
        if LAVA_KEY:
            app.bot_data["poll"].cancel()
            await app.bot_data["lava"].close()
        if TRIBUTE_KEY:
            app.bot_data["hook"].stop()

    app = Application.builder().token(os.environ["BOT_TOKEN"]).post_init(started).post_stop(stopping).build()
    app.bot_data.update(key=codes.load_key(DATA / "key.pem"), store=Store(DATA / "orders.db"), lava=lava.Lava(LAVA_KEY), lock=asyncio.Lock())
    try:
        publish(app.bot_data)
    except OSError:
        log.exception("не удалось выложить список отключённых кодов")
    private = filters.ChatType.PRIVATE
    for name, fn in dict(start=start, donate=donate, mycode=mycode, install=install, paysupport=support, terms=terms, email=email_cmd, refund=refund, stats=stats, reply=reply, pubkey=pubkey).items():
        app.add_handler(CommandHandler(name, fn, private))
    app.add_handler(CallbackQueryHandler(buy, r"^buy:"))
    app.add_handler(CallbackQueryHandler(install, r"^install$"))
    app.add_handler(CallbackQueryHandler(gift, r"^gift:"))
    app.add_handler(CallbackQueryHandler(support, r"^help$"))
    app.add_handler(CallbackQueryHandler(answer_press, r"^answer:[0-9]+$"))
    app.add_handler(CallbackQueryHandler(refund_press, r"^refund:(ask|show|yes|no):[0-9]+$"))
    app.add_handler(CallbackQueryHandler(sbp, r"^sbp:"))
    app.add_handler(CallbackQueryHandler(check, r"^chk:"))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, paid))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, got_text))
    app.add_handler(MessageHandler(private & (filters.PHOTO | filters.VIDEO | filters.VOICE | filters.Document.ALL), got_file))
    app.add_error_handler(on_error)
    app.run_polling(allowed_updates=["message", "callback_query", "pre_checkout_query"])


if __name__ == "__main__":
    main()
