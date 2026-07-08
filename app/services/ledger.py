"""Logica de coins sobre Firestore, con idempotencia por trans_id."""
from datetime import datetime, timezone

from firebase_admin import firestore

from ..firebase import get_db


def _now():
    return datetime.now(timezone.utc)


def get_or_create_user(uid: str, email: str | None = None) -> dict:
    db = get_db()
    ref = db.collection("users").document(uid)
    snap = ref.get()
    if snap.exists:
        return snap.to_dict()
    data = {
        "uid": uid,
        "email": email,
        "coins": 0,
        "createdAt": _now(),
        "updatedAt": _now(),
    }
    ref.set(data)
    return data


def get_balance(uid: str) -> int:
    db = get_db()
    snap = db.collection("users").document(uid).get()
    if not snap.exists:
        return 0
    return int(snap.to_dict().get("coins", 0))


def apply_transaction(uid: str, amount: int, ttype: str, source: str,
                      trans_id: str, meta: dict | None = None) -> dict:
    db = get_db()
    user_ref = db.collection("users").document(uid)
    tx_ref = db.collection("transactions").document(trans_id)

    @firestore.transactional
    def _run(transaction):
        tx_snap = tx_ref.get(transaction=transaction)
        if tx_snap.exists:
            user_snap = user_ref.get(transaction=transaction)
            bal = int(user_snap.to_dict().get("coins", 0)) if user_snap.exists else 0
            return {"applied": False, "balance": bal}

        user_snap = user_ref.get(transaction=transaction)
        if user_snap.exists:
            current = int(user_snap.to_dict().get("coins", 0))
        else:
            current = 0
            transaction.set(user_ref, {
                "uid": uid, "email": None, "coins": 0,
                "createdAt": _now(), "updatedAt": _now(),
            })

        delta = amount if ttype == "credit" else -amount
        new_balance = max(0, current + delta)

        transaction.update(user_ref, {"coins": new_balance, "updatedAt": _now()})
        transaction.set(tx_ref, {
            "uid": uid,
            "amount": amount,
            "type": ttype,
            "source": source,
            "meta": meta or {},
            "balanceAfter": new_balance,
            "createdAt": _now(),
        })
        return {"applied": True, "balance": new_balance}

    return _run(db.transaction())


def create_withdrawal(uid: str, amount_coins: int, method: str, account: str,
                      coins_per_unit: int, currency: str) -> dict:
    """Crea un retiro y descuenta coins de forma atomica.

    Lanza ValueError('insufficient') si no alcanza el saldo.
    """
    db = get_db()
    user_ref = db.collection("users").document(uid)
    wd_ref = db.collection("withdrawals").document()  # id automatico

    @firestore.transactional
    def _run(transaction):
        user_snap = user_ref.get(transaction=transaction)
        current = int(user_snap.to_dict().get("coins", 0)) if user_snap.exists else 0
        if amount_coins > current:
            raise ValueError("insufficient")

        new_balance = current - amount_coins
        amount_currency = round(amount_coins / coins_per_unit, 2)

        transaction.update(user_ref, {"coins": new_balance, "updatedAt": _now()})
        transaction.set(wd_ref, {
            "uid": uid,
            "amountCoins": amount_coins,
            "amountCurrency": amount_currency,
            "currency": currency,
            "method": method,
            "account": account,
            "status": "pending",
            "createdAt": _now(),
        })
        tx_ref = db.collection("transactions").document(f"wd_{wd_ref.id}")
        transaction.set(tx_ref, {
            "uid": uid,
            "amount": amount_coins,
            "type": "debit",
            "source": "withdrawal",
            "meta": {"method": method, "withdrawal_id": wd_ref.id},
            "balanceAfter": new_balance,
            "createdAt": _now(),
        })
        return {
            "balance": new_balance,
            "withdrawal_id": wd_ref.id,
            "amountCurrency": amount_currency,
        }

    return _run(db.transaction())


def list_withdrawals(uid: str, limit: int = 20) -> list:
    """Historial de retiros del usuario (sin indice compuesto: ordena en Python)."""
    db = get_db()
    q = db.collection("withdrawals").where("uid", "==", uid).limit(50)
    items = [{**d.to_dict(), "id": d.id} for d in q.stream()]
    items.sort(key=lambda x: x.get("createdAt") or datetime.min.replace(tzinfo=timezone.utc),
               reverse=True)
    return items[:limit]


def buy_item(uid: str, item_id: str, item: dict) -> dict:
    """Compra atomica: valida saldo, cobra, entrega el item y registra la compra.

    Devuelve {"ok": bool, "reason": str|None, "coins": int}.
    reason puede ser: "insufficient" (saldo) o "already_owned" (cosmetico repetido).
    """
    import uuid
    db = get_db()
    user_ref = db.collection("users").document(uid)
    trans_id = f"buy_{uuid.uuid4().hex}"
    tx_ref = db.collection("transactions").document(trans_id)
    price = int(item["price"])

    @firestore.transactional
    def _run(transaction):
        snap = user_ref.get(transaction=transaction)
        if not snap.exists:
            return {"ok": False, "reason": "insufficient", "coins": 0}
        data = snap.to_dict()
        coins = int(data.get("coins", 0))
        cosmetics = list(data.get("cosmetics", []))
        extra_spins = int(data.get("extra_spins", 0))

        if item["type"] == "cosmetic" and item["value"] in cosmetics:
            return {"ok": False, "reason": "already_owned", "coins": coins}
        if coins < price:
            return {"ok": False, "reason": "insufficient", "coins": coins}

        new_coins = coins - price
        updates = {"coins": new_coins, "updatedAt": _now()}
        if item["type"] == "spins":
            updates["extra_spins"] = extra_spins + int(item["value"])
        elif item["type"] == "cosmetic":
            cosmetics.append(item["value"])
            updates["cosmetics"] = cosmetics

        transaction.update(user_ref, updates)
        transaction.set(tx_ref, {
            "uid": uid,
            "amount": price,
            "type": "debit",
            "source": "store",
            "meta": {"item_id": item_id, "item": item},
            "balanceAfter": new_coins,
            "createdAt": _now(),
        })
        return {"ok": True, "reason": None, "coins": new_coins}

    return _run(db.transaction())


def update_profile(uid: str, fields: dict) -> dict:
    """Actualiza campos del perfil del usuario (merge)."""
    db = get_db()
    ref = db.collection("users").document(uid)
    fields = dict(fields)
    fields["updatedAt"] = _now()
    ref.set(fields, merge=True)
    return ref.get().to_dict()


# ---------------- JUEGOS ----------------
import uuid as _uuid
from datetime import timedelta


def scratch_play(uid: str, prize: int, cooldown_hours: int) -> dict:
    """Rasca y gana atomico con cooldown. prize ya viene sorteado del router."""
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        now = _now()
        last = data.get("last_scratch")
        if last is not None:
            avail = last + timedelta(hours=cooldown_hours)
            if now < avail:
                return {"ok": False, "reason": "cooldown",
                        "next_at": avail, "coins": int(data.get("coins", 0))}
        coins = int(data.get("coins", 0)) + prize
        t.set(ref, {"coins": coins, "last_scratch": now, "updatedAt": now},
              merge=True)
        if prize > 0:
            tx = db.collection("transactions").document(f"scratch_{_uuid.uuid4().hex}")
            t.set(tx, {"uid": uid, "amount": prize, "type": "credit",
                       "source": "scratch", "balanceAfter": coins,
                       "createdAt": now})
        return {"ok": True, "prize": prize, "coins": coins,
                "next_at": now + timedelta(hours=cooldown_hours)}

    return _run(db.transaction())


def coinflip(uid: str, bet: int, won: bool) -> dict:
    """Apuesta atomica. won ya viene resuelto del router (RNG server-side)."""
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        coins = int(data.get("coins", 0))
        if bet > coins:
            return {"ok": False, "reason": "insufficient", "coins": coins}
        new_coins = coins - bet + (2 * bet if won else 0)
        now = _now()
        t.update(ref, {"coins": new_coins, "updatedAt": now})
        tx = db.collection("transactions").document(f"flip_{_uuid.uuid4().hex}")
        t.set(tx, {"uid": uid, "amount": bet,
                   "type": "credit" if won else "debit",
                   "source": "coinflip", "balanceAfter": new_coins,
                   "meta": {"won": won}, "createdAt": now})
        return {"ok": True, "coins": new_coins}

    return _run(db.transaction())


def trivia_reward(uid: str, qid: str, reward: int) -> dict:
    """Acredita el premio de trivia solo la primera vez que se responde bien esa pregunta."""
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        answered = list(data.get("trivia_answered", []))
        coins = int(data.get("coins", 0))
        if qid in answered:
            return {"ok": True, "rewarded": False, "coins": coins}
        answered.append(qid)
        coins += reward
        now = _now()
        t.set(ref, {"coins": coins, "trivia_answered": answered,
                    "updatedAt": now}, merge=True)
        tx = db.collection("transactions").document(f"trivia_{_uuid.uuid4().hex}")
        t.set(tx, {"uid": uid, "amount": reward, "type": "credit",
                   "source": "trivia", "balanceAfter": coins, "createdAt": now})
        return {"ok": True, "rewarded": True, "coins": coins}

    return _run(db.transaction())


def get_trivia_answered(uid: str) -> list:
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return []
    return list(snap.to_dict().get("trivia_answered", []))


def get_last_scratch(uid: str):
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return None
    return snap.to_dict().get("last_scratch")


# ---- TRIVIA v2 (limite diario + generada) ----
def _today_str():
    return _now().strftime("%Y-%m-%d")


def trivia_used_today(uid: str) -> int:
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return 0
    d = snap.to_dict()
    if d.get("trivia_day") != _today_str():
        return 0
    return int(d.get("trivia_count", 0))


def trivia_step(uid: str, correct: bool, reward: int, daily_limit: int) -> dict:
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        day = _today_str()
        count = int(data.get("trivia_count", 0)) if data.get("trivia_day") == day else 0
        coins = int(data.get("coins", 0))
        if count >= daily_limit:
            return {"ok": False, "reason": "limit", "coins": coins,
                    "reward": 0, "remaining": 0}
        count += 1
        add = reward if correct else 0
        coins += add
        now = _now()
        t.set(ref, {"coins": coins, "trivia_day": day, "trivia_count": count,
                    "updatedAt": now}, merge=True)
        if add > 0:
            tx = db.collection("transactions").document(f"trivia_{_uuid.uuid4().hex}")
            t.set(tx, {"uid": uid, "amount": add, "type": "credit",
                       "source": "trivia", "balanceAfter": coins, "createdAt": now})
        return {"ok": True, "coins": coins, "reward": add,
                "remaining": daily_limit - count}

    return _run(db.transaction())


# ---- FEED de ganadores reales ----
def _mask_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        return "Alguien"
    if "@" in name:
        name = name.split("@")[0]
    if len(name) <= 3:
        return name + "***"
    return name[:4] + "***"


def recent_wins(limit: int = 15) -> list:
    db = get_db()
    games = {"scratch", "coinflip", "trivia"}
    docs = (db.collection("transactions")
            .order_by("createdAt", direction=firestore.Query.DESCENDING)
            .limit(60).stream())
    out = []
    name_cache = {}
    for d in docs:
        tx = d.to_dict()
        if tx.get("type") != "credit" or tx.get("source") not in games:
            continue
        uid = tx.get("uid")
        if uid not in name_cache:
            usnap = db.collection("users").document(uid).get()
            udata = usnap.to_dict() if usnap.exists else {}
            name_cache[uid] = _mask_name(
                udata.get("display_name") or udata.get("email") or "")
        out.append({
            "name": name_cache[uid],
            "amount": int(tx.get("amount", 0)),
            "game": tx.get("source"),
        })
        if len(out) >= limit:
            break
    return out


# ---- ANUNCIOS RECOMPENSADOS ----
def ad_used_today(uid: str) -> int:
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return 0
    d = snap.to_dict()
    if d.get("ad_day") != _today_str():
        return 0
    return int(d.get("ad_count", 0))


def ad_reward_step(uid: str, reward: int, daily_limit: int) -> dict:
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        day = _today_str()
        count = int(data.get("ad_count", 0)) if data.get("ad_day") == day else 0
        coins = int(data.get("coins", 0))
        if count >= daily_limit:
            return {"ok": False, "coins": coins, "reward": 0, "remaining": 0}
        count += 1
        coins += reward
        now = _now()
        t.set(ref, {"coins": coins, "ad_day": day, "ad_count": count,
                    "updatedAt": now}, merge=True)
        tx = db.collection("transactions").document(f"ad_{_uuid.uuid4().hex}")
        t.set(tx, {"uid": uid, "amount": reward, "type": "credit",
                   "source": "ad", "balanceAfter": coins, "createdAt": now})
        return {"ok": True, "coins": coins, "reward": reward,
                "remaining": daily_limit - count}

    return _run(db.transaction())


# ---- ANUNCIOS (rewarded) ----
def ads_used_today(uid: str) -> int:
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return 0
    d = snap.to_dict()
    if d.get("ads_day") != _today_str():
        return 0
    return int(d.get("ads_count", 0))


def ads_reward(uid: str, amount: int, daily_cap: int) -> dict:
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        day = _today_str()
        count = int(data.get("ads_count", 0)) if data.get("ads_day") == day else 0
        coins = int(data.get("coins", 0))
        if count >= daily_cap:
            return {"ok": False, "reason": "limit", "coins": coins, "remaining": 0}
        count += 1
        coins += amount
        now = _now()
        t.set(ref, {"coins": coins, "ads_day": day, "ads_count": count,
                    "updatedAt": now}, merge=True)
        tx = db.collection("transactions").document(f"ad_{_uuid.uuid4().hex}")
        t.set(tx, {"uid": uid, "amount": amount, "type": "credit",
                   "source": "ad", "balanceAfter": coins, "createdAt": now})
        return {"ok": True, "coins": coins, "reward": amount,
                "remaining": daily_cap - count}

    return _run(db.transaction())


# ---- RULETA ----
def get_last_roulette(uid: str):
    snap = get_db().collection("users").document(uid).get()
    if not snap.exists:
        return None
    return snap.to_dict().get("last_roulette")


def roulette_status(uid: str, cooldown_hours: int, ad_cap: int) -> dict:
    snap = get_db().collection("users").document(uid).get()
    d = snap.to_dict() if snap.exists else {}
    now = _now()
    last = d.get("last_roulette")
    free_available = last is None or now >= (last + timedelta(hours=cooldown_hours))
    next_free = None if free_available else (last + timedelta(hours=cooldown_hours)).isoformat()
    day = _today_str()
    ad_used = int(d.get("roulette_ad_count", 0)) if d.get("roulette_ad_day") == day else 0
    return {
        "free_available": free_available,
        "next_free_at": next_free,
        "extra_spins": int(d.get("extra_spins", 0)),
        "coins": int(d.get("coins", 0)),
        "ad_remaining": max(0, ad_cap - ad_used),
    }


def roulette_spin(uid, source, prize_coins, cooldown_hours, coin_cost, ad_cap):
    db = get_db()
    ref = db.collection("users").document(uid)

    @firestore.transactional
    def _run(t):
        snap = ref.get(transaction=t)
        data = snap.to_dict() if snap.exists else {}
        now = _now()
        updates = {"updatedAt": now}

        if source == "free":
            last = data.get("last_roulette")
            if last is not None and now < (last + timedelta(hours=cooldown_hours)):
                return {"ok": False, "reason": "free_cooldown"}
            updates["last_roulette"] = now
        elif source == "extra":
            es = int(data.get("extra_spins", 0))
            if es <= 0:
                return {"ok": False, "reason": "no_extra"}
            updates["extra_spins"] = es - 1
        elif source == "coins":
            if int(data.get("coins", 0)) < coin_cost:
                return {"ok": False, "reason": "insufficient"}
        elif source == "ad":
            day = _today_str()
            used = int(data.get("roulette_ad_count", 0)) if data.get("roulette_ad_day") == day else 0
            if used >= ad_cap:
                return {"ok": False, "reason": "ad_limit"}
            updates["roulette_ad_day"] = day
            updates["roulette_ad_count"] = used + 1
        else:
            return {"ok": False, "reason": "bad_source"}

        coins = int(data.get("coins", 0)) + prize_coins
        if source == "coins":
            coins -= coin_cost
        updates["coins"] = coins
        t.set(ref, updates, merge=True)

        if prize_coins > 0:
            tx = db.collection("transactions").document(f"roulette_{_uuid.uuid4().hex}")
            t.set(tx, {"uid": uid, "amount": prize_coins, "type": "credit",
                       "source": "roulette", "balanceAfter": coins, "createdAt": now})
        return {"ok": True, "coins": coins, "prize": prize_coins,
                "extra_spins": updates.get("extra_spins",
                                           int(data.get("extra_spins", 0)))}

    return _run(db.transaction())