"""Бот продаёт доступ к приложению (звёзды Telegram или СБП через lava.top) и сам выдаёт код."""
import asyncio
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Update
from telegram.error import Forbidden, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          PreCheckoutQueryHandler, filters)

import codes
import lava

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
CRYPTO_URL = os.environ.get("CRYPTO_URL", "https://nowpayments.io/donation/BenDover_kys")  # пусто - без кнопки
GIFTS, GIFT_MAX = (50, 100, 250, 500), 10000
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
HOUR = 3600
log = logging.getLogger("glas")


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
        # Добровольная поддержка: кодов не даёт, поэтому отдельно от заказов
        self.db.execute("""CREATE TABLE IF NOT EXISTS gifts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, amount INTEGER NOT NULL,
            charge TEXT UNIQUE NOT NULL, created INTEGER NOT NULL, refunded INTEGER NOT NULL DEFAULT 0)""")
        # Кто и когда впервые нажал «Старт», только для /stats. Прежних покупателей добавляем по дате первой покупки.
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS visitors(user_id INTEGER PRIMARY KEY, first INTEGER NOT NULL)")
            self.db.execute("""INSERT OR IGNORE INTO visitors SELECT user_id, MIN(created) FROM orders
                WHERE user_id IS NOT NULL GROUP BY user_id""")

    def visit(self, user_id, now=None):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO visitors VALUES(?,?)", (user_id, int(now or time.time())))

    def add(self, user_id, plan, amount, currency, charge, now=None):
        """Записывает покупку. Повтор того же платежа вернёт прежний заказ."""
        now = int(now or time.time())
        with self.db:
            old = self.db.execute("SELECT id, until FROM orders WHERE charge=?", (charge,)).fetchone() if charge else None
            if old:
                return old
            # Продление прибавляется к ещё не закончившемуся сроку.
            start = max(now, (self.latest(user_id) or (0, 0))[1]) if user_id else now
            until = start + PLANS[plan]["days"] * codes.DAY
            cur = self.db.execute("INSERT INTO orders(user_id, plan, amount, currency, charge, until, created) VALUES(?,?,?,?,?,?,?)",
                                  (user_id, plan, amount, currency, charge, until, now))
            return cur.lastrowid, until

    def add_gift(self, user_id, amount, charge, now=None):
        """Номер подарка и True, если он новый."""
        with self.db:
            new = self.db.execute("INSERT OR IGNORE INTO gifts(user_id, amount, charge, created) VALUES(?,?,?,?)",
                                  (user_id, amount, charge, int(now or time.time()))).rowcount == 1
        return self.db.execute("SELECT id FROM gifts WHERE charge=?", (charge,)).fetchone()[0], new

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
    if ctx.args == ["donate"]:
        return await donate(update, ctx)
    if ctx.args == ["sponsor"]:  # кнопка на странице для спонсора
        ctx.user_data.clear()
        ctx.user_data["help"] = True
        return await update.effective_message.reply_text("Здравствуйте! Напишите следующим сообщением, чем хотите помочь или что хотите узнать. Разработчик ответит в этом чате.")
    rows = [[InlineKeyboardButton(f"{p['name']}: {p['stars']} ⭐", callback_data=f"buy:{k}")]
            + ([InlineKeyboardButton(f"{p['name']}: {p['rub']} ₽, СБП", callback_data=f"sbp:{k}")] if sbp_on(k) else [])
            for k, p in PLANS.items()]
    rows.append([InlineKeyboardButton("Поддержать проект", callback_data="gift:menu")])
    rows.append([InlineKeyboardButton("Открыть приложение", url=APP_URL)])
    await update.effective_message.reply_text(
        "Это бот приложения «Глас»: Библия в ленте.\n\nВся Библия и псалмы бесплатны. Подписка добавляет подборки псалмов, "
        "озвучку псалмов целиком, план по кафизмам и скачивание всей Библии.\n\nОплата разовая, сама не продлевается.",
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


async def donate(update: Update, ctx):
    """/donate - добровольная поддержка, сумма любая."""
    stars = [InlineKeyboardButton(f"{n} ⭐", callback_data=f"gift:{n}") for n in GIFTS]
    rows = [stars[:2], stars[2:], [InlineKeyboardButton("Своя сумма в звёздах", callback_data="gift:own")]]
    crypto = ""
    if CRYPTO_URL:
        rows.append([InlineKeyboardButton("Криптовалютой", url=CRYPTO_URL)])
        crypto = "\n\n<b>Криптовалютой.</b> Перевод приходит почти сразу, обычно после подтверждения сети, и сразу идёт на разработку."
    await update.effective_message.reply_html(
        "Спасибо, что хотите помочь «Гласу»! Все деньги идут на разработку приложения.\n\n"
        "<b>Звёздами.</b> Сумма любая. Честно: вывести звёзды мы сможем примерно через 3 недели, таковы правила Telegram." + crypto +
        "\n\nЭто добровольная помощь, код подписки за неё не приходит. Подписка оформляется отдельно: /start",
        reply_markup=InlineKeyboardMarkup(rows))


async def send_gift_invoice(ctx, user_id, amount):
    await ctx.bot.send_invoice(user_id, title="Поддержать «Глас»",
                               description="Добровольная помощь на разработку. Вывести звёзды мы сможем примерно через 3 недели.",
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
        return await ctx.bot.send_message(q.from_user.id, f"Напишите число звёзд, от 1 до {GIFT_MAX}.")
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


async def got_text(update: Update, ctx):
    plan, text = ctx.user_data.get("plan"), update.message.text.strip()
    if ctx.user_data.pop("help", False):
        user = update.effective_user
        await ctx.bot.send_message(OWNER, f"Вопрос от {user.full_name} (ID {user.id}):\n\n{text[:3000]}\n\nОтветить: /reply {user.id} текст")
        return await update.message.reply_text("Передали. Ответ придёт в этот чат.")
    if ctx.user_data.get("gift"):
        number = re.sub(r"[\s⭐️]", "", text)
        if not re.fullmatch(r"[0-9]{1,5}", number) or not 1 <= int(number) <= GIFT_MAX:
            return await update.message.reply_text(f"Нужно число от 1 до {GIFT_MAX}, например 70. Передумали: /start")
        del ctx.user_data["gift"]
        return await send_gift_invoice(ctx, update.effective_user.id, int(number))
    if not plan:
        return await update.message.reply_text("Оформить подписку: /start\nПоддержать проект: /donate\nПовторить код: /mycode\nПомощь с оплатой: /paysupport")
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
    if pay.invoice_payload == "gift":
        num, new = ctx.bot_data["store"].add_gift(user.id, pay.total_amount, pay.telegram_payment_charge_id)
        if new:
            await update.message.reply_text(f"Спасибо! Вы поддержали «Глас» на {pay.total_amount} ⭐. Они пойдут на разработку, когда Telegram разрешит вывод, примерно через 3 недели.")
            try:
                await ctx.bot.send_message(OWNER, f"Поддержка №{num}: {pay.total_amount} ⭐\nВернуть: /refundgift {num}")
            except TelegramError:
                log.warning("не удалось сообщить владельцу о поддержке %s", num)
        return
    order = ctx.bot_data["store"].add(user.id, pay.invoice_payload, pay.total_amount, "XTR", pay.telegram_payment_charge_id)
    text, kb = code_message(ctx, order)
    await update.message.reply_html(text, reply_markup=kb)
    if OWNER:
        try:
            await ctx.bot.send_message(OWNER, f"Покупка №{order[0]}: {pay.invoice_payload}, {pay.total_amount} ⭐")
        except TelegramError:
            log.warning("не удалось сообщить владельцу о покупке %s", order[0])


async def mycode(update: Update, ctx):
    order = ctx.bot_data["store"].latest(update.effective_user.id)
    if not order or order[1] < time.time():
        return await update.message.reply_text("Действующей подписки нет. Оформить: /start")
    text, kb = code_message(ctx, order)
    await update.message.reply_html(text, reply_markup=kb)


async def support(update: Update, ctx):
    who = f"Напишите {escape(SUPPORT)}" if SUPPORT else "Опишите проблему следующим сообщением"
    if not SUPPORT:
        ctx.user_data.clear()
        ctx.user_data["help"] = True
    await update.message.reply_html(f"{who} и укажите дату оплаты. Если доступ не заработал, вернём деньги.\n"
                                    f"Ваш ID: <code>{update.effective_user.id}</code>")


async def terms(update: Update, ctx):
    await update.message.reply_text("Вы покупаете цифровой доступ к дополнительным функциям приложения «Глас» на выбранный срок. "
                                    "Оплата разовая, автопродления нет. Код предназначен для одного человека. Вопросы и возвраты: /paysupport")


def owner_only(fn):
    async def wrap(update: Update, ctx):
        if OWNER and update.effective_user.id == OWNER:
            await fn(update, ctx)
    return wrap


@owner_only
async def give(update: Update, ctx):
    """/code month - код для того, кто оплатил рублями вне бота."""
    plan = ctx.args[0] if ctx.args else ""
    if plan not in PLANS:
        return await update.message.reply_text("Напишите /code month или /code year")
    order = ctx.bot_data["store"].add(None, plan, 0, "", None)
    text, kb = code_message(ctx, order)
    await update.message.reply_html(text, reply_markup=kb)
    await update.message.reply_text(f"Это код №{order[0]}. Отключить его: /refund {order[0]}")


@owner_only
async def refund(update: Update, ctx):
    """/refund 12 - вернуть звёзды за покупку №12 и отключить код. Код, выданный вручную, просто отключается."""
    db = ctx.bot_data["store"].db
    num = ctx.args[0] if ctx.args else ""
    row = db.execute("SELECT user_id, charge, currency FROM orders WHERE id=? AND refunded=0", (num,)).fetchone()
    if not row:
        return await update.message.reply_text("Такой покупки нет или она уже возвращена. Нужен номер, например: /refund 12")
    if row[2] == "XTR":
        await ctx.bot.refund_star_payment(*row[:2])
    with db:
        db.execute("UPDATE orders SET refunded=1 WHERE id=?", (num,))
    done = {"XTR": "Звёзды возвращены.", "RUB": "Заказ отменён в боте. Рубли верни в платёжном кабинете."}.get(row[2], "")
    try:
        off = publish(ctx.bot_data)
    except OSError:
        log.exception("не удалось обновить список отключённых кодов")
        off = False
    await update.message.reply_text(f"{done} " + (f"Код №{num} отключён: приложение закроет доступ, когда его откроют с интернетом." if off else
                                                  f"Но код №{num} отключить не удалось: он доработает до конца срока."))
    if row[0] and row[0] != OWNER:
        try:
            await ctx.bot.send_message(row[0], f"Покупка №{num} отменена, оплата возвращается. Код этой покупки больше не действует.")
        except TelegramError:
            log.warning("не удалось сообщить покупателю о возврате %s", num)


@owner_only
async def refund_gift(update: Update, ctx):
    """/refundgift 3 - вернуть звёзды, подаренные на разработку."""
    db = ctx.bot_data["store"].db
    num = ctx.args[0] if ctx.args else ""
    row = db.execute("SELECT user_id, charge FROM gifts WHERE id=? AND refunded=0", (num,)).fetchone()
    if not row:
        return await update.message.reply_text("Нет такой поддержки или она уже возвращена. Пример: /refundgift 3")
    await ctx.bot.refund_star_payment(*row)
    with db:
        db.execute("UPDATE gifts SET refunded=1 WHERE id=?", (num,))
    await update.message.reply_text("Звёзды возвращены.")


@owner_only
async def stats(update: Update, ctx):
    """Сводка без владельца: его пробные покупки исказили бы цифры."""
    db, now = ctx.bot_data["store"].db, int(time.time())
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]
    paid_by = "FROM orders WHERE charge IS NOT NULL AND refunded=0 AND user_id<>?"
    people, buyers = one("SELECT COUNT(*) FROM visitors WHERE user_id<>?", OWNER), one(f"SELECT COUNT(DISTINCT user_id) {paid_by}", OWNER)

    def money(since):
        rows = db.execute(f"SELECT currency, COUNT(*), SUM(amount) {paid_by} AND created>? GROUP BY currency ORDER BY currency DESC", (OWNER, since))
        return ", ".join(f"{n} шт. на {total} {'⭐' if cur == 'XTR' else '₽'}" for cur, n, total in rows) or "нет"

    await update.message.reply_text("\n".join([
        f"Статистика на {date(now)}", "",
        f"Нажали «Старт»: {people}",
        f"  из них за 7 дней: {one('SELECT COUNT(*) FROM visitors WHERE user_id<>? AND first>?', OWNER, now - 7 * codes.DAY)}",
        f"Купили: {buyers} чел." + (f" ({buyers / people:.0%})" if people else ""),
        f"Подписка действует: {one(f'SELECT COUNT(DISTINCT user_id) {paid_by} AND until>?', OWNER, now)} чел.", "",
        f"Покупки за всё время: {money(0)}",
        f"Покупки за 30 дней: {money(now - 30 * codes.DAY)}",
        "Поддержка проекта: {} шт. на {} ⭐".format(*db.execute(
            "SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM gifts WHERE refunded=0 AND user_id<>?", (OWNER,)).fetchone()),
        f"Возвраты: {one('SELECT COUNT(*) FROM orders WHERE charge IS NOT NULL AND refunded=1 AND user_id<>?', OWNER)}",
        f"Кодов выдано вручную: {one('SELECT COUNT(*) FROM orders WHERE charge IS NULL')}", "",
        "Твои действия не считаются, криптовалюта тоже: смотри её в NOWPayments. Сколько людей открывают само приложение, бот не видит."]))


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
        if LAVA_KEY:
            app.bot_data["poll"] = asyncio.create_task(poll(app))

    async def stopping(app):
        if LAVA_KEY:
            app.bot_data["poll"].cancel()
            await app.bot_data["lava"].close()

    app = Application.builder().token(os.environ["BOT_TOKEN"]).post_init(started).post_stop(stopping).build()
    app.bot_data.update(key=codes.load_key(DATA / "key.pem"), store=Store(DATA / "orders.db"), lava=lava.Lava(LAVA_KEY), lock=asyncio.Lock())
    try:
        publish(app.bot_data)
    except OSError:
        log.exception("не удалось выложить список отключённых кодов")
    private = filters.ChatType.PRIVATE
    for name, fn in dict(start=start, donate=donate, refundgift=refund_gift, mycode=mycode, paysupport=support, terms=terms, email=email_cmd, code=give, refund=refund, stats=stats, reply=reply, pubkey=pubkey).items():
        app.add_handler(CommandHandler(name, fn, private))
    app.add_handler(CallbackQueryHandler(buy, r"^buy:"))
    app.add_handler(CallbackQueryHandler(gift, r"^gift:"))
    app.add_handler(CallbackQueryHandler(sbp, r"^sbp:"))
    app.add_handler(CallbackQueryHandler(check, r"^chk:"))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, paid))
    app.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, got_text))
    app.add_error_handler(on_error)
    app.run_polling(allowed_updates=["message", "callback_query", "pre_checkout_query"])


if __name__ == "__main__":
    main()
