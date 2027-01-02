"""Бот продаёт доступ к приложению за звёзды Telegram и сразу выдаёт код."""
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Update
from telegram.error import TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler,
                          PreCheckoutQueryHandler, filters)

import codes

DATA = Path(os.environ.get("DATA_DIR", Path(__file__).parent / "data"))
APP_URL = os.environ.get("APP_URL", "https://bendover8-d.github.io/Sandbox/bible-reels/")
SUPPORT = os.environ.get("SUPPORT", "")
OWNER = int(os.environ.get("OWNER_ID") or 0)
PLANS = {
    "month": {"name": "Месяц", "days": 30, "stars": int(os.environ.get("STARS_MONTH") or 150)},
    "year": {"name": "Год", "days": 365, "stars": int(os.environ.get("STARS_YEAR") or 1000)},
}
log = logging.getLogger("glas")


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, plan TEXT NOT NULL, stars INTEGER NOT NULL,
            charge TEXT UNIQUE, until INTEGER NOT NULL, created INTEGER NOT NULL, refunded INTEGER NOT NULL DEFAULT 0)""")

    def add(self, user_id, plan, stars, charge, now=None):
        """Записывает покупку. Повтор того же платежа вернёт прежний заказ."""
        now = int(now or time.time())
        with self.db:
            old = self.db.execute("SELECT id, until FROM orders WHERE charge=?", (charge,)).fetchone() if charge else None
            if old:
                return old
            # Продление прибавляется к ещё не закончившемуся сроку.
            start = max(now, (self.latest(user_id) or (0, 0))[1]) if user_id else now
            until = start + PLANS[plan]["days"] * codes.DAY
            cur = self.db.execute("INSERT INTO orders(user_id, plan, stars, charge, until, created) VALUES(?,?,?,?,?,?)",
                                  (user_id, plan, stars, charge, until, now))
            return cur.lastrowid, until

    def latest(self, user_id):
        return self.db.execute("SELECT id, until FROM orders WHERE user_id=? AND refunded=0 ORDER BY until DESC LIMIT 1",
                               (user_id,)).fetchone()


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
    rows = [[InlineKeyboardButton(f"{p['name']}: {p['stars']} ⭐", callback_data=f"buy:{k}")] for k, p in PLANS.items()]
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


async def precheckout(update: Update, ctx):
    q = update.pre_checkout_query
    p = PLANS.get(q.invoice_payload)
    ok = bool(p) and q.currency == "XTR" and q.total_amount == p["stars"]
    await q.answer(ok=ok, error_message=None if ok else "Цена изменилась. Отправьте /start и попробуйте снова.")


async def paid(update: Update, ctx):
    pay, user = update.message.successful_payment, update.effective_user
    order = ctx.bot_data["store"].add(user.id, pay.invoice_payload, pay.total_amount, pay.telegram_payment_charge_id)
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
    who = f"Напишите {escape(SUPPORT)}" if SUPPORT else "Ответьте на это сообщение описанием проблемы"
    await update.message.reply_html(f"{who} и укажите дату оплаты. Если доступ не заработал, вернём звёзды.\n"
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
    text, kb = code_message(ctx, ctx.bot_data["store"].add(None, plan, 0, None))
    await update.message.reply_html(text, reply_markup=kb)


@owner_only
async def refund(update: Update, ctx):
    """/refund 12 - вернуть звёзды за покупку №12."""
    db = ctx.bot_data["store"].db
    num = ctx.args[0] if ctx.args else ""
    row = db.execute("SELECT user_id, charge FROM orders WHERE id=? AND refunded=0 AND charge IS NOT NULL", (num,)).fetchone()
    if not row:
        return await update.message.reply_text("Такой оплаченной покупки нет. Пример: /refund 12")
    await ctx.bot.refund_star_payment(*row)
    with db:
        db.execute("UPDATE orders SET refunded=1 WHERE id=?", (num,))
    await update.message.reply_text("Звёзды возвращены. Уже выданный код доработает до конца своего срока.")


@owner_only
async def stats(update: Update, ctx):
    n, stars = ctx.bot_data["store"].db.execute("SELECT COUNT(*), COALESCE(SUM(stars),0) FROM orders WHERE refunded=0 AND charge IS NOT NULL").fetchone()
    gifts = ctx.bot_data["store"].db.execute("SELECT COUNT(*) FROM orders WHERE charge IS NULL").fetchone()[0]
    await update.message.reply_text(f"Покупок за звёзды: {n}, всего {stars} ⭐\nКодов выдано вручную: {gifts}")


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
    app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
    app.bot_data.update(key=codes.load_key(DATA / "key.pem"), store=Store(DATA / "orders.db"))
    private = filters.ChatType.PRIVATE
    for name, fn in dict(start=start, mycode=mycode, paysupport=support, terms=terms, code=give, refund=refund, stats=stats, pubkey=pubkey).items():
        app.add_handler(CommandHandler(name, fn, private))
    app.add_handler(CallbackQueryHandler(buy, r"^buy:"))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, paid))
    app.add_error_handler(on_error)
    app.run_polling(allowed_updates=["message", "callback_query", "pre_checkout_query"])


if __name__ == "__main__":
    main()
