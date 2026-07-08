from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    firebase_cred_path: str = "serviceAccountKey.json"

    cpx_app_id: str = ""
    cpx_secure_hash: str = ""

    coins_per_usd: int = 1000
    min_withdraw_coins: int = 5000

    # Juegos
    trivia_secret: str = "cambiame-en-produccion"
    trivia_daily_limit: int = 15
    trivia_reward: int = 30
    coinflip_win_prob: float = 0.45  # < 0.5 = ventaja de la casa
    scratch_cooldown_hours: int = 24

    # Anuncios (rewarded)
    ads_reward_coins: int = 25
    ads_daily_limit: int = 20

    # Ruleta
    roulette_cooldown_hours: int = 24
    roulette_coin_cost: int = 20
    roulette_ad_daily_cap: int = 20

    # Anuncios recompensados
    ad_reward: int = 25
    ad_daily_limit: int = 10

    allowed_origins: str = "*"


settings = Settings()