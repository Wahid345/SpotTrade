import copy
import json
import os
import tempfile
from datetime import datetime, timezone
import config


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
        return copy.deepcopy(fallback)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return copy.deepcopy(fallback)


def save_json_atomic(path: str, data) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=folder, prefix=".tmp_")
    replaced = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, path)
        replaced = True
    finally:
        if not replaced and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def append_trade_history(path: str, record: dict) -> None:
    history = load_json_file(path, [])
    if not isinstance(history, list):
        history = []
    entry = dict(record)
    entry["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
    history.append(entry)
    save_json_atomic(path, history)


def _resolve_state_path(path: str | None = None) -> str:
    if path:
        return path
    return getattr(config, "STATE_FILE", "spot_bot_state.json")


def load_state(path: str | None = None) -> dict:
    state_path = _resolve_state_path(path)
    base = default_state()
    loaded = load_json_file(state_path, base)
    if not isinstance(loaded, dict):
        return base
    merged = copy.deepcopy(base)
    for key in base:
        if key in loaded and loaded[key] is not None:
            merged[key] = loaded[key]
    return merged


def save_state(state: dict, path: str | None = None) -> None:
    state_path = _resolve_state_path(path)
    payload = copy.deepcopy(default_state())
    if isinstance(state, dict):
        payload.update(state)
    save_json_atomic(state_path, payload)