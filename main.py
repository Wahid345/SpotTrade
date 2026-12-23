import time
from datetime import datetime
import config
from exchange_client import create_gate_spot_client, fetch_with_retry
from notifier import send_alert
from state_manager import append_trade_history, default_state, load_json_file, save_json_atomic
from strategy import evaluate_market


def get_min_cost_usdt(exchange) -> float:
    fallback = float(getattr(config, "MIN_COST_FALLBACK_USDT", 5.0))
    try:
        markets = getattr(exchange, "markets", None) or {}
        market = markets.get(config.SYMBOL)
        if not market:
            exchange.load_markets()
            market = exchange.markets.get(config.SYMBOL)
        cost_min = (((market or {}).get("limits") or {}).get("cost") or {}).get("min")
        val = float(cost_min)
        if val > 0:
            return val
    except Exception:
        pass
    return fallback


def validate_buy(exchange, state: dict, spend_usdt: float) -> tuple[bool, str]:
    ratio_sum = config.INITIAL_ALLOC_RATIO + config.DCA1_ALLOC_RATIO + config.DCA2_ALLOC_RATIO
    if abs(ratio_sum - 1.0) > 1e-6:
        return False, f"DCA ratio sum != 1.0 ({ratio_sum:.2f})"

    max_cap = float(getattr(config, "MAX_TOTAL_ALLOCATION_USDT", config.SIMULATED_DRY_RUN_USDT))
    spent = float(state.get("total_spent_usdt", 0.0))
    remaining_cap = max(0.0, max_cap - spent)

    min_cost = get_min_cost_usdt(exchange)
    effective_min = min_cost * (1.0 + config.TAKER_FEE_PER_SIDE)

    if spend_usdt < effective_min:
        return False, f"spend={spend_usdt:.2f} < min_cost+fee={effective_min:.2f}"
    if remaining_cap < effective_min:
        return False, f"remaining_cap={remaining_cap:.2f} < min_cost+fee={effective_min:.2f}"
    if spend_usdt > remaining_cap + 1e-9:
        return False, f"spend={spend_usdt:.2f} > remaining_cap={remaining_cap:.2f}"
    return True, "OK"


def get_available_usdt(exchange, state: dict) -> float:
    max_cap = float(getattr(config, "MAX_TOTAL_ALLOCATION_USDT", config.SIMULATED_DRY_RUN_USDT))
    spent = float(state.get("total_spent_usdt", 0.0))
    remaining_cap = max(0.0, round(max_cap - spent, 2))
    if config.DRY_RUN:
        return remaining_cap
    bal = fetch_with_retry(lambda: exchange.fetch_balance())
    free_usdt = float((bal.get("free") or {}).get("USDT", 0.0) or 0.0)
    return min(free_usdt, remaining_cap)


def execute_buy(exchange, state: dict, price: float, spend_usdt: float, tag: str) -> bool:
    ok, reason = validate_buy(exchange, state, spend_usdt)
    if not ok:
        print(f"[SKIP {tag}] {reason}")
        return False

    fee_usdt = spend_usdt * config.TAKER_FEE_PER_SIDE
    net_usdt = spend_usdt - fee_usdt

    if config.DRY_RUN:
        qty = net_usdt / price
        actual_spent = spend_usdt
    else:
        amount_to_buy = float(exchange.amount_to_precision(config.SYMBOL, spend_usdt / price))
        order = fetch_with_retry(
            lambda: exchange.create_market_buy_order(config.SYMBOL, amount_to_buy)
        )
        qty = float(order.get("filled") or amount_to_buy or 0.0)
        actual_spent = float(order.get("cost") or spend_usdt)
        if qty <= 0:
            qty = net_usdt / price

    old_qty = float(state.get("qty", 0.0))
    old_spent = float(state.get("total_spent_usdt", 0.0))
    new_qty = old_qty + qty
    new_spent = old_spent + actual_spent

    state["in_position"] = True
    state["qty"] = new_qty
    state["total_spent_usdt"] = new_spent
    state["avg_entry_price"] = new_spent / new_qty if new_qty > 0 else price
    state["highest_price"] = max(float(state.get("highest_price", 0.0)), price)
    save_json_atomic(config.STATE_FILE, state)

    msg = (
        f"[{tag}] BUY {config.SYMBOL} qty={qty:.4f} @ {price:.4f} "
        f"(spent={actual_spent:.2f} USDT, cap_used={new_spent:.2f}/{config.MAX_TOTAL_ALLOCATION_USDT:.2f}, DRY_RUN={config.DRY_RUN})"
    )
    print(msg)
    send_alert(msg)
    return True


def execute_sell(exchange, state: dict, price: float, reason: str) -> None:
    qty = float(state.get("qty", 0.0))
    spent = float(state.get("total_spent_usdt", 0.0))
    if qty <= 0:
        return

    if config.DRY_RUN:
        gross_usdt = qty * price
        fee_usdt = gross_usdt * config.TAKER_FEE_PER_SIDE
        net_usdt = gross_usdt - fee_usdt
    else:
        sell_qty = float(exchange.amount_to_precision(config.SYMBOL, qty))
        order = fetch_with_retry(
            lambda: exchange.create_market_sell_order(config.SYMBOL, sell_qty)
        )
        gross_usdt = float(order.get("cost") or (sell_qty * price))
        fee_usdt = gross_usdt * config.TAKER_FEE_PER_SIDE
        net_usdt = gross_usdt - fee_usdt

    pnl_usdt = net_usdt - spent
    append_trade_history(
        config.HISTORY_FILE,
        {
            "symbol": config.SYMBOL,
            "reason": reason,
            "qty": qty,
            "avg_entry": state.get("avg_entry_price", 0.0),
            "exit_price": price,
            "spent_usdt": spent,
            "net_return_usdt": net_usdt,
            "pnl_usdt": pnl_usdt,
            "dry_run": config.DRY_RUN,
        },
    )

    msg = f"[SELL:{reason}] {config.SYMBOL} @ {price:.4f} | Net PnL: {pnl_usdt:+.2f} USDT"
    print(msg)
    send_alert(msg)

    fresh = default_state()
    state.clear()
    state.update(fresh)
    save_json_atomic(config.STATE_FILE, state)


def run_loop() -> None:
    exchange = create_gate_spot_client()
    if not config.DRY_RUN:
        exchange.load_markets()

    state = load_json_file(config.STATE_FILE, default_state())
    max_cap = float(getattr(config, "MAX_TOTAL_ALLOCATION_USDT", config.SIMULATED_DRY_RUN_USDT))
    print(
        f"Starting Gate.io {config.SYMBOL} SpotTradeBot "
        f"(DRY_RUN={config.DRY_RUN}, Cap={max_cap:.2f} USDT, Fee={config.TAKER_FEE_PER_SIDE*100:.1f}%/side)..."
    )

    while True:
        try:
            ohlcv_15m = fetch_with_retry(
                lambda: exchange.fetch_ohlcv(config.SYMBOL, config.TIMEFRAME_15M, limit=80)
            )
            ohlcv_1h = fetch_with_retry(
                lambda: exchange.fetch_ohlcv(config.SYMBOL, config.TIMEFRAME_1H, limit=60)
            )
            ev = evaluate_market(ohlcv_15m, ohlcv_1h)
            price = ev["live_price"]
            avail_usdt = get_available_usdt(exchange, state)

            if state["in_position"] and state["qty"] > 0:
                avg_entry = state["avg_entry_price"]
                change_pct = (price - avg_entry) / avg_entry if avg_entry > 0 else 0.0

                if (not state.get("dca1_done")) and change_pct <= -config.DCA1_DROP_PCT:
                    if execute_buy(exchange, state, price, max_cap * config.DCA1_ALLOC_RATIO, "DCA1"):
                        state["dca1_done"] = True
                        save_json_atomic(config.STATE_FILE, state)

                elif (not state.get("dca2_done")) and change_pct <= -config.DCA2_DROP_PCT:
                    if execute_buy(exchange, state, price, max_cap * config.DCA2_ALLOC_RATIO, "DCA2"):
                        state["dca2_done"] = True
                        save_json_atomic(config.STATE_FILE, state)

                state["highest_price"] = max(float(state.get("highest_price", price)), price)
                if change_pct >= config.TRAILING_START_PCT:
                    state["trailing_active"] = True

                min_net_profit_pct = config.ROUND_TRIP_FEE + 0.003
                if state.get("trailing_active"):
                    drawdown_from_peak = (state["highest_price"] - price) / state["highest_price"]
                    if drawdown_from_peak >= config.TRAILING_DROP_PCT and change_pct >= min_net_profit_pct:
                        execute_sell(exchange, state, price, "TRAILING_TP")
                elif change_pct >= config.FIXED_TP_PCT and change_pct >= min_net_profit_pct:
                    execute_sell(exchange, state, price, "FIXED_TP")

                save_json_atomic(config.STATE_FILE, state)

            elif ev["signal"] == "BUY" and ev["confidence"] >= config.MIN_BUY_CONFIDENCE:
                spend = max_cap * config.INITIAL_ALLOC_RATIO
                if avail_usdt >= spend:
                    execute_buy(exchange, state, price, spend, "ENTRY")

            now_str = datetime.now().strftime("%H:%M:%S")
            print(
                f"[{now_str}] {config.SYMBOL} Price: {price:.4f} | "
                f"1h Trend: {ev['htf_trend']} | "
                f"15m Signal: {ev['signal']} ({ev['confidence']:.1f}%) | "
                f"InPos: {state['in_position']} | CapLeft: {avail_usdt:.2f}"
            )
        except Exception as exc:
            print(f"[LOOP ERROR] {exc}")

        time.sleep(config.LOOP_INTERVAL_SEC)


if __name__ == "__main__":
    run_loop()