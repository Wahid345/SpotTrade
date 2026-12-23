def compute_ema(values: list[float], period: int) -> float:
    if len(values) < period:
        return values[-1]
    k = 2 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return ema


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
    return 100.0 - (100.0 / (1.0 + rs))


def evaluate_market(ohlcv_15m: list, ohlcv_1h: list) -> dict:
    closed_1h = ohlcv_1h[:-1] if len(ohlcv_1h) > 25 else ohlcv_1h
    closes_1h = [c[4] for c in closed_1h]
    ema20_1h = compute_ema(closes_1h, 20)
    last_1h = closes_1h[-1]

    if last_1h > ema20_1h * 1.001:
        htf_trend = "BULLISH"
    elif last_1h < ema20_1h * 0.999:
        htf_trend = "BEARISH"
    else:
        htf_trend = "SIDEWAYS"

    closed_15m = ohlcv_15m[:-1] if len(ohlcv_15m) > 30 else ohlcv_15m
    closes_15m = [c[4] for c in closed_15m]
    ema9 = compute_ema(closes_15m, 9)
    ema21 = compute_ema(closes_15m, 21)
    rsi = compute_rsi(closes_15m, 14)

    last_close = closes_15m[-1]
    prev_close = closes_15m[-2] if len(closes_15m) >= 2 else last_close
    live_price = float(ohlcv_15m[-1][4])

    score = 35.0 if htf_trend == "BULLISH" else 0.0
    ema_aligned = ema9 > ema21
    above_ema9 = last_close > ema9
    bullish_candle = last_close > prev_close
    bouncing = last_close > prev_close and prev_close < closes_15m[-3] if len(closes_15m) >= 3 else False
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
    signal = "BUY" if (htf_trend == "BULLISH" and confidence >= 70.0) else "HOLD"

    return {
        "live_price": live_price,
        "htf_trend": htf_trend,
        "signal": signal,
        "confidence": confidence,
        "rsi": rsi,
    }