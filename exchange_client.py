import time
import ccxt
import config


def create_gate_spot_client() -> ccxt.gate:
    params = {
        "enableRateLimit": True,
        "options": {"defaultType": "spot"},
        "timeout": 20000,
    }
    if not config.DRY_RUN:
        params["apiKey"] = config.GATE_API_KEY
        params["secret"] = config.GATE_SECRET_KEY
    return ccxt.gate(params)


def fetch_with_retry(fn, retries: int = 3, delay: float = 1.5):
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(delay * attempt)
    raise last_err