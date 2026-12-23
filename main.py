import os
import sys
import threading
import time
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


def run_bot():
    state = load_state() or default_state()
    exchange = create_exchange()
    symbol = getattr(config, "SYMBOL", "SOL/USDT")
    dry_run = bool(getattr(config, "DRY_RUN", True))
    interval = int(getattr(config, "LOOP_INTERVAL_SEC", 60))

    print(f"Bot loop started (symbol={symbol}, dry_run={dry_run})", flush=True)
    send_telegram_message(f"SpotTrade started on {symbol} (DRY_RUN={dry_run})")

    while True:
        try:
            price = get_ticker_price(exchange, symbol)
            available_usdt = get_available_usdt(exchange, state=state, dry_run=dry_run)
            signal_info = evaluate_signal(state, price)
            signal = signal_info.get("signal", "HOLD") if isinstance(signal_info, dict) else str(signal_info)

            print(
                f"HEARTBEAT symbol={symbol} price={price} avail_usdt={available_usdt:.2f} "
                f"in_pos={state.get('in_position')} signal={signal}",
                flush=True,
            )

            if signal in ("BUY", "DCA1", "DCA2") and available_usdt > 0:
                order_usdt = min(float(getattr(config, "ORDER_USDT", 10.0)), available_usdt)
                res = execute_buy(exchange, state, price, order_usdt, signal=signal, dry_run=dry_run)
                if res.get("executed"):
                    save_state(state)
            elif signal == "SELL" and state.get("in_position"):
                res = execute_sell(exchange, state, price, reason="SELL", dry_run=dry_run)
                if res.get("executed"):
                    save_state(state)
        except Exception as exc:
            print(f"LOOP ERROR: {exc}", flush=True)
            traceback.print_exc()

        time.sleep(interval)


if __name__ == "__main__":
    try:
        run_bot()
    except Exception as exc:
        print(f"FATAL run_bot error: {exc}", flush=True)
        traceback.print_exc()
        time.sleep(15)
        raise