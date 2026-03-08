import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    # ---- Alpaca API ------------------------------------------------
    alpaca_api_key: str = os.getenv("ALPACA_API_KEY", "")
    alpaca_api_secret: str = os.getenv("ALPACA_API_SECRET", "")
    alpaca_base_url: str = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")
    alpaca_data_url: str = os.getenv("ALPACA_DATA_URL", "https://data.alpaca.markets")

    # ---- Scanner ---------------------------------------------------
    timeframe: str = os.getenv("TIMEFRAME", "1Min")
    max_candidates: int = int(os.getenv("MAX_CANDIDATES", "10"))
    min_price: float = float(os.getenv("MIN_PRICE", "25"))
    min_pct_change: float = float(os.getenv("MIN_PCT_CHANGE", "2.0"))
    max_pct_change: float = float(os.getenv("MAX_DAILY_PCT_CHANGE", "15.0"))
    min_volume: int = int(os.getenv("MIN_VOLUME", "1500000"))
    min_dollar_volume: int = int(os.getenv("MIN_DOLLAR_VOLUME", "20000000"))
    symbol_universe_size: int = int(os.getenv("SYMBOL_UNIVERSE_SIZE", "100"))
    max_spread_pct: float = float(os.getenv("MAX_SPREAD_PCT", "0.30"))  # percent (0.30 = 0.30%)

    # ---- Alpha model -----------------------------------------------
    min_probability: float = float(os.getenv("MIN_PROBABILITY", "0.65"))

    # ---- Feature gates (hard rejection thresholds) -----------------
    max_volatility_pct: float = float(os.getenv("MAX_VOLATILITY_PCT", "8.0"))
    max_vwap_stretch_pct: float = float(os.getenv("MAX_VWAP_STRETCH_PCT", "3.0"))

    # ---- Risk manager ----------------------------------------------
    max_risk_per_trade_pct: float = float(os.getenv("MAX_RISK_PER_TRADE_PCT", "0.25"))
    max_open_positions: int = int(os.getenv("MAX_OPEN_POSITIONS", "1"))
    daily_loss_limit_pct: float = float(os.getenv("DAILY_LOSS_LIMIT_PCT", "1.5"))
    max_position_pct: float = float(os.getenv("MAX_POSITION_PCT", "5.0"))
    max_notional_per_trade: float = float(os.getenv("MAX_NOTIONAL_PER_TRADE", "5000"))
    stop_loss_cooldown_seconds: int = int(os.getenv("STOP_LOSS_COOLDOWN_SECONDS", "300"))

    # ---- Trade exit -------------------------------------------------
    take_profit_pct: float = float(os.getenv("TAKE_PROFIT_PCT", "0.8"))
    stop_loss_pct: float = float(os.getenv("STOP_LOSS_PCT", "0.4"))
    max_holding_minutes: float = float(os.getenv("MAX_HOLDING_MINUTES", "10"))

    # ---- Bot loop ---------------------------------------------------
    scan_interval_seconds: int = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))
    trading_enabled: bool = os.getenv("TRADING_ENABLED", "true").lower() == "true"
    dry_run: bool = os.getenv("DRY_RUN", "false").lower() == "true"


settings = Settings()