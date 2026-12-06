import json
from datetime import datetime, timezone, timedelta
import bot

FILE = "warnings.json"
REPEAT_H = 4  # same warning is not repeated for this many hours


def load():
    try:
        with open(FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save(st):
    with open(FILE, "w") as f:
        json.dump(st, f, indent=1)


def check(ec, tc):
    last = ec[-1]
    a = bot.atr(ec)
    cl = [x["c"] for x in ec]
    e20, e50 = bot.ema(cl, 20)[-1], bot.ema(cl, 50)[-1]
    bias, _ = bot.trend(tc)
    er = bot.eff(ec)
    seg = ec[-21:-1]
    hh = max(x["h"] for x in seg)
    ll = min(x["l"] for x in seg)
    rng = last["h"] - last["l"]
    c = last["c"]
    px = ec[-3]["c"]
    head = "XAUUSD SWING (1h)"
    tail = "\nNot a signal yet. Wait for the bot's signal message."
    out = []
    # approaching pullback zones
    if bias == "UP" and e20 > e50 and c > e20 and 0.6 * a >= c - e20 and px > c:
        out.append(("buy_zone",
                    f"🔔 PRICE APPROACHING BUY ZONE | {head}\n"
                    f"Trend bias (4h): UP\nPrice: {c:.2f}\n"
                    f"Watch zone: {e20 - 0.1 * a:.2f} to {e20 + 0.1 * a:.2f} (20 EMA pullback)\n"
                    f"Get ready: a bullish candle closing back up from here may trigger a BUY." + tail))
    if bias == "DOWN" and e50 > e20 and e20 > c and 0.6 * a >= e20 - c and c > px:
        out.append(("sell_zone",
                    f"🔔 PRICE APPROACHING SELL ZONE | {head}\n"
                    f"Trend bias (4h): DOWN\nPrice: {c:.2f}\n"
                    f"Watch zone: {e20 - 0.1 * a:.2f} to {e20 + 0.1 * a:.2f} (20 EMA pullback)\n"
                    f"Get ready: a bearish candle closing back down from here may trigger a SELL." + tail))
    # sweep setups forming
    if c > hh:
        out.append(("sell_forming",
                    f"⚠️ SELL SETUP FORMING | {head}\n"
                    f"Price closed above the recent high {hh:.2f} (now {c:.2f}).\n"
                    f"If the next candle closes back below {hh:.2f}, a SELL sweep signal may follow.\n"
                    f"If it keeps going up, this was a breakout instead." + tail))
    if ll > c:
        out.append(("buy_forming",
                    f"⚠️ BUY SETUP FORMING | {head}\n"
                    f"Price closed below the recent low {ll:.2f} (now {c:.2f}).\n"
                    f"If the next candle closes back above {ll:.2f}, a BUY sweep signal may follow.\n"
                    f"If it keeps going down, this was a breakdown instead." + tail))
    # possible reversals
    if er >= 0.45 and rng > 0 and last["h"] >= hh - 0.3 * a:
        if last["h"] - max(last["o"], c) >= 0.5 * rng:
            out.append(("rev_down",
                        f"🔄 POSSIBLE REVERSAL INCOMING (DOWN) | {head}\n"
                        f"Strong run up into the high {last['h']:.2f}, then a long rejection wick.\n"
                        f"If you hold BUYs, consider securing profit." + tail))
    if er >= 0.45 and rng > 0 and ll + 0.3 * a >= last["l"]:
        if min(last["o"], c) - last["l"] >= 0.5 * rng:
            out.append(("rev_up",
                        f"🔄 POSSIBLE REVERSAL INCOMING (UP) | {head}\n"
                        f"Strong run down into the low {last['l']:.2f}, then a long rejection wick.\n"
                        f"If you hold SELLs, consider securing profit." + tail))
    return out


def main():
    now = datetime.now(timezone.utc)
    if now.minute > 9:
        print("warnings: skipped (checked at the top of each hour)")
        return
    st = load()
    hour = now.strftime("%Y-%m-%d %H")
    if st.get("_hour") == hour:
        print("warnings: already checked this hour")
        return
    p = bot.PROFILES["SWING"]
    ec = bot.fetch(p["entry"], 120)
    tc = bot.fetch(p["trend"], 120)
    st["_hour"] = hour
    closed = ec[-1]["t"] + timedelta(minutes=bot.MINS[p["entry"]])
    if (now - closed).total_seconds() / 60 > p["max_age"]:
        print("warnings: market closed or data stale")
        save(st)
        return
    sent = 0
    for key, text in check(ec, tc):
        t = st.get(key)
        if t and REPEAT_H > (now - datetime.fromisoformat(t)).total_seconds() / 3600:
            continue
        bot.send(text)
        st[key] = now.isoformat()
        sent += 1
    print("warnings sent:", sent)
    save(st)


if __name__ == "__main__":
    main()
