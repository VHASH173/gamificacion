from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_uid
from ..services import ledger

router = APIRouter(prefix="/users", tags=["users"])


class SyncBody(BaseModel):
    email: str | None = None


class ProfileBody(BaseModel):
    display_name: str | None = None
    avatar_type: str | None = None   # "preset" | "photo" | "none"
    avatar_value: str | None = None


def _profile(uid: str, user: dict) -> dict:
    return {
        "uid": uid,
        "coins": int(user.get("coins", 0)),
        "email": user.get("email"),
        "cosmetics": user.get("cosmetics", []),
        "extra_spins": int(user.get("extra_spins", 0)),
        "display_name": user.get("display_name"),
        "avatar_type": user.get("avatar_type"),
        "avatar_value": user.get("avatar_value"),
    }


@router.post("/sync")
def sync_user(body: SyncBody, uid: str = Depends(get_current_uid)):
    user = ledger.get_or_create_user(uid, body.email)
    return _profile(uid, user)


@router.get("/me")
def me(uid: str = Depends(get_current_uid)):
    user = ledger.get_or_create_user(uid)
    return _profile(uid, user)


@router.post("/profile")
def update_profile(body: ProfileBody, uid: str = Depends(get_current_uid)):
    fields: dict = {}

    if body.display_name is not None:
        dn = body.display_name.strip()
        if not (1 <= len(dn) <= 30):
            raise HTTPException(status_code=400,
                                detail="El nombre debe tener entre 1 y 30 caracteres")
        fields["display_name"] = dn

    if body.avatar_type is not None:
        if body.avatar_type not in ("preset", "photo", "none"):
            raise HTTPException(status_code=400, detail="avatar_type invalido")
        if body.avatar_type == "photo":
            if not (body.avatar_value or "").startswith("https://"):
                raise HTTPException(status_code=400, detail="URL de foto invalida")
        fields["avatar_type"] = body.avatar_type
        fields["avatar_value"] = body.avatar_value

    if not fields:
        raise HTTPException(status_code=400, detail="Nada que actualizar")

    user = ledger.update_profile(uid, fields)
    return _profile(uid, user)