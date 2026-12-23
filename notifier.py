import os
from typing import Any
import requests
import config


class TelegramNotifier:
    """Sends alerts via Telegram Bot API without crashing the trading loop."""

    def __init__(
        self,
        token: str | None = None,
        chat_id: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.token = (
            token
            if token is not None
            else (getattr(config, "TELEGRAM_BOT_TOKEN", "") or os.getenv("TELEGRAM_BOT_TOKEN", ""))
        ).strip()
        self.chat_id = (
            chat_id
            if chat_id is not None
            else (getattr(config, "TELEGRAM_CHAT_ID", "") or os.getenv("TELEGRAM_CHAT_ID", ""))
        ).strip()
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send_message(self, text: str, parse_mode: str | None = None) -> bool:
        if not self.is_configured:
            return False

        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode

        try:
            resp = requests.post(url, json=payload, timeout=self.timeout)
            return resp.ok
        except Exception as exc:
            print(f"Telegram notify failed: {exc}", flush=True)
            return False


_default_notifier = TelegramNotifier()


def send_telegram_message(text: str, parse_mode: str | None = None) -> bool:
    return _default_notifier.send_message(text=text, parse_mode=parse_mode)