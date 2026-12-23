import json
import os
import tempfile
from datetime import datetime, timezone


def default_state() -> dict:
    return {
        "in_position": False,
        "qty": 0.0,
        "avg_entry_price": 0.0,
        "total_spent_usdt": 0.0,
        "dca1_done": False,
        "dca2_done": False,
        "trailing_active": False,
        "highest_price": 0.0,
        "last_trade_ts": None,
    }


def load_json_file(path: str, fallback):
    if not os.path.exists(path):
        return fallback
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return fallback


def save_json_atomic(path: str, data) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=folder, prefix=".tmp_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def append_trade_history(path: str, record: dict) -> None:
    history = load_json_file(path, [])
    record["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
    history.append(record)
    save_json_atomic(path, history)