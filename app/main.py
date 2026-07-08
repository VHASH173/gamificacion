from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import ads, cpx, coins, games, roulette, store, users

app = FastAPI(title="Gamificacion API")

origins = ["*"] if settings.allowed_origins.strip() == "*" \
    else [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(users.router)
app.include_router(coins.router)
app.include_router(store.router)
app.include_router(games.router)
app.include_router(ads.router)
app.include_router(roulette.router)
app.include_router(ads.router)
app.include_router(roulette.router)
app.include_router(cpx.router)


@app.get("/health")
def health():
    return {"status": "ok"}