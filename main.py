import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer


def _get_port() -> int:
    raw = os.environ.get("PORT", "10000")
    try:
        return int(raw)
    except ValueError:
        return 10000


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        return


def _serve_health(port: int):
    try:
        server = HTTPServer(("0.0.0.0", port), HealthHandler)
        print(f"Health server listening on 0.0.0.0:{port}", flush=True)
        server.serve_forever()
    except Exception as exc:
        print(f"Health server failed on {port}: {exc}", flush=True)


def start_health_immediately() -> int:
    port = _get_port()
    thread = threading.Thread(target=_serve_health, args=(port,), daemon=True)
    thread.start()
    return port


# 1. Bind the port before any bot imports or config parsing
BOUND_PORT = start_health_immediately()
print(f"BOOT main.py (PORT={BOUND_PORT}, cwd={os.getcwd()})", flush=True)

# 2. Import bot modules and surface any startup error clearly
try:
    import config
    from exchange_client import create_exchange, get_available_usdt, get_ticker_price
    from notifier import send_telegram_message
    from state_manager import default_state, load_state, save_state
    from strategy import evaluate_signal, execute_buy, execute_sell
except (ImportError, AttributeError) as exc:
    print(f"STARTUP IMPORT ERROR: {exc}", flush=True)
    traceback.print_exc()
    sys.exit(1)