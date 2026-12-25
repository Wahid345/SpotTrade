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

def _self_ping_loop(url: str, interval_sec: int = 600):
    # সার্ভার পুরোপুরি চালু হওয়ার জন্য শুরুতে একটু অপেক্ষা
    time.sleep(30)
    while True:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                print(f"SELF-PING OK ({resp.status}) -> {url}", flush=True)
        except Exception as exc:
            print(f"SELF-PING FAILED -> {url}: {exc}", flush=True)
        time.sleep(interval_sec)


def start_self_ping():
    url = os.environ.get("SELF_PING_URL", "https://spottrade.onrender.com/health").strip()
    interval = int(os.environ.get("SELF_PING_INTERVAL_SEC", "600"))  # ১০ মিনিট (৬০০ সেকেন্ড)
    if url:
        thread = threading.Thread(target=_self_ping_loop, args=(url, interval), daemon=True)
        thread.start()
        print(f"Self-ping enabled every {interval}s -> {url}", flush=True)

        
# 1. Bind the port before any bot imports or config parsing
BOUND_PORT = start_health_immediately()
print(f"BOOT main.py (PORT={BOUND_PORT}, cwd={os.getcwd()})", flush=True)

# 2. Import bot modules and surface any startup error clearly
try:
    import config
    import exchange_client
    from exchange_client import create_exchange, get_available_usdt, get_ticker_price
    from notifier import send_telegram_message
    from state_manager import default_state, load_state, save_state
    from strategy import evaluate_signal, execute_buy, execute_sell, get_dynamic_order_usdt
except (ImportError, AttributeError) as exc:
    print(f"STARTUP IMPORT ERROR: {exc}", flush=True)
    traceback.print_exc()
    sys.exit(1)


def _notify_safe(message: str) -> None:
    try:
        send_telegram_message(message)
    except Exception as exc:
        print(f"TELEGRAM SEND FAILED: {exc}", flush=True)


def _fetch_ohlcv_safe(exchange, symbol: str, timeframe: str, limit: int = 60) -> list:
    for fn_name in ("fetch_ohlcv", "get_ohlcv"):
        fn = getattr(exchange_client, fn_name, None)
        if callable(fn):
            try:
                return fn(exchange, symbol, timeframe, limit) or []
            except Exception as exc:
                print(f"OHLCV ERROR ({fn_name} {timeframe}): {exc}", flush=True)
    if hasattr(exchange, "fetch_ohlcv"):
        try:
            return exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit) or []
        except Exception as exc:
            print(f"OHLCV ERROR (exchange {timeframe}): {exc}", flush=True)
    return []


def run_bot():
    state = load_state() or default_state()
    exchange = create_exchange()
    symbol = getattr(config, "SYMBOL", "SOL/USDT")
    dry_run = bool(getattr(config, "DRY_RUN", True))
    loop_interval = int(getattr(config, "LOOP_INTERVAL_SEC", 30))
    pos_interval = int(getattr(config, "POSITION_CHECK_INTERVAL_SEC", 5))
    tf_15m = getattr(config, "TIMEFRAME_15M", "15m")
    tf_1h = getattr(config, "TIMEFRAME_1H", "1h")

    last_full_check = 0.0
    ohlcv_15m, ohlcv_1h = [], []
    available_usdt = 0.0

    print(f"Bot loop started (symbol={symbol}, dry_run={dry_run})", flush=True)
    _notify_safe(f"SpotTrade started on {symbol} (DRY_RUN={dry_run})")

    while True:
        try:
            now = time.time()
            in_pos = bool(state.get("in_position", False))
            price = get_ticker_price(exchange, symbol)

            if (now - last_full_check >= loop_interval) or not in_pos:
                available_usdt = get_available_usdt(exchange, state=state, dry_run=dry_run)
                ohlcv_15m = _fetch_ohlcv_safe(exchange, symbol, tf_15m, limit=60)
                ohlcv_1h = _fetch_ohlcv_safe(exchange, symbol, tf_1h, limit=60)
                last_full_check = now

            signal_info = evaluate_signal(state, price, ohlcv_15m=ohlcv_15m, ohlcv_1h=ohlcv_1h)
            signal = signal_info.get("signal", "HOLD") if isinstance(signal_info, dict) else str(signal_info)
            htf = signal_info.get("htf_trend", "?") if isinstance(signal_info, dict) else "?"
            conf = signal_info.get("confidence", "?") if isinstance(signal_info, dict) else "?"
            rsi = signal_info.get("rsi", "?") if isinstance(signal_info, dict) else "?"

            print(
                f"HEARTBEAT symbol={symbol} price={price} avail_usdt={available_usdt:.2f} "
                f"in_pos={state.get('in_position')} signal={signal} htf={htf} conf={conf} rsi={rsi}",
                flush=True,
            )

            can_buy = (signal == "BUY" and not state.get("in_position")) or (
                signal in ("DCA1", "DCA2") and bool(state.get("in_position"))
            )
            if can_buy and available_usdt > 0:
                if getattr(config, "USE_DYNAMIC_ALLOCATION", True):
                    order_usdt = get_dynamic_order_usdt(config, state, available_usdt, signal)
                else:
                    order_usdt = min(float(getattr(config, "ORDER_USDT", 15.0)), available_usdt)

                if order_usdt > 0:
                    res = execute_buy(exchange, state, price, order_usdt, signal=signal, dry_run=dry_run)
                    if res.get("executed"):
                        save_state(state)
                        available_usdt = get_available_usdt(exchange, state=state, dry_run=dry_run)
                        _notify_safe(
                            f"BUY ({signal}) {symbol}: qty={res.get('qty'):.4f}, usdt={res.get('usdt'):.2f}, dry_run={dry_run}"
                        )
            elif signal == "SELL" and state.get("in_position"):
                res = execute_sell(exchange, state, price, reason="SELL", dry_run=dry_run)
                if res.get("executed"):
                    save_state(state)
                    available_usdt = get_available_usdt(exchange, state=state, dry_run=dry_run)
                    _notify_safe(
                        f"SELL {symbol}: qty={res.get('qty'):.4f}, proceeds={res.get('usdt'):.2f}, dry_run={dry_run}"
                    )
        except Exception as exc:
            print(f"LOOP ERROR: {exc}", flush=True)
            traceback.print_exc()

        sleep_sec = pos_interval if state.get("in_position") else loop_interval
        time.sleep(sleep_sec)


if __name__ == "__main__":
    try:
        run_bot()
    except Exception as exc:
        print(f"FATAL run_bot error: {exc}", flush=True)
        traceback.print_exc()
        time.sleep(15)
        raise