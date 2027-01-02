import asyncio
import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

os.environ.update(OWNER_ID="1", STARS_MONTH="150", STARS_YEAR="1000", LAVA_API_KEY="k", LAVA_OFFER_MONTH="off-m", LAVA_OFFER_YEAR="", TRIBUTE_API_KEY="tk")
import httpx

import bot
import codes
import lava
import tribute


class BotTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = Path(self.dir.name)
        self.store = bot.Store(d / "o.db")
        self.addCleanup(self.store.db.close)
        self.key = codes.load_key(d / "key.pem")
        self.ctx = NS(bot_data={"store": self.store, "key": self.key, "shop": {"at": time.time() + 999, "items": {}}}, bot=AsyncMock(), args=[], user_data={})

    def msg(self, uid=5, **kw):
        return NS(effective_user=NS(id=uid), message=NS(reply_html=AsyncMock(), reply_text=AsyncMock(), **kw))

    def decide(self, act, num, uid=1):
        q = NS(data=f"refund:{act}:{num}", from_user=NS(id=uid, full_name="Иван"), answer=AsyncMock(), edit_message_text=AsyncMock(), edit_message_reply_markup=AsyncMock())
        asyncio.run(bot.refund_press(NS(callback_query=q), self.ctx))
        return q

    def ask(self, num, uid=5, reason="Не открывается на моём телефоне"):
        self.ctx.user_data = {}
        self.decide("ask", num, uid=uid)
        u = NS(effective_user=NS(id=uid, full_name="Иван"), message=NS(text=reason, reply_text=AsyncMock()))
        asyncio.run(bot.got_text(u, self.ctx))
        return u.message.reply_text.call_args.args[0]

    def told(self, user):
        return [c.args[1] for c in self.ctx.bot.send_message.call_args_list if c.args[0] == user]

    def test_refund_request_flow(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.store.add(6, "month", 150, "XTR", "c2")
        u = self.msg()
        asyncio.run(bot.refund(u, self.ctx))
        kb = u.message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual([r[0].callback_data for r in kb], [f"refund:ask:{n}"])
        for act in ("yes", "no", "show"):  # покупатель не может одобрить сам себе
            self.decide(act, n, uid=5)
        self.ask(n, uid=6)  # чужая покупка
        self.ctx.bot.refund_star_payment.assert_not_called()
        self.assertEqual(self.told(1), [])
        self.decide("ask", n, uid=5)
        self.assertEqual(self.told(1), [])  # без причины запрос не уходит
        self.assertIn("подробнее", self.ask(n, reason="плохо"))
        self.assertEqual(self.told(1), [])
        self.assertIn("отправлен", self.ask(n))
        self.ask(n)
        self.assertEqual(len(self.told(1)), 1)
        self.assertIn("Запрос на возврат", self.told(1)[0])
        self.assertIn("Не открывается на моём", self.told(1)[0])
        asyncio.run(bot.refund(self.msg(uid=1), self.ctx))  # владелец видит открытые запросы
        self.assertEqual(len(self.told(1)), 2)
        self.assertIn("Не открывается на моём", self.told(1)[1])
        self.decide("yes", n)
        self.decide("yes", n)
        self.ctx.bot.refund_star_payment.assert_awaited_once_with(5, "c1")
        self.assertIsNone(self.store.latest(5))
        self.assertIn("оплата возвращена. Ваш код деактивирован", self.told(5)[-1])

    def test_owner_notice_has_no_refund_button(self):
        u = NS(effective_user=NS(id=1), message=NS(reply_text=AsyncMock(), reply_html=AsyncMock(),
               successful_payment=NS(invoice_payload="gift", total_amount=1, telegram_payment_charge_id="g")))
        asyncio.run(bot.paid(u, self.ctx))
        call = self.ctx.bot.send_message.call_args
        self.assertNotIn("reply_markup", call.kwargs)
        self.assertIn("без кода", call.args[1])
        self.assertEqual(len(self.told(1)), 1)
        self.assertIn("отправлен", self.ask(1, uid=1))  # владелец просит возврат так же, с причиной
        self.assertIn("Причина", self.told(1)[-1])
        self.ctx.bot.refund_star_payment.assert_not_called()
        self.assertNotIn("деактивирован", self.decide("yes", 1).edit_message_text.call_args.args[0])

    def talk(self, uid, text=None, **kw):
        m = NS(text=text, caption=None, chat_id=uid, message_id=77, media_group_id=None, reply_text=AsyncMock())
        m.__dict__.update(kw)
        asyncio.run((bot.got_text if text else bot.got_file)(NS(effective_user=NS(id=uid, full_name="Иван"), message=m), self.ctx))
        return m.reply_text.call_args and m.reply_text.call_args.args[0]

    def test_support_button_and_answer(self):
        menu = NS(effective_user=NS(id=5), effective_message=NS(reply_text=AsyncMock()))
        asyncio.run(bot.start(menu, self.ctx))
        self.assertIn("help", [b.callback_data for r in menu.effective_message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard for b in r])
        press = NS(callback_query=NS(answer=AsyncMock()), effective_message=NS(reply_text=AsyncMock()))
        asyncio.run(bot.support(press, self.ctx))
        self.ctx.bot.send_message.side_effect = bot.TelegramError("x")
        self.assertIn("Не получилось", self.talk(5, "Не слышно псалом"))
        self.ctx.bot.send_message.side_effect = None
        self.assertIn("отправлен", self.talk(5, "Не слышно псалом"))
        call = self.ctx.bot.send_message.call_args
        self.assertEqual(call.args[0], 1)
        self.assertIn("Не слышно псалом", call.args[1])
        self.assertEqual(call.kwargs["reply_markup"].inline_keyboard[0][0].callback_data, "answer:5")
        before = len(self.told(1))
        self.talk(5, "просто текст")
        self.assertEqual(len(self.told(1)), before)  # только одно сообщение после кнопки
        for uid in (5, 1):
            self.ctx.user_data = {}
            q = NS(data="answer:5", from_user=NS(id=uid), answer=AsyncMock())
            asyncio.run(bot.answer_press(NS(callback_query=q), self.ctx))
            self.assertEqual(self.ctx.user_data, {"answer": 5} if uid == 1 else {})
        self.assertIn("отправлен", self.talk(1, "Обновите приложение"))
        self.assertIn("Обновите приложение", self.told(5)[-1])

    def test_support_screenshots(self):
        self.assertIn("/paysupport", self.talk(5))
        self.ctx.bot.copy_message.assert_not_called()
        self.ctx.user_data = {"help": True}
        self.talk(5, caption="Вот ошибка", media_group_id="a")
        self.assertIsNone(self.talk(5, media_group_id="a", message_id=78))
        self.assertEqual(len(self.told(1)), 1)
        self.assertIn("Вот ошибка", self.told(1)[0])
        self.assertEqual([c.args for c in self.ctx.bot.copy_message.call_args_list], [(1, 5, 77), (1, 5, 78)])

    def test_refund_declined(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.ask(n)
        self.decide("no", n)
        self.assertIn("отказано", self.told(5)[-1])
        self.assertIsNotNone(self.store.latest(5))
        self.ask(n)
        self.assertEqual(len(self.told(1)), 1)
        self.ctx.bot.refund_star_payment.assert_not_called()

    def test_failed_star_refund_keeps_code(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.ctx.bot.refund_star_payment.side_effect = bot.TelegramError("timeout")
        self.decide("yes", n)
        self.assertIsNotNone(self.store.latest(5))
        self.ctx.bot.refund_star_payment.side_effect = bot.TelegramError("Charge_already_refunded")
        self.decide("yes", n)
        self.assertIsNone(self.store.latest(5))

    def test_request_not_lost_if_owner_unreachable(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.ctx.bot.send_message.side_effect = bot.TelegramError("x")
        self.assertIn("Не получилось", self.ask(n))
        self.ctx.bot.send_message.side_effect = None
        self.assertIn("отправлен", self.ask(n))

    def test_start_cancels_refund_and_old_table_gets_reason(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.decide("ask", n, uid=5)
        u = NS(effective_user=NS(id=5), effective_message=NS(reply_text=AsyncMock()))
        asyncio.run(bot.start(u, self.ctx))
        self.assertNotIn("refund", self.ctx.user_data)
        self.store.db.executescript("DROP TABLE refunds; CREATE TABLE refunds(order_id INTEGER PRIMARY KEY, status TEXT NOT NULL); INSERT INTO refunds VALUES(1,'open')")
        again = bot.Store(Path(self.dir.name) / "o.db")
        self.addCleanup(again.db.close)
        self.assertEqual(again.db.execute("SELECT * FROM refunds").fetchall(), [(1, "open", "")])

    def test_key_is_kept_and_private(self):
        p = Path(self.dir.name) / "key.pem"
        self.assertEqual(codes.public(codes.load_key(p)), codes.public(self.key))
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_same_payment_twice_gives_one_order(self):
        self.assertEqual(self.store.add(5, "month", 150, "XTR", "c1"), self.store.add(5, "month", 150, "XTR", "c1"))

    def test_renewal_extends(self):
        now = int(time.time())
        _, a = self.store.add(5, "month", 150, "XTR", "c1", now)
        _, b = self.store.add(5, "year", 1000, "XTR", "c2", now)
        self.assertEqual((a - now, b - a), (30 * 86400, 365 * 86400))

    def test_precheckout_rejects_wrong_price(self):
        for amount, payload, want in [(150, "month", True), (1, "month", False), (150, "x", False)]:
            q = NS(invoice_payload=payload, currency="XTR", total_amount=amount, answer=AsyncMock())
            asyncio.run(bot.precheckout(NS(pre_checkout_query=q), self.ctx))
            self.assertIs(q.answer.call_args.kwargs["ok"], want)

    def test_paid_sends_code_then_mycode_repeats(self):
        u = self.msg(successful_payment=NS(invoice_payload="month", total_amount=150, telegram_payment_charge_id="c9"))
        asyncio.run(bot.paid(u, self.ctx))
        self.assertIn("<code>", u.message.reply_html.call_args.args[0])
        u = self.msg()
        asyncio.run(bot.mycode(u, self.ctx))
        u.message.reply_html.assert_awaited()

    def test_owner_commands_closed_for_others(self):
        for uid in (5, 1):
            u = self.msg(uid=uid)
            asyncio.run(bot.pubkey(u, self.ctx))
            self.assertEqual(u.message.reply_html.await_count, int(uid == 1))

    def test_stats_counts_people_without_owner(self):
        old = int(time.time()) - 40 * 86400
        for uid, when in [(1, None), (5, None), (5, None), (6, old), (7, old), (8, None)]:
            self.store.visit(uid, when)
        self.store.add(1, "month", 150, "XTR", "own")
        self.store.add(5, "month", 150, "XTR", "a")
        self.store.add(6, "year", 1000, "XTR", "b", old)
        n, _ = self.store.add(7, "month", 150, "XTR", "c")
        self.store.db.execute("UPDATE orders SET refunded=1 WHERE id=?", (n,))
        self.store.add(None, "month", 0, "", None)
        u = self.msg(uid=1)
        asyncio.run(bot.stats(u, self.ctx))
        t = u.message.reply_text.call_args.args[0]
        for want in ["«Старт»: 4", "за 7 дней: 2", "Купили: 2 чел. (50%)", "действует: 2", "всё время: 2 шт. на 1150 ⭐",
                     "30 дней: 1 шт. на 150 ⭐", "Возвраты: 1", "вручную: 1"]:
            self.assertIn(want, t)

    def test_gift_any_amount(self):
        say = lambda text: NS(effective_user=NS(id=5), message=NS(text=text, reply_text=AsyncMock()))
        self.ctx.user_data = {"plan": "month"}
        q = NS(data="gift:own", from_user=NS(id=5), answer=AsyncMock())
        asyncio.run(bot.gift(NS(callback_query=q), self.ctx))
        for bad in ["0", "abc", "10001", "-5", "1.5"]:
            asyncio.run(bot.got_text(say(bad), self.ctx))
        self.ctx.bot.send_invoice.assert_not_called()
        asyncio.run(bot.got_text(say("70 ⭐"), self.ctx))
        self.assertEqual(self.ctx.bot.send_invoice.call_args.kwargs["prices"][0].amount, 70)
        self.assertEqual(self.ctx.user_data, {})

    def pay_gift(self, amount, charge):
        u = self.msg(successful_payment=NS(invoice_payload="gift", total_amount=amount, telegram_payment_charge_id=charge))
        asyncio.run(bot.paid(u, self.ctx))
        return u.message

    def test_gift_days(self):
        self.assertEqual([bot.gift_days(n) for n in (1, 4, 5, 70, 150, 300, 1000, 2000)], [0, 0, 1, 14, 30, 60, 365, 730])
        self.assertEqual([bot.days_text(n) for n in (1, 2, 11, 21, 30)], ["1 день", "2 дня", "11 дней", "21 день", "30 дней"])

    def test_gift_precheckout(self):
        for amount, want in [(70, True), (0, False), (10001, False)]:
            q = NS(invoice_payload="gift", currency="XTR", total_amount=amount, answer=AsyncMock())
            asyncio.run(bot.precheckout(NS(pre_checkout_query=q), self.ctx))
            self.assertIs(q.answer.call_args.kwargs["ok"], want)

    def test_gift_opens_proportional_access(self):
        now = int(time.time())
        for _ in range(2):  # Telegram может прислать оплату повторно
            self.assertIn("<code>", self.pay_gift(70, "g1").reply_html.call_args.args[0])
        n, until = self.store.latest(5)
        self.assertAlmostEqual(until - now, 14 * 86400, delta=5)
        self.pay_gift(3, "g2").reply_html.assert_not_called()
        self.assertEqual(self.store.latest(5), (n, until))  # мелкий подарок срок не меняет
        self.pay_gift(150, "g3")
        self.assertEqual(self.store.latest(5)[1] - until, 30 * 86400)
        u = self.msg(uid=1)
        asyncio.run(bot.stats(u, self.ctx))
        t = u.message.reply_text.call_args.args[0]
        for want in ["Поддержка проекта: 3 шт. на 223 ⭐", "Купили: 0", "действует: 1"]:
            self.assertIn(want, t)
        self.ctx.args = [str(n)]
        self.decide("yes", self.ctx.args[0])
        self.ctx.bot.refund_star_payment.assert_awaited_once_with(5, "g1")

    def test_old_gifts_move_to_orders(self):
        self.store.db.execute("CREATE TABLE gifts(id INTEGER PRIMARY KEY, user_id, amount, charge, created, refunded)")
        self.store.db.execute("INSERT INTO gifts VALUES(1, 5, 1, 'old', 100, 0)")
        self.store.db.commit()
        for _ in range(2):
            again = bot.Store(Path(self.dir.name) / "o.db")
            self.addCleanup(again.db.close)
        self.assertEqual(again.db.execute("SELECT plan, amount, charge FROM orders").fetchall(), [("gift", 1, "old")])

    def test_donate_menu(self):
        u = NS(effective_user=NS(id=5), effective_message=NS(reply_html=AsyncMock()))
        self.ctx.args = ["donate"]
        asyncio.run(bot.start(u, self.ctx))
        self.assertNotIn("недел", u.effective_message.reply_html.call_args.args[0])
        self.assertIn("От 5 ⭐ открывается доступ к полной версии", u.effective_message.reply_html.call_args.args[0])

    def test_old_buyers_become_visitors(self):
        self.store.add(9, "month", 150, "XTR", "z")
        again = bot.Store(Path(self.dir.name) / "o.db")
        self.addCleanup(again.db.close)
        self.assertEqual(again.db.execute("SELECT user_id FROM visitors").fetchall(), [(9,)])

    def test_empty_stats_and_sponsor(self):
        u = self.msg(uid=1)
        asyncio.run(bot.stats(u, self.ctx))
        self.assertIn("«Старт»: 0", u.message.reply_text.call_args.args[0])
        self.ctx.args, self.ctx.user_data = ["sponsor"], {}
        u = NS(effective_user=NS(id=5), effective_message=NS(reply_text=AsyncMock()))
        asyncio.run(bot.start(u, self.ctx))
        self.assertTrue(self.ctx.user_data["help"])

    def test_refund_cancels_order(self):
        n, _ = self.store.add(5, "month", 150, "XTR", "c1")
        self.ctx.args = [str(n)]
        self.decide("yes", self.ctx.args[0])
        self.ctx.bot.refund_star_payment.assert_awaited_with(5, "c1")
        self.assertIsNone(self.store.latest(5))

    def test_refund_disables_code(self):
        bot.PUBLIC = self.dir.name
        self.addCleanup(setattr, bot, "PUBLIC", "")
        gift = self.store.add(None, "month", 0, "", None)
        paid = self.store.add(5, "month", 150, "XTR", "c9")
        keep = self.store.add(6, "month", 150, "XTR", "c10")
        self.ctx.bot.refund_star_payment = AsyncMock()
        for n in (gift[0], paid[0]):
            self.ctx.args = [str(n)]
            self.assertIn("деактивирован", self.decide("yes", n).edit_message_text.call_args.args[0])
        self.ctx.bot.refund_star_payment.assert_awaited_once_with(5, "c9")
        raw = base64.urlsafe_b64decode((t := (Path(self.dir.name) / "revoked.txt").read_text()) + "=" * (-len(t) % 4))
        self.assertEqual(raw[64:68], b"rev:")
        self.assertEqual(json.loads(raw[68:])["ids"], [gift[0], paid[0]])
        self.assertIsNone(self.store.latest(5))
        self.assertEqual(self.store.latest(6)[0], keep[0])


class TributeTest(BotTest):
    def event(self, name, event_id=1, **p):
        asyncio.run(bot.on_tribute(self.ctx, name, event_id, p))

    def sent(self, user):
        return [c.args[1] for c in self.ctx.bot.send_message.call_args_list if c.args[0] == user]

    def buy(self, **kw):
        self.event("new_digital_product", **{**dict(purchase_id=7, product_name="Глас: месяц", amount=19900, currency="rub", telegram_user_id=5), **kw})

    def test_purchase_once_then_refund(self):
        for _ in range(3):
            self.buy()
        self.assertEqual(len(self.sent(5)), 1)
        self.assertIn("<code>", self.sent(5)[0])
        self.assertAlmostEqual(self.store.latest(5)[1] - time.time(), 30 * 86400, delta=5)
        for _ in range(2):
            self.event("digital_product_refunded", purchase_id=7)
        self.assertIsNone(self.store.latest(5))
        self.assertEqual(len(self.sent(5)), 2)
        self.buy()  # запоздавший повтор не оживляет код
        self.assertIsNone(self.store.latest(5))

    def test_other_products_and_events_ignored(self):
        self.buy(product_name="Курс")
        self.event("new_digital_product_email", purchase_id=8, product_name="Глас: год", amount=1, currency="rub", email="a@b.cc")
        self.event("cancelled_donation", amount=100, currency="rub")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 0)

    def test_donations(self):
        days = lambda: self.store.db.execute("SELECT (until-created)/86400 FROM orders ORDER BY id DESC").fetchone()[0]
        self.event("new_donation", 1, amount=10000, currency="rub", telegram_user_id=5)
        self.assertEqual(days(), 15)
        self.event("new_donation", 2, amount=1800, currency="usd", telegram_user_id=6)
        self.assertEqual(days(), 365)
        self.event("new_donation", 3, amount=50000, currency="rub", anonymously=True)
        self.assertEqual(days(), 0)
        self.assertIn("анонимный", self.sent(1)[-1])
        self.event("new_donation", 4, amount=19900, currency="rub", email="a@b.cc")
        self.assertIn("a@b.cc", self.sent(1)[-1])
        self.event("new_donation", 5, amount=999999, currency="ton", telegram_user_id=7)
        self.assertEqual(days(), 0)
        u = self.msg(uid=1)
        asyncio.run(bot.stats(u, self.ctx))
        self.assertIn("3 шт. на 799 ₽", u.message.reply_text.call_args.args[0])
        self.assertIn("1 шт. на 18 $", u.message.reply_text.call_args.args[0])

    def test_blocked_user_keeps_code(self):
        self.ctx.bot.send_message = AsyncMock(side_effect=lambda uid, *a, **k: (_ for _ in ()).throw(bot.Forbidden("x")) if uid == 5 else None)
        self.buy()
        self.assertIn("/mycode", self.sent(1)[-1])
        self.assertIsNotNone(self.store.latest(5))

    def test_manual_refund_does_not_touch_stars(self):
        self.buy()
        self.ctx.args = ["1"]
        asyncio.run(bot.refund(self.msg(uid=1), self.ctx))
        self.assertIn("верни их в Tribute", self.sent(1)[-1])
        self.decide("yes", 1)
        self.ctx.bot.refund_star_payment.assert_not_called()
        self.assertIsNone(self.store.latest(5))

    def test_plan_names(self):
        for name, want in [("Глас: месяц", "month"), ("ГЛАС 1 год", "year"), ("Глас: 12 месяцев", None), ("Подписка на 30 дней в приложении «Глас»", "month"),
                           ("Подписка на 365 дней в приложении «Глас»", "year"), ("Глас на 130 дней", None), ("Месяц", None), ("Глас: месяц и год", None), (None, None)]:
            self.assertEqual(tribute.plan_of(name), want, name)

    def test_products_become_buttons(self):
        rows = [dict(name="Глас: месяц", status="new", amount=19900, currency="rub", link="https://t.me/tribute/app?startapp=p1"),
                dict(name="Глас: год", status="pending", amount=1, currency="rub", link="https://t.me/x")]
        def server(req):
            self.assertEqual(req.headers["Api-Key"], "tk")
            return httpx.Response(200, json={"rows": rows})
        items = asyncio.run(tribute.products("tk", httpx.AsyncClient(transport=httpx.MockTransport(server))))
        self.assertEqual(list(items), ["month"])
        self.ctx.bot_data["shop"]["items"] = items
        u = NS(effective_user=NS(id=5), effective_message=NS(reply_text=AsyncMock()))
        asyncio.run(bot.start(u, self.ctx))
        b = [b for row in u.effective_message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard for b in row if b.url]
        self.assertEqual((b[0].text, b[0].url), ("Месяц: от 199 ₽", rows[0]["link"]))

    def test_button_shows_total(self):
        self.assertEqual([bot.shop_price({"price": p, "currency": c}) for p, c in [(150.0, "RUB"), (1130.0, "RUB"), (150.0, "USD")]],
                         ["200 ₽", "1500 ₽", "от 150 $"])

    def test_install_help(self):
        for q in (None, NS(answer=AsyncMock())):
            u = NS(callback_query=q, effective_message=NS(reply_html=AsyncMock()))
            asyncio.run(bot.install(u, self.ctx))
            t = u.effective_message.reply_html.call_args.args[0]
            for want in ("iPhone", "Android", bot.APP_URL):
                self.assertIn(want, t)
            self.assertLess(len(t), 4096)

    def test_http_signature(self):
        got = []

        async def handle(*event):
            got.append(event)
            if event[1] == 2:
                raise RuntimeError

        async def run():
            server = tribute.serve("tk", handle, 18081)
            out = []
            async with httpx.AsyncClient(trust_env=False) as c:
                async def post(body, sign=None):
                    sign = sign or hmac.new(b"tk", body, hashlib.sha256).hexdigest()
                    out.append((await c.post("http://127.0.0.1:18081/tribute", content=body, headers={"trbt-signature": sign})).status_code)
                good = json.dumps({"name": "new_donation", "event_id": 1, "payload": {"amount": 1}}).encode()
                await post(good)
                await post(good, "0" * 64)
                await post(good, "плохо".encode())
                await post(b"{}")
                await post(good.replace(b'"event_id": 1', b'"event_id": 2'))
            server.stop()
            return out

        self.assertEqual(asyncio.run(run()), [200, 401, 401, 200, 500])
        self.assertEqual(got[0], ("new_donation", 1, {"amount": 1}))


class SbpTest(BotTest):
    """Подменяем только сеть: запросы сверяются с форматом API lava.top."""

    def setUp(self):
        super().setUp()
        self.state, self.total, self.made = "NEW", 199, []

        def server(req):
            if req.method == "POST":
                self.made.append(json.loads(req.content))
                return httpx.Response(201, json={"id": f"inv{len(self.made)}", "status": "new", "amountTotal": {"currency": "RUB", "amount": 199},
                                                 "paymentUrl": "https://pay.example/x"})
            if self.state == "DOWN":
                return httpx.Response(500, text="oops")
            return httpx.Response(200, json={"id": "inv1", "status": self.state, "amount": {"currency": "RUB", "total": self.total, "feePayer": "AUTHOR"}})

        self.ctx.bot.username = "glas_bot"
        self.ctx.user_data = {}
        self.ctx.bot_data.update(lava=lava.Lava("k", httpx.MockTransport(server)), lock=asyncio.Lock())
        self.ctx.application = self.ctx
        self.sent = self.ctx.bot.send_message

    def press(self, data, uid=5):
        q = NS(data=data, from_user=NS(id=uid), answer=AsyncMock())
        return NS(callback_query=q), q

    def texts(self, uid):
        return [c.args[1] for c in self.sent.call_args_list if c.args[0] == uid]

    def order(self):
        async def go():
            await bot.sbp(self.press("sbp:month")[0], self.ctx)
            for t in ("не почта", "ivan@mail.ru"):
                u = self.msg()
                u.message.text = t
                await bot.got_text(u, self.ctx)
        asyncio.run(go())

    def test_asks_email_then_sends_signed_page(self):
        self.order()
        self.assertEqual(len(self.made), 1)
        sent = self.made[0]
        self.assertEqual((sent["email"], sent["offerId"], sent["currency"], sent["paymentProvider"], sent["paymentMethod"]),
                         ("ivan@mail.ru", "off-m", "RUB", "PAY2ME", "SBP"))
        url = self.sent.call_args.kwargs["reply_markup"].inline_keyboard[0][0].url
        self.assertIn("pay.html#", url)
        asyncio.run(bot.sbp(self.press("sbp:month")[0], self.ctx))
        self.assertEqual(len(self.made), 1, "свежая ссылка должна использоваться повторно")

    def test_poll_gives_code_once(self):
        self.order()
        asyncio.run(bot.poll_once(self.ctx))
        self.assertIsNone(self.store.latest(5))
        self.state = "COMPLETED"
        for _ in range(3):
            asyncio.run(bot.poll_once(self.ctx))
        self.assertEqual(sum("Ваш код" in t for t in self.texts(5)), 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 1)

    def test_button_and_poll_together_give_one_code(self):
        self.order()
        self.state = "COMPLETED"

        async def both():
            await asyncio.gather(bot.check(self.press("chk:inv1")[0], self.ctx), bot.poll_once(self.ctx))
        asyncio.run(both())
        self.assertEqual(sum("Ваш код" in t for t in self.texts(5)), 1)

    def test_wrong_amount_gives_no_code(self):
        self.order()
        self.state, self.total = "COMPLETED", 1
        asyncio.run(bot.poll_once(self.ctx))
        self.assertIsNone(self.store.latest(5))
        self.assertTrue(self.texts(1))

    def test_stranger_cannot_check(self):
        self.order()
        self.state = "COMPLETED"
        u, q = self.press("chk:inv1", uid=6)
        asyncio.run(bot.check(u, self.ctx))
        self.assertIsNone(self.store.latest(6))
        self.assertIn("не найден", q.answer.call_args.args[0])

    def test_outage_then_recovery(self):
        self.order()
        self.state = "DOWN"
        asyncio.run(bot.poll_once(self.ctx))
        self.state = "COMPLETED"
        asyncio.run(bot.poll_once(self.ctx))
        self.assertIsNotNone(self.store.latest(5))

    def test_send_failure_is_retried(self):
        self.order()
        self.state = "COMPLETED"
        self.sent.side_effect = bot.TelegramError("сеть")
        asyncio.run(bot.poll_once(self.ctx))
        self.sent.side_effect = None
        asyncio.run(bot.poll_once(self.ctx))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM orders").fetchone()[0], 1)
        self.assertEqual(self.store.invoices("status='done'")[0]["id"], "inv1")

    def test_support_reaches_owner_and_back(self):
        async def go():
            await bot.support(NS(callback_query=None, effective_message=NS(reply_text=AsyncMock())), self.ctx)
            u = self.msg()
            u.message.text, u.effective_user.full_name = "Код не пришёл", "Иван"
            await bot.got_text(u, self.ctx)
            own = self.msg(1)
            own.message.text = "/reply 5 Сейчас\nпроверим"
            await bot.reply(own, self.ctx)
            stranger = self.msg(6)
            stranger.message.text = "/reply 5 спам"
            await bot.reply(stranger, self.ctx)
        asyncio.run(go())
        self.assertIn("Код не пришёл", self.texts(1)[0])
        self.assertEqual(self.texts(5), ["Ответ поддержки:\n\nСейчас\nпроверим"])

    def test_plan_without_offer_is_hidden(self):
        self.assertTrue(bot.sbp_on("month"))
        self.assertFalse(bot.sbp_on("year"))


if __name__ == "__main__":
    unittest.main()
