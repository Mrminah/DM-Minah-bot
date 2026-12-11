from datetime import timedelta
import bot
import patterns


def body(x):
    return abs(x["c"] - x["o"])


def span(x):
    return x["h"] - x["l"]


def upper(x):
    return x["h"] - max(x["o"], x["c"])


def lower(x):
    return min(x["o"], x["c"]) - x["l"]


def candle_signal(ec, side):
    """Name of the candle pattern on the last closed candle that supports the side, or None."""
    c, p, q = ec[-1], ec[-2], ec[-3]
    rc = span(c)
    if rc <= 0:
        return None
    bc = body(c)
    if side == "BUY":
        if c["o"] >= c["c"]:
            return None
        if p["o"] > p["c"] and c["c"] >= p["o"] and p["c"] >= c["o"] and bc > body(p):
            return "Bullish engulfing"
        if lower(c) >= 0.55 * rc and 0.25 * rc >= upper(c):
            return "Hammer / pin bar"
        if (q["o"] > q["c"] and span(q) > 0 and body(q) >= 0.5 * span(q)
                and 0.35 * body(q) >= body(p) and c["c"] > (q["o"] + q["c"]) / 2):
            return "Morning star"
        if bc >= 0.7 * rc:
            return "Strong bullish candle"
        return None
    if c["c"] >= c["o"]:
        return None
    if p["c"] > p["o"] and c["o"] >= p["c"] and p["o"] >= c["c"] and bc > body(p):
        return "Bearish engulfing"
    if upper(c) >= 0.55 * rc and 0.25 * rc >= lower(c):
        return "Shooting star / pin bar"
    if (q["c"] > q["o"] and span(q) > 0 and body(q) >= 0.5 * span(q)
            and 0.35 * body(q) >= body(p) and (q["o"] + q["c"]) / 2 > c["c"]):
        return "Evening star"
    if bc >= 0.7 * rc:
        return "Strong bearish candle"
    return None


def break_retest(name, p, ec, tc):
    """Price breaks a swing level, comes back to retest it, and holds."""
    last = ec[-1]
    a = bot.atr(ec)
    bias, struct = bot.trend(tc)
    n = len(ec)
    ctime = (last["t"] + timedelta(minutes=bot.MINS[p["entry"]])).strftime("%H:%M")
    out = []
    for i, t, v in reversed(patterns.piv(ec)):
        if i > n - 6 or n - 45 > i:
            continue
        after = ec[i + 1:n - 1]
        if t == "H" and bias != "DOWN":
            j = next((q for q, x in enumerate(after) if x["c"] > v + 0.2 * a), None)
            if j is None:
                continue
            post = after[j:]
            if 2 > len(post):
                continue
            if any(v - 0.1 * a > x["c"] for x in post):
                continue
            if (v + 0.3 * a >= last["l"] and last["l"] >= v - 0.3 * a
                    and last["c"] > v and last["c"] > last["o"]):
                sl = min(last["l"], min(x["l"] for x in post[-3:])) - 0.2 * a
                out.append(bot.build(name, p, "BUY", "Pattern", "Break & Retest",
                                     last["c"], sl, a, 3 + (bias == "UP"), bias, True, ctime))
                break
        if t == "L" and bias != "UP":
            j = next((q for q, x in enumerate(after) if v - 0.2 * a > x["c"]), None)
            if j is None:
                continue
            post = after[j:]
            if 2 > len(post):
                continue
            if any(x["c"] > v + 0.1 * a for x in post):
                continue
            if (last["h"] >= v - 0.3 * a and v + 0.3 * a >= last["h"]
                    and v > last["c"] and last["o"] > last["c"]):
                sl = max(last["h"], max(x["h"] for x in post[-3:])) + 0.2 * a
                out.append(bot.build(name, p, "SELL", "Pattern", "Break & Retest",
                                     last["c"], sl, a, 3 + (bias == "DOWN"), bias, True, ctime))
                break
    return [x for x in out if x]
