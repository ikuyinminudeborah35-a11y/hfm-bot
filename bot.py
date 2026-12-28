import os
import time
from datetime import datetime, timezone
import requests
import MetaTrader5 as mt5

# =========================================================
# CONFIG: 15-MINUTE MODE
# =========================================================
WORKER_BASE = "https://polished-mode-6878.vcmggwvrck-228.workers.dev"
SIGNAL_URL = f"{WORKER_BASE}/api/signal?symbol=EUR/USD&interval=15m&mt5Symbol=EURUSDc"

DEFAULT_SYMBOL = "EURUSDc"
LOTS = 0.01
MAGIC = 20261224


def clean_env(name: str) -> str:
    val = os.environ.get(name, "")
    return val.replace("\r", "").replace("\n", "").strip().strip('"').strip("'")


LOGIN = int(clean_env("HFM_LOGIN"))
PASSWORD = clean_env("HFM_PASSWORD")
SERVER = clean_env("HFM_SERVER")
TOKEN = clean_env("BOT_TOKEN")

HEADERS = {
    "x-bot-token": TOKEN,
    "Accept": "application/json",
}


def find_terminal_path():
    candidates = [
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
        r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\MetaTrader 5\terminal64.exe"),
        r"C:\MetaTrader 5\terminal64.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def init_mt5():
    path = find_terminal_path()
    print("MT5 path:", path)

    if not path:
        print("MT5 terminal64.exe not found")
        return False

    # Retry up to 3 times with a 2-minute timeout.
    # First-run setup on a fresh GitHub runner can take longer than 60s.
    for attempt in range(1, 4):
        print(f"MT5 initialize attempt {attempt}/3 (timeout 120s)...")
        ok = mt5.initialize(
            path=path,
            login=LOGIN,
            password=PASSWORD,
            server=SERVER,
            timeout=120000,
        )
        if ok:
            print("MT5 initialized successfully on attempt", attempt)
            return True

        print("MT5 initialize failed:", mt5.last_error())
        if attempt < 3:
            print("Waiting 60 seconds before retry...")
            time.sleep(60)

    return False


def main():
    print("Fetching 15m signal from Cloudflare...")
    r = requests.get(SIGNAL_URL, headers=HEADERS, timeout=25)
    print("HTTP status:", r.status_code)

    if r.status_code != 200:
        print("Worker error body:", r.text[:600])
        return

    data = r.json()

    if data.get("error"):
        print("Cloudflare error:", data)
        return

    signal = data.get("signal")
    stale = data.get("stale")
    sl = data.get("stopLoss")
    tp = data.get("takeProfit")
    symbol = data.get("mt5Symbol") or DEFAULT_SYMBOL

    print("Signal:", signal, "| Stale:", stale, "| Symbol:", symbol)
    print("Interval:", data.get("interval"), "| Trend:", data.get("trendInterval"))
    print("Price:", data.get("latestPrice"), "| SL:", sl, "| TP:", tp)
    print("Candle:", data.get("latestClosedCandle"))
    print("Age (min):", data.get("ageMinutes"))
    print("Reason:", data.get("reason"))

    if stale or signal not in ("BUY", "SELL"):
        print("No trade right now (WAIT or stale).")
        return

    if not init_mt5():
        return

    try:
        acc = mt5.account_info()
        if acc is None:
            if not mt5.login(LOGIN, password=PASSWORD, server=SERVER):
                print("MT5 login failed:", mt5.last_error())
                return
            acc = mt5.account_info()

        if acc:
            print(
                f"Logged in: #{acc.login} | Balance: {acc.balance} {acc.currency} "
                f"| Equity: {acc.equity} | Free margin: {acc.margin_free}"
            )

        if not mt5.symbol_select(symbol, True):
            print("Symbol select failed:", symbol, mt5.last_error())
            return

        positions = mt5.positions_get(symbol=symbol)
        if positions and len(positions) > 0:
            print(f"Position already open on {symbol} ({len(positions)}). Skipping.")
            return

        now = time.time()
        deals = mt5.history_deals_get(
            datetime.fromtimestamp(now - 840, tz=timezone.utc),
            datetime.fromtimestamp(now + 60, tz=timezone.utc),
        )
        for d in deals or []:
            if d.symbol == symbol and d.magic == MAGIC:
                print("Already traded in this 15m window. Skipping.")
                return

        tick = mt5.symbol_info_tick(symbol)
        info = mt5.symbol_info(symbol)
        if tick is None or info is None:
            print("No live tick or symbol info for", symbol)
            return

        digits = info.digits
        order_type = mt5.ORDER_TYPE_BUY if signal == "BUY" else mt5.ORDER_TYPE_SELL
        price = tick.ask if signal == "BUY" else tick.bid

        sl_price = round(float(sl), digits) if sl else 0.0
        tp_price = round(float(tp), digits) if tp else 0.0

        print(
            f"Placing {signal} {LOTS} {symbol} at {price} | "
            f"SL {sl_price} | TP {tp_price}"
        )

        last_result = None
        for filling in (
            mt5.ORDER_FILLING_IOC,
            mt5.ORDER_FILLING_FOK,
            mt5.ORDER_FILLING_RETURN,
        ):
            req = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": LOTS,
                "type": order_type,
                "price": price,
                "sl": sl_price,
                "tp": tp_price,
                "deviation": 30,
                "magic": MAGIC,
                "comment": "GH 15m",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": filling,
            }
            res = mt5.order_send(req)
            last_result = res
            print("Order result:", res)

            if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                print("TRADE SUCCESSFUL! Ticket:", res.order)
                return

            if res and res.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
                print("Broker rejected:", res.retcode, res.comment)
                return

        print("All filling modes failed:", last_result)
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
