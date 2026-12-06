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
        if 5000 > len(part):
            break
    keys = sorted(got)[:-1]  # drop newest candle (still forming)
    return [parse(got[k]) for k in keys]


def loose_rev(name, p, ec, tc):
    """Looser liquidity-sweep reversals (backtest only)."""
    last = ec[-1]
    rng = last["h"] - last["l"]
    if 0 >= rng:
        return []
    ctime = (last["t"] + timedelta(minutes=bot.MINS[p["entry"]])).strftime("%H:%M")
    bias, struct = bot.trend(tc)
    cl = [x["c"] for x in ec]
    e20, e50 = bot.ema(cl, 20)[-1], bot.ema(cl, 50)[-1]
    a = bot.atr(ec)
    hi, lo = bot.swings(ec)
    er = bot.eff(ec)
    out = []
    if hi and last["h"] > hi[-1] and hi[-1] > last["c"] and last["o"] > last["c"]:
        wick = last["h"] - max(last["o"], last["c"])
        score = 2 + (bias == "DOWN") + (e50 > e20) + (bias == "DOWN" and struct)
        if last["h"] - hi[-1] >= 0.05 * a and wick >= 0.3 * rng and er >= 0.10 and score >= 3:
            out.append(bot.build(name, p, "SELL", "Reversal", "Liquidity sweep above swing high",
                                 last["c"], last["h"] + 0.2 * a, a, score, bias, True, ctime))
    if lo and lo[-1] > last["l"] and last["c"] > lo[-1] and last["c"] > last["o"]:
        wick = min(last["o"], last["c"]) - last["l"]
        score = 2 + (bias == "UP") + (e20 > e50) + (bias == "UP" and struct)
        if lo[-1] - last["l"] >= 0.05 * a and wick >= 0.3 * rng and er >= 0.10 and score >= 3:
            out.append(bot.build(name, p, "BUY", "Reversal", "Liquidity sweep below swing low",
                                 last["c"], last["l"] - 0.2 * a, a, score, bias, True, ctime))
    return [x for x in out if x]


def trade_r(s, cands):
    """Result in R. Trade split in 3 parts: exits at TP1, TP2, TP3.
    SL moves to entry after TP1 and to TP1 after TP2."""
    buy = s["side"] == "BUY"
    sg = 1 if buy else -1
    risk = abs(s["entry"] - s["sl"])
    rr = s["rr"]
    hits, cur = 0, s["sl"]
    for x in cands:
        if (cur >= x["l"]) if buy else (x["h"] >= cur):  # SL first = conservative
            exit_r = (cur - s["entry"]) / risk * sg
            return (sum(rr[:hits]) + (3 - hits) * exit_r) / 3, hits
        while 3 > hits and ((x["h"] >= s["tps"][hits]) if buy else (s["tps"][hits] >= x["l"])):
            hits += 1
        if hits == 3:
            return sum(rr) / 3, 3
        if hits == 1:
            cur = s["entry"]
        elif hits == 2:
            cur = s["tps"][0]
    last = cands[-1]["c"] if cands else s["entry"]
    mark = (last - s["entry"]) / risk * sg
    return (sum(rr[:hits]) + (3 - hits) * mark) / 3, hits


def run(name):
    p = bot.PROFILES[name]
    ce, ct, exp = CFG[name]
    ec_all = fetch_long(p["entry"], ce)
    tc_all = fetch_long(p["trend"], ct)
    em = timedelta(minutes=bot.MINS[p["entry"]])
    tm = timedelta(minutes=bot.MINS[p["trend"]])
    cd = p["cooldown"] / bot.MINS[p["entry"]]
    res = {m: {"by": defaultdict(lambda: {"n": 0, "tp1": 0, "tp3": 0, "r": 0.0}), "all": []}
           for m in MODES}
    last = {m: {} for m in MODES}
    mid = len(ec_all) // 2
    k = 0
    for i in range(119, len(ec_all) - 1):
        close = ec_all[i]["t"] + em
        while len(tc_all) > k and close >= tc_all[k]["t"] + tm:
            k += 1
        tc = tc_all[max(0, k - 120):k]
        if 60 > len(tc):
            continue
        window = ec_all[i - 119:i + 1]
        in_sess = bot.SESSION[1] > window[-1]["t"].hour >= bot.SESSION[0]
        old = bot.analyse(name, p, window, tc, "old")
        new = bot.analyse(name, p, window, tc, "new")
        loose = [s for s in new if s["kind"] == "Continuation"] + loose_rev(name, p, window, tc)
        sigs = {"old": old, "new": new, "new_session": new if in_sess else [],
                "loose": loose, "loose_session": loose if in_sess else []}
        for m in MODES:
            for s in sigs[m]:
                if cd > i - last[m].get(s["side"], -10**9):
                    continue
                last[m][s["side"]] = i
                r, hits = trade_r(s, ec_all[i + 1:i + 1 + exp])
                r -= COST / abs(s["entry"] - s["sl"])
                st = res[m]["by"][SHORT[s["strategy"]]]
                st["n"] += 1
                st["r"] += r
                st["tp1"] += hits >= 1
                st["tp3"] += hits == 3
                res[m]["all"].append((i, r))
    span = f"{ec_all[0]['t']:%d %b %Y} to {ec_all[-1]['t']:%d %b %Y}"
    lines = [f"🔬 LONG BACKTEST {name} ({p['entry']})\n{span}"]
    avg = lambda l: f"{sum(l) / len(l):+.2f}" if l else "n/a"
    for m in MODES:
        lines.append(f"\n{NAMES[m]}")
        for strat, v in sorted(res[m]["by"].items()):
            lines.append(f"{strat}: {v['n']} | TP1+ {100 * v['tp1'] / v['n']:.0f}% | "
                         f"TP3 {100 * v['tp3'] / v['n']:.0f}% | avg {v['r'] / v['n']:+.2f}R")
        tr = res[m]["all"]
        if tr:
            tot = sum(r for _, r in tr)
            h1 = [r for i, r in tr if mid > i]
            h2 = [r for i, r in tr if i >= mid]
            lines.append(f"ALL: {len(tr)} signals | avg {tot / len(tr):+.2f}R | total {tot:+.1f}R\n"
                         f"1st half {avg(h1)}R ({len(h1)}) | 2nd half {avg(h2)}R ({len(h2)})")
        else:
            lines.append("No signals")
    return "\n".join(lines)


if __name__ == "__main__":
    for n in bot.PROFILES:
        text = run(n)
        print(text)
        bot.send(text)
    note = (f"Plan modelled: 3 equal parts exit at TP1/TP2/TP3, SL to entry after TP1, "
            f"to TP1 after TP2. Spread cost {COST} per trade included. "
            f"Past results do not guarantee future results.")
    print(note)
    bot.send(note)
