"""Postback server-to-server de CPX Research.

Verificacion (doc oficial CPX): hash == md5(user_id + "-" + secure_hash_salt).
status: 1 = completado (acredita), 2 = reversion/cancelacion (descuenta).
"""
import hashlib

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from ..config import settings
from ..services import ledger

router = APIRouter(prefix="/cpx", tags=["cpx"])


def _expected_hash(user_id: str) -> str:
    raw = f"{user_id}-{settings.cpx_secure_hash}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


@router.get("/postback", response_class=PlainTextResponse)
def cpx_postback(
    status: str = Query(...),
    trans_id: str = Query(...),
    user_id: str = Query(...),
    amount_local: float = Query(0),
    hash: str = Query(...),
    amount_usd: float = Query(0),
    offer_id: str = Query(""),
    ip_click: str = Query(""),
):
    if not settings.cpx_secure_hash:
        return PlainTextResponse("error: server not configured", status_code=500)
    if hash.lower() != _expected_hash(user_id).lower():
        return PlainTextResponse("error: bad hash", status_code=403)

    coins = int(round(amount_local))
    if coins <= 0:
        return PlainTextResponse("ok")

    ttype = "credit" if status == "1" else "debit"
    ledger.apply_transaction(
        uid=user_id,
        amount=coins,
        ttype=ttype,
        source="cpx",
        trans_id=trans_id,
        meta={"offer_id": offer_id, "amount_usd": amount_usd, "status": status},
    )
    return PlainTextResponse("ok")
