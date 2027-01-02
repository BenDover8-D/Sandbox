"""Коды доступа: подписанные, приложение проверяет их само, без сервера.

Код = base64url(версия 1 байт | номер 4 байта | последний день 2 байта | подпись ECDSA P-256 64 байта).
Закрытый ключ лежит только в data/key.pem. Потеряешь его - старые коды продолжат
работать, но новые выпускать придётся с новым ключом и обновлять приложение.
"""
import base64
import json
import os
import struct
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

DAY = 86400


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def load_key(path: Path) -> ec.EllipticCurvePrivateKey:
    if path.exists():
        return serialization.load_pem_private_key(path.read_bytes(), None)
    key = ec.generate_private_key(ec.SECP256R1())
    path.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(pem)
    return key


def public(key) -> str:
    """Открытый ключ для pay.js. Его можно показывать кому угодно."""
    return b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def make(key, serial: int, until: int) -> str:
    """until - время в секундах; код действует до конца этого дня (UTC)."""
    body = struct.pack(">BIH", 1, serial, until // DAY)
    return b64(body + _sign(key, body))


def sign_link(key, data: dict, kind="pay") -> str:
    """Подписанные данные: pay - ссылка на оплату для pay.html, rev - список отключённых кодов."""
    body = kind.encode() + b":" + json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    return b64(_sign(key, body) + body)


def _sign(key, body: bytes) -> bytes:
    r, s = decode_dss_signature(key.sign(body, ec.ECDSA(hashes.SHA256())))
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")
