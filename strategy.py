from datetime import datetime, timezone
import config


def compute_ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    if len(values) < period:
        return float(values[-1])
    k = 2 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return float(ema)


def compute_rsi(values: list[float], period: int = 14) -> float:
    if len(values) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(values)):
        diff = values[i] - values[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def get_dynamic_order_usdt(config_mod, state: dict, live_usdt: float, signal: str) -> float:
    max_cap = float(getattr(config_mod, "MAX_TOTAL_ALLOCATION_USDT", live_usdt))
    pool = float(state.get("budget_pool_usdt") or 0.0)

    if not state.get("in_position") or pool <= 0:
        pool = max(0.0, min(float(live_usdt), max_cap))
        state["budget_pool_usdt"] = pool

    ratios = {
        "BUY": float(getattr(config_mod, "INITIAL_ALLOC_RATIO", 0.50)),
        "DCA1": float(getattr(config_mod, "DCA1_ALLOC_RATIO", 0.25)),
        "DCA2": float(getattr(config_mod, "DCA2_ALLOC_RATIO", 0.25)),
    }
    ratio = ratios.get(signal, 0.0)
    if ratio <= 0:
        return 0.0

    spent = float(state.get("total_spent_usdt", 0.0) or 0.0)
    remaining_cap = max(0.0, pool - spent)
    target = pool * ratio
    order_usdt = min(target, remaining_cap, float(live_usdt))

    min_cost = float(getattr(config_mod, "MIN_COST_FALLBACK_USDT", 5.0))
    return round(order_usdt, 2) if order_usdt >= min_cost else 0.0


def evaluate_market(ohlcv_15m: list, ohlcv_1h: list) -> dict:
    if not ohlcv_15m or not ohlcv_1h:
        fallback_price = float(ohlcv_15m[-1][4]) if ohlcv_15m else 0.0
        return {
            "live_price": fallback_price,
            "htf_trend": "SIDEWAYS",
            "signal": "HOLD",
            "confidence": 0.0,
            "rsi": 50.0,
        }

    closed_1h = ohlcv_1h[:-1] if len(ohlcv_1h) > 25 else ohlcv_1h
    closes_1h = [float(c[4]) for c in closed_1h if len(c) > 4]
    ema20_1h = compute_ema(closes_1h, 20)
    last_1h = closes_1h[-1] if closes_1h else 0.0

    if last_1h > ema20_1h * 1.001:
        htf_trend = "BULLISH"
    elif last_1h < ema20_1h * 0.999:
        htf_trend = "BEARISH"
    else:
        htf_trend = "SIDEWAYS"

    closed_15m = ohlcv_15m[:-1] if len(ohlcv_15m) > 30 else ohlcv_15m
    closes_15m = [float(c[4]) for c in closed_15m if len(c) > 4]
    ema9 = compute_ema(closes_15m, 9)
    ema21 = compute_ema(closes_15m, 21)
    rsi = compute_rsi(closes_15m, 14)

    last_close = closes_15m[-1] if closes_15m else 0.0
    prev_close = closes_15m[-2] if len(closes_15m) >= 2 else last_close
    live_price = float(ohlcv_15m[-1][4])

    score = 35.0 if htf_trend == "BULLISH" else 0.0
    ema_aligned = ema9 > ema21
    above_ema9 = last_close > ema9
    bullish_candle = last_close > prev_close
    bouncing = (last_close > prev_close and prev_close < closes_15m[-3]) if len(closes_15m) >= 3 else False
    not_overbought = rsi < 72.0

    if ema_aligned:
        score += 15.0
    if above_ema9:
        score += 15.0
    if bullish_candle:
        score += 10.0
    if bouncing:
        score += 15.0
    if not_overbought:
        score += 10.0

    confidence = min(score, 100.0)
    min_conf = float(getattr(config, "MIN_BUY_CONFIDENCE", 70.0))
    signal = "BUY" if (htf_trend == "BULLISH" and confidence >= min_conf) else "HOLD"

    return {
        "live_price": live_price,
        "htf_trend": htf_trend,
        "signal": signal,
        "confidence": confidence,
        "rsi": rsi,
    }


def evaluate_signal(
    state: dict,
    price: float,
    ohlcv_15m: list | None = None,
    ohlcv_1h: list | None = None,
) -> dict:
    info = evaluate_market(ohlcv_15m or [], ohlcv_1h or [])
    live_price = float(price or info["live_price"] or 0.0)
    info["live_price"] = live_price

    in_pos = bool(state.get("in_position", False))
    avg_entry = float(state.get("avg_entry_price", 0.0) or 0.0)
    highest = float(state.get("highest_price", live_price) or live_price)

    if in_pos:
        # পজিশন থাকলে নতুন BUY কখনোই পাস হবে না
        info["signal"] = "HOLD"

        if live_price > highest:
            state["highest_price"] = live_price
            highest = live_price

        trail_start = float(getattr(config, "TRAILING_START_PCT", 0.020))
        trail_drop = float(getattr(config, "TRAILING_DROP_PCT", 0.008))
        fixed_tp = float(getattr(config, "FIXED_TP_PCT", 0.025))

        # 1. Trailing activation
        if avg_entry > 0 and not state.get("trailing_active"):
            if live_price >= avg_entry * (1 + trail_start):
                state["trailing_active"] = True

        # 2. Sell conditions: Trailing pullback or Fixed TP
        if state.get("trailing_active") and highest > 0 and live_price <= highest * (1 - trail_drop):
            info["signal"] = "SELL"
        elif avg_entry > 0 and live_price >= avg_entry * (1 + fixed_tp):
            info["signal"] = "SELL"
        # 3. DCA conditions
        elif avg_entry > 0:
            dca1_drop = float(getattr(config, "DCA1_DROP_PCT", 0.05))
            dca2_drop = float(getattr(config, "DCA2_DROP_PCT", 0.10))
            if not state.get("dca1_done") and live_price <= avg_entry * (1 - dca1_drop):
                info["signal"] = "DCA1"
            elif not state.get("dca2_done") and live_price <= avg_entry * (1 - dca2_drop):
                info["signal"] = "DCA2"

    return info

def execute_buy(
    exchange,
    state: dict,
    price: float,
    usdt_amount: float,
    signal: str = "BUY",
    dry_run: bool | None = None,
) -> dict:
    effective_dry_run = config.DRY_RUN if dry_run is None else dry_run
    usdt_amount = max(0.0, float(usdt_amount))
    price = float(price)
    if usdt_amount <= 0 or price <= 0:
        return {"executed": False, "reason": "invalid_amount_or_price"}

    qty = usdt_amount / price
    if not effective_dry_run:
        symbol = getattr(config, "SYMBOL", "SOL/USDT")
        if hasattr(exchange, "create_market_buy"):
            order = exchange.create_market_buy(symbol, usdt_amount)
        else:
            order = exchange.create_market_buy_order_with_cost(symbol, usdt_amount)
        filled_qty = float(order.get("filled") or order.get("amount") or qty)
        cost = float(order.get("cost") or usdt_amount)
        qty = filled_qty if filled_qty > 0 else qty
        usdt_amount = cost if cost > 0 else usdt_amount

    prev_qty = float(state.get("qty", 0.0) or 0.0)
    prev_spent = float(state.get("total_spent_usdt", 0.0) or 0.0)
    new_qty = prev_qty + qty
    new_spent = prev_spent + usdt_amount

    state["in_position"] = True
    state["qty"] = new_qty
    state["total_spent_usdt"] = new_spent
    state["avg_entry_price"] = (new_spent / new_qty) if new_qty > 0 else price
    state["highest_price"] = max(float(state.get("highest_price", 0.0) or 0.0), price)
    state["last_trade_ts"] = datetime.now(timezone.utc).isoformat()

    if signal == "DCA1":
        state["dca1_done"] = True
    elif signal == "DCA2":
        state["dca2_done"] = True

    return {"executed": True, "side": "BUY", "signal": signal, "qty": qty, "usdt": usdt_amount}


def execute_sell(
    exchange,
    state: dict,
    price: float,
    reason: str = "SELL",
    dry_run: bool | None = None,
) -> dict:
    effective_dry_run = config.DRY_RUN if dry_run is None else dry_run
    qty = float(state.get("qty", 0.0) or 0.0)
    if not state.get("in_position") or qty <= 0:
        return {"executed": False, "reason": "no_position"}

    if not effective_dry_run:
        symbol = getattr(config, "SYMBOL", "SOL/USDT")
        if hasattr(exchange, "create_market_sell"):
            exchange.create_market_sell(symbol, qty)
        else:
            exchange.create_market_sell_order(symbol, qty)

    proceeds = qty * float(price)
    state["in_position"] = False
    state["qty"] = 0.0
    state["avg_entry_price"] = 0.0
    state["total_spent_usdt"] = 0.0
    state["budget_pool_usdt"] = 0.0
    state["dca1_done"] = False
    state["dca2_done"] = False
    state["trailing_active"] = False
    state["highest_price"] = 0.0
    state["last_trade_ts"] = datetime.now(timezone.utc).isoformat()

    return {"executed": True, "side": "SELL", "reason": reason, "qty": qty, "usdt": proceeds}