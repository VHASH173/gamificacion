"""Dependencia de auth: valida el ID token de Firebase que manda el front."""
from fastapi import Depends, Header, HTTPException, status
from firebase_admin import auth as fb_auth

from .firebase import get_db  # fuerza init de Firebase antes de verificar tokens


def get_current_uid(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta el header Authorization: Bearer <idToken>",
        )
    id_token = authorization.split(" ", 1)[1].strip()
    get_db()  # asegura Firebase inicializado
    try:
        decoded = fb_auth.verify_id_token(id_token)
        return decoded["uid"]
    except Exception as e:
        print("=== ERROR VERIFY TOKEN ===")
        print(repr(e))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token invalido: {e}",
        )
