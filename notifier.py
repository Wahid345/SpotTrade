import time
import requests
import config


def send_alert(message: str, retries: int = 2) -> bool:
    token = (getattr(config, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    chat_id = (getattr(config, "TELEGRAM_CHAT_ID", "") or "").strip()
    if not token or not chat_id:
        print("[TG WARN] Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": message}

    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, json=payload, timeout=(5, 20))
            if resp.status_code == 200:
                data = resp.json()
                if data.get("ok"):
                    return True
                print(f"[TG WARN] API not ok: {data}")
                return False

            print(f"[TG WARN] HTTP {resp.status_code}: {resp.text[:200]}")
            if resp.status_code in (400, 401, 403, 404):
                return False
        except requests.RequestException as exc:
            print(f"[TG WARN] Attempt {attempt + 1}/{retries + 1} failed: {exc}")

        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))

    return False