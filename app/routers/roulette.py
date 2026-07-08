import random

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_uid
from ..config import settings
from ..services import ledger

router = APIRouter(prefix="/roulette", tags=["roulette"])

# Orden fijo de la rueda (el frontend dibuja en este mismo orden).
# weight = probabilidad relativa. El jackpot es REAL pero muy raro.
SEGMENTS = [
    {"label": "Sigue", "coins": 0, "weight": 250},
    {"label": "5", "coins": 5, "weight": 350},
    {"label": "10", "coins": 10, "weight": 250},
    {"label": "25", "coins": 25, "weight": 100},
    {"label": "50", "coins": 50, "weight": 49},
    {"label": "1000", "coins": 1000, "weight": 1},  # jackpot ~0.1%
]


class SpinBody(BaseModel):
    source: str  # "free" | "extra" | "ad" | "coins"


@router.get("/config")
def config():
    return {
        "segments": [{"label": s["label"], "coins": s["coins"]} for s in SEGMENTS],
        "coin_cost": settings.roulette_coin_cost,
    }


@router.get("/status")
def status(uid: str = Depends(get_current_uid)):
    return ledger.roulette_status(uid, settings.roulette_cooldown_hours,
                                  settings.roulette_ad_daily_cap)


@router.post("/spin")
def spin(body: SpinBody, uid: str = Depends(get_current_uid)):
    if body.source not in ("free", "extra", "ad", "coins"):
        raise HTTPException(status_code=400, detail="Fuente de giro invalida")

    idx = random.choices(range(len(SEGMENTS)),
                         weights=[s["weight"] for s in SEGMENTS], k=1)[0]
    prize = SEGMENTS[idx]["coins"]

    res = ledger.roulette_spin(uid, body.source, prize,
                               settings.roulette_cooldown_hours,
                               settings.roulette_coin_cost,
                               settings.roulette_ad_daily_cap)
    if not res["ok"]:
        msg = {
            "free_cooldown": "Tu giro gratis ya lo usaste, vuelve manana",
            "no_extra": "No tenes giros extra",
            "insufficient": "Saldo insuficiente",
            "ad_limit": "Llegaste al limite de giros por anuncio de hoy",
        }.get(res["reason"], "No se pudo girar")
        raise HTTPException(status_code=400, detail=msg)

    return {"index": idx, "label": SEGMENTS[idx]["label"], "prize": prize,
            "coins": res["coins"], "extra_spins": res.get("extra_spins", 0)}