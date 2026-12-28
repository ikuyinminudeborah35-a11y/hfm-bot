import os
import time
from datetime import datetime, timezone, timedelta
import requests
import MetaTrader5 as mt5

WORKER_URL = (
    "https://polished-mode-6878.vcmggwvrck-228.workers.dev/api/signal"
    "?symbol=EUR/USD&interval=1h&mt5Symbol=EURUSDc"
)
SYMBOL = "EURUSDc"
LOTS = 0.01
MAGIC = 20261224

LOGIN = int(os.environ["HFM_LOGIN"])
PASSWORD = os.environ["HFM_PASSWORD"]
SERVER = os.environ["HFM_SERVER"]
TOKEN = os.environ["BOT_TOKEN"]

def main():
    # 1. Ask Cloudflare bot for signal
    r = requests.get(WORKER_URL, headers={"x-bot-token": TOKEN}, timeout=25)
    r.raise_for_status()
    data = r.json()

    signal = data.get("signal")
    stale = data.get("stale")
    sl = data.get("stopLoss")
    tp = data.get("takeProfit")

    print("Signal:", signal, "| Stale:", stale, "| SL:", sl, "| TP:", tp)

    if stale or signal not in ("BUY", "SELL"):
        print("No trade right now.")
        return

    # 2. Open MT5 and login to HFM
    path = r"C:\Program Files\MetaTrader 5\terminal64.exe"
    if not mt5.initialize(path):
        print("MT5 start failed:", mt5.last_error())
        return

    if not mt5.login(LOGIN, password=PASSWORD, server=SERVER):
        print("MT5 login failed:", mt5.last_error())
        mt5.shutdown()
        return

    mt5.symbol_select(SYMBOL, True)

    # 3. Do not stack trades
    positions = mt5.positions_get(symbol=SYMBOL)
    if positions and len(positions) > 0:
        print("Position already open. Skipping.")
        mt5.shutdown()
        return

    # 4. Do not trade twice in the same hour
    now = time.time()
    deals = mt5.history_deals_get(
        datetime.fromtimestamp(now - 3600, tz=timezone.utc),
        datetime.fromtimestamp(now + 60, tz=timezone.utc),
    )
    for d in deals or []:
        if d.symbol == SYMBOL and d.magic == MAGIC:
            print("Already traded in the last hour. Skipping.")
            mt5.shutdown()
            return

    # 5. Place order
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        print("No live price for", SYMBOL)
        mt5.shutdown()
        return

    order_type = mt5.ORDER_TYPE_BUY if signal == "BUY" else mt5.ORDER_TYPE_SELL
    price = tick.ask if signal == "BUY" else tick.bid

    for filling in (
        mt5.ORDER_FILLING_IOC,
        mt5.ORDER_FILLING_FOK,
        mt5.ORDER_FILLING_RETURN,
    ):
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": SYMBOL,
            "volume": LOTS,
            "type": order_type,
            "price": price,
            "sl": float(sl) if sl else 0.0,
            "tp": float(tp) if tp else 0.0,
            "deviation": 20,
            "magic": MAGIC,
            "comment": "GitHub Auto",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        res = mt5.order_send(req)
        print("Order result:", res)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            print("TRADE SUCCESSFUL!")
            break
        if res and res.retcode != mt5.TRADE_RETCODE_INVALID_FILL:
            print("Broker rejected:", res.retcode, res.comment)
            break

    mt5.shutdown()

if __name__ == "__main__":
    main()
