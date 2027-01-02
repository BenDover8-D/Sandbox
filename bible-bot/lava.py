"""Клиент lava.top (API 1.24.0, https://gate.lava.top/docs): создать платёж СБП и узнать его статус."""
import httpx


class LavaError(Exception):
    pass


class Lava:
    def __init__(self, key, transport=None):
        self.http = httpx.AsyncClient(base_url="https://gate.lava.top", headers={"X-Api-Key": key}, timeout=20, transport=transport)

    async def _call(self, method, path, **kw):
        try:
            r = await self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise LavaError(f"нет связи: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise LavaError(f"{r.status_code} {r.text[:300]}")
        try:
            return r.json()
        except ValueError as e:
            raise LavaError("ответ не JSON") from e

    async def create(self, offer, email, back):
        """back - адрес страницы возврата, к нему добавится done, fail или cancel."""
        d = await self._call("POST", "/api/v3/invoice", json={
            "email": email, "offerId": offer, "currency": "RUB", "paymentProvider": "PAY2ME", "paymentMethod": "SBP", "buyerLanguage": "RU",
            "successful_return_url": back + "done", "failure_return_url": back + "fail", "cancel_return_url": back + "cancel"})
        try:
            total = d["amountTotal"]
            if total["currency"] != "RUB" or not str(d["paymentUrl"]).startswith("https://"):
                raise LavaError("неожиданная валюта или ссылка")
            return {"id": d["id"], "url": d["paymentUrl"], "price": float(total["amount"])}
        except (KeyError, TypeError, ValueError) as e:
            raise LavaError(f"не хватает поля {e}") from e

    async def status(self, invoice_id):
        d = await self._call("GET", f"/api/v1/payment-intents/{invoice_id}")
        try:
            return {"status": d["status"], "currency": d["amount"]["currency"], "total": float(d["amount"]["total"])}
        except (KeyError, TypeError, ValueError) as e:
            raise LavaError(f"не хватает поля {e}") from e

    async def close(self):
        await self.http.aclose()
