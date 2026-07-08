from fastapi import APIRouter, Depends, HTTPException

from ..auth import get_current_uid
from ..config import settings
from ..services import ledger

router = APIRouter(prefix="/ads", tags=["ads"])


@router.get("/status")
def ads_status(uid: str = Depends(get_current_uid)):
    used = ledger.ads_used_today(uid)
    return {
        "reward": settings.ads_reward_coins,
        "remaining": max(0, settings.ads_daily_limit - used),
        "daily_limit": settings.ads_daily_limit,
    }


@router.post("/reward")
def ad_reward(uid: str = Depends(get_current_uid)):
    res = ledger.ads_reward(uid, settings.ads_reward_coins, settings.ads_daily_limit)
    if not res["ok"]:
        raise HTTPException(status_code=400,
                            detail="Llegaste al limite de anuncios de hoy")
    return {"coins": res["coins"], "reward": res["reward"],
            "remaining": res["remaining"]}