import json, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
import bot
import patterns

CFG = {"SCALP": (6, 3, 288), "SWING": (2, 1, 120)}
COST = 0.30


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


def mean(l):
    return sum(l) / len(l) if l else 0.0


def line(label, rows, srows, mid):
    if not rows:
        return label + ": no signals"
    n = len(rows)
    avg = mean([r for _, r in rows])
    h1 = [r for i, r in rows if mid > i]
    h2 = [r for i, r in rows if i >= mid]
    ok = "✅ " if n >= 30 and avg > 0 and mean(h1) > 0 and mean(h2) > 0 else ""
    if srows:
        s2 = str(len(srows)) + " | " + f"{mean([r for _, r in srows]):+.2f}R"
    else:
        s2 = "0"
    return f"{ok}{label}: {n} | {avg:+.2f}R ({mean(h1):+.2f}/{mean(h2):+.2f}) | LN/NY {s2}"


def run(name):
    p = bot.PROFILES[name]
    ce, ct, exp = CFG[name]
    ec_all = fetch_long(p["entry"], ce)
    tc_all = fetch_long(p["trend"], ct)
    em = timedelta(minutes=bot.MINS[p["entry"]])
    tm = timedelta(minutes=bot.MINS[p["trend"]])
    cd = p["cooldown"] / bot.MINS[p["entry"]]
    stats = {l: {"all": [], "sess": []} for l in patterns.LABELS}
    last = {l: {} for l in patterns.LABELS}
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
        found = patterns.detect_all(name, p, window, tc)
        for label, sigs in found.items():
            for s in sigs:
                if cd > i - last[label].get(s["side"], -10**9):
                    continue
                last[label][s["side"]] = i
                r = trade_r(s, ec_all[i + 1:i + 1 + exp])
                r -= COST / abs(s["entry"] - s["sl"])
                stats[label]["all"].append((i, r))
                if in_sess:
                    stats[label]["sess"].append((i, r))
    span = f"{ec_all[0]['t']:%d %b %Y} to {ec_all[-1]['t']:%d %b %Y}"
    lines = [f"🔬 PATTERN BACKTEST {name} ({p['entry']})", span,
             "avg R (1st half/2nd half) | London+NY only", ""]
    for l in patterns.LABELS:
        lines.append(line(l, stats[l]["all"], stats[l]["sess"], mid))
    return "\n".join(lines)


if __name__ == "__main__":
    for n in bot.PROFILES:
        text = run(n)
        print(text)
        bot.send(text)
    note = ("Plan modelled: 3 equal parts exit at TP1/TP2/TP3, SL to entry after TP1, "
            "to TP1 after TP2. Spread cost included. Tick = positive over 30+ trades "
            "and in both halves. Past results do not guarantee future results.")
    print(note)
    bot.send(note)
