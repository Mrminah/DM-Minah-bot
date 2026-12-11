import json, time, urllib.request, urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import bot
import patterns
import candles

CFG = {"SCALP": (6, 3, 288), "SWING": (2, 1, 120)}
COST = 0.30
GROUPS = ["Pullback", "Sweep reversal", "Turtle Soup", "CRT", "ICT",
          "Quasimodo", "Order Block", "Break & Retest"]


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
    return list(reversed(d["values"]))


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
        time.sleep(9)
        if 5000 > len(part):
            break
    keys = sorted(got)[:-1]
    return [parse(got[k]) for k in keys]


def trade_r(s, cands):
    buy = s["side"] == "BUY"
    sg = 1 if buy else -1
    risk = abs(s["entry"] - s["sl"])
    rr = s["rr"]
    hits, cur = 0, s["sl"]
    for x in cands:
        if (cur >= x["l"]) if buy else (x["h"] >= cur):
            exit_r = (cur - s["entry"]) / risk * sg
            return (sum(rr[:hits]) + (3 - hits) * exit_r) / 3
        while 3 > hits and ((x["h"] >= s["tps"][hits]) if buy else (s["tps"][hits] >= x["l"])):
            hits += 1
        if hits == 3:
            return sum(rr) / 3
        if hits == 1:
            cur = s["entry"]
        elif hits == 2:
            cur = s["tps"][0]
    last = cands[-1]["c"] if cands else s["entry"]
    mark = (last - s["entry"]) / risk * sg
    return (sum(rr[:hits]) + (3 - hits) * mark) / 3


def avg(l):
    return f"{sum(l) / len(l):+.2f}R" if l else "n/a"


def run(name):
    p = bot.PROFILES[name]
    ce, ct, exp = CFG[name]
    ec_all = fetch_long(p["entry"], ce)
    tc_all = fetch_long(p["trend"], ct)
    em = timedelta(minutes=bot.MINS[p["entry"]])
    tm = timedelta(minutes=bot.MINS[p["trend"]])
    cd = p["cooldown"] / bot.MINS[p["entry"]]
    rows = []
    last = {}
    k = 0
    for i in range(119, len(ec_all) - 1):
        close = ec_all[i]["t"] + em
        while len(tc_all) > k and close >= tc_all[k]["t"] + tm:
            k += 1
        tc = tc_all[max(0, k - 120):k]
        if 60 > len(tc):
            continue
        window = ec_all[i - 119:i + 1]
        sigs = []
        for s in bot.analyse(name, p, window, tc, "new"):
            g = "Pullback" if s["kind"] == "Continuation" else "Sweep reversal"
            sigs.append((g, s))
        det = patterns.detect_all(name, p, window, tc)
        for g in ["Turtle Soup", "CRT", "ICT", "Quasimodo", "Order Block"]:
            for s in det.get(g, []):
                sigs.append((g, s))
        for s in candles.break_retest(name, p, window, tc):
            sigs.append(("Break & Retest", s))
        for g, s in sigs:
            key = (g, s["side"])
            if cd > i - last.get(key, -10**9):
                continue
            last[key] = i
            r = trade_r(s, ec_all[i + 1:i + 1 + exp])
            r -= COST / abs(s["entry"] - s["sl"])
            cn = candles.candle_signal(window, s["side"])
            rows.append((i, g, cn, r))
    mid = len(ec_all) // 2
    span = f"{ec_all[0]['t']:%d %b %Y} to {ec_all[-1]['t']:%d %b %Y}"
    lines = [f"🔬 CANDLE TEST {name} ({p['entry']})", span,
             "avg R: signals WITH a matching candle vs WITHOUT", ""]
    for g in GROUPS:
        a1 = [r for i, gg, cn, r in rows if gg == g and cn]
        a2 = [r for i, gg, cn, r in rows if gg == g and not cn]
        lines.append(f"{g}: with {len(a1)} {avg(a1)} | without {len(a2)} {avg(a2)}")
    w1 = [(i, r) for i, g, cn, r in rows if cn]
    w2 = [(i, r) for i, g, cn, r in rows if not cn]
    lines.append("")
    for label, grp in (("ALL with candle", w1), ("ALL without candle", w2)):
        h1 = [r for i, r in grp if mid > i]
        h2 = [r for i, r in grp if i >= mid]
        lines.append(f"{label}: {len(grp)} | {avg([r for i, r in grp])} "
                     f"(1st half {avg(h1)} / 2nd half {avg(h2)})")
    br = [(i, r) for i, g, cn, r in rows if g == "Break & Retest"]
    b1 = [r for i, r in br if mid > i]
    b2 = [r for i, r in br if i >= mid]
    lines.append(f"Break & Retest overall: {len(br)} | {avg([r for i, r in br])} "
                 f"(1st half {avg(b1)} / 2nd half {avg(b2)})")
    kinds = defaultdict(list)
    for i, g, cn, r in rows:
        if cn:
            kinds[cn].append(r)
    lines.append("")
    lines.append("By candle type:")
    for cn in sorted(kinds):
        lines.append(f"{cn}: {len(kinds[cn])} | {avg(kinds[cn])}")
    return "\n".join(lines)


if __name__ == "__main__":
    for n in bot.PROFILES:
        text = run(n)
        print(text)
        bot.send(text)
    note = ("Plan modelled: 3 equal parts exit at TP1/TP2/TP3, SL to entry after TP1, "
            "to TP1 after TP2. Spread cost included. "
            "Past results do not guarantee future results.")
    print(note)
    bot.send(note)
