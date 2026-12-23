import os
from dotenv import load_dotenv

load_dotenv()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


DRY_RUN = _env_bool("DRY_RUN", False)
SYMBOL = os.getenv("SYMBOL", "SOL/USDT").strip()
TIMEFRAME_15M = "15m"
TIMEFRAME_1H = "1h"

MIN_BUY_CONFIDENCE = float(os.getenv("MIN_BUY_CONFIDENCE", "70.0"))
SIMULATED_DRY_RUN_USDT = float(os.getenv("SIMULATED_DRY_RUN_USDT", "104.0"))
MAX_TOTAL_ALLOCATION_USDT = float(os.getenv("MAX_TOTAL_ALLOCATION_USDT", "50.0"))
MIN_COST_FALLBACK_USDT = float(os.getenv("MIN_COST_FALLBACK_USDT", "5.0"))

# Dynamic position sizing (50% initial, 25% DCA1, 25% DCA2)
USE_DYNAMIC_ALLOCATION = _env_bool("USE_DYNAMIC_ALLOCATION", True)
INITIAL_ALLOC_RATIO = float(os.getenv("INITIAL_ALLOC_RATIO", "0.50"))
DCA1_ALLOC_RATIO = float(os.getenv("DCA1_ALLOC_RATIO", "0.25"))
DCA2_ALLOC_RATIO = float(os.getenv("DCA2_ALLOC_RATIO", "0.25"))

DCA1_DROP_PCT = float(os.getenv("DCA1_DROP_PCT", "0.05"))        # -5%
DCA2_DROP_PCT = float(os.getenv("DCA2_DROP_PCT", "0.10"))        # -10%

TRAILING_START_PCT = float(os.getenv("TRAILING_START_PCT", "0.020"))  # +2.0%
TRAILING_DROP_PCT = float(os.getenv("TRAILING_DROP_PCT", "0.008"))    # 0.8% pullback
FIXED_TP_PCT = float(os.getenv("FIXED_TP_PCT", "0.025"))              # +2.5%

TAKER_FEE_PER_SIDE = float(os.getenv("TAKER_FEE_PER_SIDE", "0.002"))
ROUND_TRIP_FEE = TAKER_FEE_PER_SIDE * 2  # 0.40%

LOOP_INTERVAL_SEC = int(os.getenv("LOOP_INTERVAL_SEC", "30"))
STATE_FILE = "spot_bot_state.json"
HISTORY_FILE = "spot_profit_history.json"

GATE_API_KEY = os.getenv("GATE_API_KEY", "").strip()
GATE_SECRET_KEY = os.getenv("GATE_SECRET_KEY", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

# Hard guard: prevent accidental live run with missing keys
if not DRY_RUN and (not GATE_API_KEY or not GATE_SECRET_KEY):
    raise RuntimeError("DRY_RUN=False requires GATE_API_KEY and GATE_SECRET_KEY in Render Env / .env")