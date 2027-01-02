import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

os.environ.update(OWNER_ID="1", STARS_MONTH="150", STARS_YEAR="1000")
import bot
import codes


class BotTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = Path(self.dir.name)
        self.store = bot.Store(d / "o.db")
        self.addCleanup(self.store.db.close)
        self.key = codes.load_key(d / "key.pem")
        self.ctx = NS(bot_data={"store": self.store, "key": self.key}, bot=AsyncMock(), args=[])

    def msg(self, uid=5, **kw):
        return NS(effective_user=NS(id=uid), message=NS(reply_html=AsyncMock(), reply_text=AsyncMock(), **kw))

    def test_key_is_kept_and_private(self):
        p = Path(self.dir.name) / "key.pem"
        self.assertEqual(codes.public(codes.load_key(p)), codes.public(self.key))
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_same_payment_twice_gives_one_order(self):
        self.assertEqual(self.store.add(5, "month", 150, "c1"), self.store.add(5, "month", 150, "c1"))

    def test_renewal_extends(self):
        now = int(time.time())
        _, a = self.store.add(5, "month", 150, "c1", now)
        _, b = self.store.add(5, "year", 1000, "c2", now)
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
        self.ctx.args = ["year"]
        u = self.msg(uid=5)
        asyncio.run(bot.give(u, self.ctx))
        u.message.reply_html.assert_not_called()
        u = self.msg(uid=1)
        asyncio.run(bot.give(u, self.ctx))
        u.message.reply_html.assert_awaited()

    def test_refund_cancels_order(self):
        n, _ = self.store.add(5, "month", 150, "c1")
        self.ctx.args = [str(n)]
        asyncio.run(bot.refund(self.msg(uid=1), self.ctx))
        self.ctx.bot.refund_star_payment.assert_awaited_with(5, "c1")
        self.assertIsNone(self.store.latest(5))


if __name__ == "__main__":
    unittest.main()
