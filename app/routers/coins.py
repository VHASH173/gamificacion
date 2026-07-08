import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import get_current_uid
from ..config import settings
from ..firebase import get_db
from ..services import ledger

router = APIRouter(prefix="/coins", tags=["coins"])


class SpendBody(BaseModel):
    amount: int = Field(gt=0)
    reason: str = "spend"


class RedeemBody(BaseModel):
    amount: int = Field(gt=0)          # coins a canjear
    method: str = "paypal"             # metodo de pago
    account: str = Field(min_length=3)  # email/usuario de PayPal


@router.get("/balance")
def balance(uid: str = Depends(get_current_uid)):
    return {"uid": uid, "coins": ledger.get_balance(uid)}


@router.get("/config")
def coin_config():
    """Datos que el front necesita para mostrar la pantalla de canje."""
    return {
        "coins_per_usd": settings.coins_per_usd,
        "min_withdraw_coins": settings.min_withdraw_coins,
    }


@router.post("/spend")
def spend(body: SpendBody, uid: str = Depends(get_current_uid)):
    current = ledger.get_balance(uid)
    if body.amount > current:
        raise HTTPException(status_code=400, detail="Saldo insuficiente")
    res = ledger.apply_transaction(
        uid=uid, amount=body.amount, ttype="debit",
        source=body.reason, trans_id=f"spend_{uuid.uuid4().hex}",
    )
    return {"uid": uid, "coins": res["balance"]}


@router.post("/redeem")
def redeem(body: RedeemBody, uid: str = Depends(get_current_uid)):
    # 1) Validar minimo
    if body.amount < settings.min_withdraw_coins:
        raise HTTPException(
            status_code=400,
            detail=f"El minimo de retiro es {settings.min_withdraw_coins} coins",
        )
    # 2) Validar saldo
    current = ledger.get_balance(uid)
    if body.amount > current:
        raise HTTPException(status_code=400, detail="Saldo insuficiente")

    # 3) Debitar de forma atomica
    trans_id = f"redeem_{uuid.uuid4().hex}"
    usd_value = round(body.amount / settings.coins_per_usd, 2)
    res = ledger.apply_transaction(
        uid=uid, amount=body.amount, ttype="debit", source="redeem",
        trans_id=trans_id,
        meta={"method": body.method, "account": body.account, "usd": usd_value},
    )

    # 4) Registrar la solicitud de pago (pending) para procesar despues
    db = get_db()
    db.collection("redemptions").document(trans_id).set({
        "uid": uid,
        "coins": body.amount,
        "usd": usd_value,
        "method": body.method,
        "account": body.account,
        "status": "pending",
        "createdAt": datetime.now(timezone.utc),
    })

    return {
        "uid": uid,
        "coins": res["balance"],
        "redeemed": body.amount,
        "usd": usd_value,
        "status": "pending",
    }