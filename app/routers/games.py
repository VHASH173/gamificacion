import base64
import hashlib
import hmac
import json
import random
import time
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import get_current_uid
from ..config import settings
from ..services import ledger
from ..services.ledger import _now

router = APIRouter(prefix="/games", tags=["games"])

# ---- RASCA Y GANA ----
# Mayormente 0-15 (promedio ~6.5). Jackpots reales pero raros (100/200).
SCRATCH_PRIZES = [
    (0, 45), (5, 30), (10, 15), (15, 8), (100, 1.5), (200, 0.5),
]


@router.get("/scratch/status")
def scratch_status(uid: str = Depends(get_current_uid)):
    last = ledger.get_last_scratch(uid)
    if last is None:
        return {"can_play": True, "next_at": None}
    avail = last + timedelta(hours=settings.scratch_cooldown_hours)
    if _now() >= avail:
        return {"can_play": True, "next_at": None}
    return {"can_play": False, "next_at": avail.isoformat()}


@router.post("/scratch/play")
def scratch_play(uid: str = Depends(get_current_uid)):
    prizes = [p for p, _ in SCRATCH_PRIZES]
    weights = [w for _, w in SCRATCH_PRIZES]
    prize = random.choices(prizes, weights=weights, k=1)[0]
    res = ledger.scratch_play(uid, prize, settings.scratch_cooldown_hours)
    if not res["ok"]:
        raise HTTPException(status_code=400, detail="Ya jugaste. Vuelve mas tarde.")
    return {"prize": res["prize"], "coins": res["coins"],
            "next_at": res["next_at"].isoformat()}


# ---- CARA O CRUZ (con ventaja de la casa) ----
class FlipBody(BaseModel):
    bet: int = Field(gt=0)
    choice: str


COINFLIP_MIN = 10
COINFLIP_MAX = 1000


@router.get("/coinflip/config")
def coinflip_config():
    return {"min": COINFLIP_MIN, "max": COINFLIP_MAX}


@router.post("/coinflip")
def coinflip(body: FlipBody, uid: str = Depends(get_current_uid)):
    if body.choice not in ("heads", "tails"):
        raise HTTPException(status_code=400, detail="Elegi cara o cruz")
    if body.bet < COINFLIP_MIN or body.bet > COINFLIP_MAX:
        raise HTTPException(status_code=400,
                            detail=f"Apuesta entre {COINFLIP_MIN} y {COINFLIP_MAX}")

    # La probabilidad de ganar la define el server (< 50% = gana la casa)
    won = random.random() < settings.coinflip_win_prob
    # El resultado mostrado es coherente con si gano o no
    result = body.choice if won else ("tails" if body.choice == "heads" else "heads")

    res = ledger.coinflip(uid, body.bet, won)
    if not res["ok"]:
        raise HTTPException(status_code=400, detail="Saldo insuficiente")
    return {"result": result, "won": won,
            "payout": body.bet * 2 if won else 0, "coins": res["coins"]}


# ---- TRIVIA (generada infinita + token firmado + limite diario) ----
def _gen_question():
    kind = random.choice(["suma", "resta", "mult", "mayor", "secuencia"])
    if kind == "suma":
        a, b = random.randint(10, 99), random.randint(10, 99)
        val = a + b
        q = f"Cuanto es {a} + {b}?"
    elif kind == "resta":
        a, b = random.randint(30, 99), random.randint(1, 29)
        val = a - b
        q = f"Cuanto es {a} - {b}?"
    elif kind == "mult":
        a, b = random.randint(2, 12), random.randint(2, 12)
        val = a * b
        q = f"Cuanto es {a} x {b}?"
    elif kind == "mayor":
        nums = random.sample(range(10, 999), 4)
        val = max(nums)
        opts = [str(n) for n in nums]
        return "Cual es el numero mayor?", opts, opts.index(str(val))
    else:  # secuencia
        start = random.randint(1, 20)
        step = random.randint(2, 9)
        seq = [start + step * i for i in range(4)]
        val = start + step * 4
        q = f"Que numero sigue: {seq[0]}, {seq[1]}, {seq[2]}, {seq[3]}, ?"

    # opciones numericas con distractores unicos
    opts_set = {val}
    while len(opts_set) < 4:
        opts_set.add(val + random.randint(-10, 10) or val + 1)
    opts = list(opts_set)
    random.shuffle(opts)
    return q, [str(o) for o in opts], opts.index(val)


def _sign(answer_index: int) -> str:
    payload = {"a": answer_index, "ts": int(time.time()),
               "n": random.randint(0, 10 ** 9)}
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
    sig = hmac.new(settings.trivia_secret.encode(), raw.encode(),
                   hashlib.sha256).hexdigest()[:16]
    return f"{raw}.{sig}"


def _verify(token: str):
    try:
        raw, sig = token.rsplit(".", 1)
        exp = hmac.new(settings.trivia_secret.encode(), raw.encode(),
                       hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig, exp):
            return None
        return json.loads(base64.urlsafe_b64decode(raw))
    except Exception:
        return None


class TriviaAnswerBody(BaseModel):
    token: str
    choice: int


@router.get("/trivia/next")
def trivia_next(uid: str = Depends(get_current_uid)):
    used = ledger.trivia_used_today(uid)
    if used >= settings.trivia_daily_limit:
        return {"limit_reached": True}
    q, options, ai = _gen_question()
    return {
        "limit_reached": False,
        "q": q,
        "options": options,
        "token": _sign(ai),
        "reward": settings.trivia_reward,
        "seconds": 10,
        "remaining": settings.trivia_daily_limit - used,
    }


@router.post("/trivia/answer")
def trivia_answer(body: TriviaAnswerBody, uid: str = Depends(get_current_uid)):
    payload = _verify(body.token)
    if payload is None:
        raise HTTPException(status_code=400, detail="Token invalido")

    elapsed = time.time() - payload["ts"]
    timeout = elapsed > 13  # 10s + margen de red
    correct_index = int(payload["a"])
    is_correct = (body.choice == correct_index) and not timeout

    res = ledger.trivia_step(uid, is_correct, settings.trivia_reward,
                             settings.trivia_daily_limit)
    return {
        "correct": is_correct,
        "timeout": timeout,
        "correct_index": correct_index,
        "reward": res.get("reward", 0),
        "coins": res.get("coins", 0),
        "remaining": res.get("remaining", 0),
        "limit_reached": not res["ok"],
    }


# ---- FEED DE GANADORES REALES ----
@router.get("/feed")
def feed(uid: str = Depends(get_current_uid)):
    return {"winners": ledger.recent_wins(limit=15)}