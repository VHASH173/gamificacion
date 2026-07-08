from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_uid
from ..services import ledger

router = APIRouter(prefix="/store", tags=["store"])

# Catalogo del lado del servidor (los precios NUNCA vienen del cliente)
CATALOG = {
    "spin_1": {"name": "1 Giro Extra", "price": 150, "type": "spins",
               "value": 1, "section": "Giros de Ruleta"},
    "spin_5": {"name": "5 Giros Extra", "price": 650, "type": "spins",
               "value": 5, "section": "Giros de Ruleta",
               "note": "Ahorra 100 monedas"},
    "gold_frame": {"name": "Marco Dorado", "price": 500, "type": "cosmetic",
                   "value": "gold_frame", "section": "Cosmeticos"},
    "founder_badge": {"name": "Insignia Fundador", "price": 800,
                      "type": "cosmetic", "value": "founder_badge",
                      "section": "Cosmeticos", "note": "Edicion limitada"},
}


class BuyBody(BaseModel):
    item_id: str


@router.get("/catalog")
def catalog():
    return {"items": [{"id": k, **v} for k, v in CATALOG.items()]}


@router.post("/buy")
def buy(body: BuyBody, uid: str = Depends(get_current_uid)):
    item = CATALOG.get(body.item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item no existe")

    res = ledger.buy_item(uid, body.item_id, item)
    if not res["ok"]:
        if res["reason"] == "insufficient":
            raise HTTPException(status_code=400, detail="Saldo insuficiente")
        if res["reason"] == "already_owned":
            raise HTTPException(status_code=400, detail="Ya tenes este item")
        raise HTTPException(status_code=400, detail="No se pudo comprar")

    return {"uid": uid, "coins": res["coins"], "item": item}