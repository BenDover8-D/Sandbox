"""Tribute: список товаров и приём уведомлений об оплате. Формат: https://wiki.tribute.tg/for-content-creators/api-documentation"""
import hashlib
import hmac
import json
import logging
import re

import httpx
from tornado.httpserver import HTTPServer
from tornado.web import Application, RequestHandler

API = "https://tribute.tg/api/v1"
log = logging.getLogger("glas.tribute")


def signed(key, body, signature):
    return hmac.compare_digest(hmac.new(key.encode(), body, hashlib.sha256).hexdigest().encode(), (signature or "").strip().lower().encode())


def plan_of(name):
    """Срок узнаём по названию товара: «Глас: месяц», «Глас: год» или «Подписка на 30 (365) дней … «Глас»»."""
    found = {plan for word, plan in (("месяц", "month"), (r"30\s+дней", "month"), ("год", "year"), (r"365\s+дней", "year")) if re.search(rf"\b{word}\b", (name or "").lower())}
    return found.pop() if "глас" in (name or "").lower() and len(found) == 1 else None


async def products(key, http=None):
    """Товары для кнопок: {"month": {"price": 199, "currency": "RUB", "url": ...}}."""
    async with http or httpx.AsyncClient(timeout=6) as client:
        r = await client.get(f"{API}/products", params={"type": "digital", "size": 100}, headers={"Api-Key": key})
    r.raise_for_status()
    found = {}
    for p in r.json().get("rows") or []:
        plan, url = plan_of(p.get("name")), p.get("link") or ""
        # Только что созданный товар приходит со статусом new, хотя в документации его нет
        if plan and p.get("status") not in ("pending", "rejected") and url.startswith("https://"):
            found[plan] = {"price": p["amount"] / 100, "currency": p["currency"].upper(), "url": url}
    return found


class Hook(RequestHandler):
    def initialize(self, key, handle):
        self.key, self.handle = key, handle

    def get(self):
        self.write("ok")

    async def post(self):
        if not signed(self.key, self.request.body, self.request.headers.get("trbt-signature")):
            self.set_status(401)
            return
        try:
            event = json.loads(self.request.body)
            name, payload = event["name"], event["payload"]
        except (ValueError, KeyError, TypeError):
            log.warning("непонятное уведомление")  # например, проверочное: отвечаем 200, чтобы его не повторяли
            return
        # При ошибке уйдёт ответ 500, и Tribute повторит уведомление позже
        await self.handle(name, event.get("event_id"), payload)


def serve(key, handle, port):
    server = HTTPServer(Application([(r"(?s)/tribute.*", Hook, {"key": key, "handle": handle})], log_function=lambda h: None), max_buffer_size=1 << 20)
    server.listen(port, "127.0.0.1")
    return server
