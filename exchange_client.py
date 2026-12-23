import time
from typing import Any, Callable, TypeVar
import ccxt
import config

T = TypeVar("T")


def fetch_with_retry(
    fn: Callable[[], T],
    retries: int = 3,
    delay: float = 1.5,
) -> T:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(delay * attempt)
    assert last_err is not None
    raise last_err


class GateSpotClient:
    """Wrapper around ccxt.gate configured for Gate.io spot trading."""

    def __init__(self, dry_run: bool | None = None) -> None:
        self.dry_run = config.DRY_RUN if dry_run is None else bool(dry_run)
        self.api_key = getattr(config, "GATE_API_KEY", "") or ""
        self.secret_key = getattr(config, "GATE_SECRET_KEY", "") or ""
        self.client = self._build_client()
        self._markets_loaded = False

    def _build_client(self) -> ccxt.gate:
        params: dict[str, Any] = {
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
            "timeout": 20000,
        }
        if not self.dry_run:
            if not self.api_key or not self.secret_key:
                raise RuntimeError(
                    "GATE_API_KEY and GATE_SECRET_KEY are required when DRY_RUN is False."
                )
            params["apiKey"] = self.api_key
            params["secret"] = self.secret_key
        return ccxt.gate(params)

    def ensure_markets(self, reload: bool = False) -> dict[str, Any]:
        if reload or not self._markets_loaded:
            markets = fetch_with_retry(lambda: self.client.load_markets(reload=reload))
            self._markets_loaded = True
            return markets
        return self.client.markets

    def load_markets(self, reload: bool = False) -> dict[str, Any]:
        return self.ensure_markets(reload=reload)

    def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int = 60) -> list:
        self.ensure_markets()
        return fetch_with_retry(
            lambda: self.client.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
        )

    def get_ticker_price(self, symbol: str) -> float:
        self.ensure_markets()
        ticker = fetch_with_retry(lambda: self.client.fetch_ticker(symbol))
        last = ticker.get("last") if ticker else None
        if last is None:
            raise RuntimeError(f"Could not read last price for {symbol}")
        return float(last)

    def fetch_balance(self) -> dict[str, Any]:
        return fetch_with_retry(lambda: self.client.fetch_balance())

    def get_free_balance(self, asset: str = "USDT") -> float:
        balance = self.fetch_balance()
        asset_info = balance.get(asset)
        if isinstance(asset_info, dict) and asset_info.get("free") is not None:
            return float(asset_info["free"])
        free_map = balance.get("free")
        if isinstance(free_map, dict) and free_map.get(asset) is not None:
            return float(free_map[asset])
        return 0.0

    def get_available_usdt(
        self,
        state: dict[str, Any] | None = None,
        dry_run: bool | None = None,
    ) -> float:
        effective_dry_run = self.dry_run if dry_run is None else bool(dry_run)
        cap = float(getattr(config, "MAX_TOTAL_ALLOCATION_USDT", 100.0))
        spent = float((state or {}).get("total_spent_usdt", 0.0) or 0.0)
        remaining_cap = max(0.0, cap - spent)

        if effective_dry_run or not self.api_key:
            return remaining_cap

        free_usdt = self.get_free_balance("USDT")
        return min(remaining_cap, free_usdt)

    def create_market_buy(
        self,
        symbol: str,
        usdt_amount: float,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry_run = self.dry_run if dry_run is None else bool(dry_run)
        amount = float(usdt_amount)
        if effective_dry_run:
            return {
                "id": "dry-run-buy",
                "symbol": symbol,
                "side": "buy",
                "cost": amount,
                "status": "dry_run",
            }
        self.ensure_markets()
        if hasattr(self.client, "create_market_buy_order_with_cost"):
            return fetch_with_retry(
                lambda: self.client.create_market_buy_order_with_cost(symbol, amount)
            )
        return fetch_with_retry(
            lambda: self.client.create_order(
                symbol, "market", "buy", amount, None, {"createMarketBuyRequiresPrice": False}
            )
        )

    def create_market_sell(
        self,
        symbol: str,
        base_amount: float,
        dry_run: bool | None = None,
    ) -> dict[str, Any]:
        effective_dry_run = self.dry_run if dry_run is None else bool(dry_run)
        qty = float(base_amount)
        if effective_dry_run:
            return {
                "id": "dry-run-sell",
                "symbol": symbol,
                "side": "sell",
                "amount": qty,
                "status": "dry_run",
            }
        self.ensure_markets()
        qty_str = self.client.amount_to_precision(symbol, qty)
        return fetch_with_retry(
            lambda: self.client.create_market_sell_order(symbol, float(qty_str))
        )


def create_gate_spot_client(dry_run: bool | None = None) -> ccxt.gate:
    return GateSpotClient(dry_run=dry_run).client


def create_exchange(dry_run: bool | None = None) -> GateSpotClient:
    return GateSpotClient(dry_run=dry_run)


def fetch_ohlcv(
    exchange: GateSpotClient | ccxt.gate,
    symbol: str,
    timeframe: str = "15m",
    limit: int = 60,
) -> list:
    if isinstance(exchange, GateSpotClient):
        return exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    return fetch_with_retry(
        lambda: exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    )


def get_ticker_price(exchange: GateSpotClient | ccxt.gate, symbol: str) -> float:
    if isinstance(exchange, GateSpotClient):
        return exchange.get_ticker_price(symbol)
    ticker = fetch_with_retry(lambda: exchange.fetch_ticker(symbol))
    last = ticker.get("last") if ticker else None
    if last is None:
        raise RuntimeError(f"Could not read last price for {symbol}")
    return float(last)


def get_available_usdt(
    exchange: GateSpotClient | ccxt.gate,
    state: dict[str, Any] | None = None,
    dry_run: bool | None = None,
) -> float:
    if isinstance(exchange, GateSpotClient):
        return exchange.get_available_usdt(state=state, dry_run=dry_run)

    effective_dry_run = config.DRY_RUN if dry_run is None else bool(dry_run)
    cap = float(getattr(config, "MAX_TOTAL_ALLOCATION_USDT", 100.0))
    spent = float((state or {}).get("total_spent_usdt", 0.0) or 0.0)
    remaining_cap = max(0.0, cap - spent)

    if effective_dry_run or not getattr(config, "GATE_API_KEY", ""):
        return remaining_cap

    balance = fetch_with_retry(lambda: exchange.fetch_balance())
    usdt_info = balance.get("USDT") or {}
    free_usdt = float(usdt_info.get("free", 0.0) or 0.0)
    return min(remaining_cap, free_usdt)