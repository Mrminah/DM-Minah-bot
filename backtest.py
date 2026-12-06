import json, time, urllib.request, urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import bot

# entry chunks, trend chunks (5000 candles each), max trade length in entry candles
CFG = {"SCALP": (6, 3, 288), "SWING": (2, 1, 120)}
MODES = ["old", "new", "new_session", "loose", "loose_session"]
NAMES = {"old": "BEFORE (old rules)",
         "new": "NEW filters, all day",
         "new_session": "NEW + London/NY only",
         "loose": "LOOSE reversals, all day",
         "loose_session": "LOOSE reversals + London/NY"}
SHORT = {"Price Action + EMA trend pullback": "Pullback",
         "Liquidity sweep above swing high": "Sweep high (SELL)",
         "Liquidity sweep below swing low": "Sweep low (BUY)"}
COST = 0.30  # spread/slippage per trade in price points


def parse(v):
    return {"t": datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc),
            "o": float(v["open"]), "h": float(v["high"]),
            "l": float(v["low"]), "c": float(v["close"])}


def fetch_chunk(interval, end=None):
    q = {"symbol": "XAU/USD", "interval": interval, "outputsize": 5000,
         "timezone": "UTC", "apikey": bot.KEY}
    if end:
        q["end_date"] = end
    url = "https://api.twelvedata.com/time_series?" + urllib.parse.urlencode(q)
    with urllib.request.urlopen(url, timeout=60) as r:
        d = json.loads(r.read())
    if "values" not in d:
        raise RuntimeError(d.get("message", d))
    return list(reversed(d["values"]))  # oldest first


def fetch_long(interval, chunks):
    got, end = {}, None
    for n in range(chunks):
        try:
            part = fetch_chunk(interval, end)
        except Exception as e:
            print("chunk", n, interval, "failed:", e)
            if n == 0:
                raise
            break
        if not part:
            break
        for v in part:
            got[v["datetime"]] = v
        end = part[0]["datetime"]
        time.sleep(9)  # stay under the free per-minute limit
        if len(part) < 5000:
            break
    keys = sorted(got)[:-1]  # drop newest candle (still forming)
    return [parse(got[k]) for k in keys]


def loose_rev(name, p, ec, tc):
    """Looser liquidity-sweep reversals (backtest only)."""
    last = ec[-1]
    rng = last["h"] - last["l"]
    if rng <= 0:
        return []
    ctime = (last["t"] + timedelta(minutes=bot.MINS[p["entry"]])).strftime("%H:%M")
    bias, struct = bot.trend(tc)
    cl = [x["c"] for x in ec]
    e20, e50 = bot.ema(cl, 20)[-1], bot.ema(cl, 50)[-1]
    a = bot.atr(ec)
    hi, lo = bot.swings(ec)
    er = bot.eff(ec)
    out = []
    if hi and last["h"] > hi[-1] and last["c"] < hi[-1] and last["c"] < last["o"]:
        wick = last["h"] - max(last["o"], last["c"])
        score = 2 + (bias == "DOWN") + (e20 
