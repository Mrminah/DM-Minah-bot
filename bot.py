import os, json, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
KEY = os.environ["TWELVE_DATA_KEY"]
LOG = "signals.json"
MINS = {"5min": 5, "15min": 15, "1h": 60, "4h": 240}
MIN_RISK = {"SCALP": 2.0, "SWING": 8.0}
MAX_RISK = {"SCALP": 12.0, "SWING": 25.0}  # stop cap in price points
MIN_ER = 0.15    # below this the market is choppy
MIN_GAP = 0.4    # min EMA20/EMA50 separation (in ATR) for pullbacks
SESSION = (7, 20)  # London + New York, UTC hours
MODE = "new"     # "new" = all day, "new_session" = London/NY only, "old" = old rules
PIP = 0.10  # 1 pip = 0.10 on gold (10 pips = $1 move)
PROFILES = {
    "SCALP": {"entry": "5min", "trend": "15min", "rr": [1.5, 3, 5], "max_age": 12, "cooldown": 30},
    "SWING": {"entry": "1h", "trend": "4h", "rr": [2, 4, 6], "max_age": 25, "cooldown": 360},
}
# live pattern strategies for SWING. True = backtest-proven, False = watch only
LIVE_PATTERNS = {"Turtle Soup": True, "CRT": True, "ICT": True,
                 "Quasimodo": False, "Order Block": False}
CANDLE_PROFILES = ("SWING",)  # candle confirmation is shown on these profiles only


def fetch(interval, size=120):
    q = urllib.parse.urlencode({"symbol": "XAU/USD", "interval": interval,
                                "outputsize": size, "timezone": "UTC", "apikey": KEY})
    url = "https://api.twelvedata.com/time_series?" + q
    d, err = None, None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                d = json.loads(r.read())
            break
        except Exception as e:
            err = e
            print("data fetch failed (try", attempt + 1, "):", e)
            time.sleep(3)
    if d is None:
        raise RuntimeError(f"Network error: {err}")
    if "values" not in d:
        raise RuntimeError(f"Data error: {d.get('message', d)}")
    rows = list(reversed(d["values"]))[:-1]  # oldest first, drop forming candle
    return [{"t": datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc),
             "o": float(v["open"]), "h": float(v["high"]),
             "l": float(v["low"]), "c": float(v["close"])} for v in rows]


def ema(vals, n):
    k = 2 / (n + 1)
    e = vals[0]
    out = [e]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
        out.append(e)
    return out


def atr(c, n=14):
    trs = [max(x["h"] - x["l"], abs(x["h"] - p["c"]), abs(x["l"] - p["c"]))
           for p, x in zip(c, c[1:])]
    return sum(trs[-n:]) / n


def eff(c, n=20):
    """Efficiency ratio: 1 = straight trend, near 0 = choppy."""
    seg = [x["c"] for x in c[-(n + 1):]]
    path = sum(abs(b - a) for a, b in zip(seg, seg[1:]))
    return abs(seg[-1] - seg[0]) / path if path else 0


def swings(c, k=2):
    hi, lo = [], []
    for i in range(k, len(c) - k):
        w = c[i - k:i + k + 1]
        if c[i]["h"] == max(x["h"] for x in w):
            hi.append(c[i]["h"])
        if c[i]["l"] == min(x["l"] for x in w):
            lo.append(c[i]["l"])
    return hi, lo


def trend(c):
    cl = [x["c"] for x in c]
    e20, e50 = ema(cl, 20)[-1], ema(cl, 50)[-1]
    hi, lo = swings(c)
    ok = len(hi) > 1 and len(lo) > 1
    if e20 > e50 and cl[-1] > e50:
        return "UP", ok and hi[-1] > hi[-2] and lo[-1] > lo[-2]
    if e50 > e20 and e50 > cl[-1]:
        return "DOWN", ok and hi[-2] > hi[-1] and lo[-2] > lo[-1]
    return "RANGE", False


def build(name, p, side, kind, strategy, entry, sl, a, score, bias, strict, ctime):
    risk = abs(entry - sl)
    if max(0.5 * a, MIN_RISK[name]) > risk or risk > 3 * a:
        return None
    if strict and risk > MAX_RISK[name]:
        return None
    sg = 1 if side == "BUY" else -1
    z1, z2 = entry - sg * 0.1 * risk, entry + sg * 0.25 * risk
    return {"profile": name, "tf": p["entry"], "trend_tf": p["trend"], "side": side,
            "kind": kind, "strategy": strategy, "entry": entry, "sl": sl,
            "rr": p["rr"], "tps": [entry + sg * risk * r for r in p["rr"]],
            "score": int(score), "bias": bias,
            "zlo": min(z1, z2), "zhi": max(z1, z2), "ctime": ctime}


def analyse(name, p, ec, tc, mode="new"):
    strict = mode != "old"
    last = ec[-1]
    if mode == "new_session" and not (SESSION[1] > last["t"].hour >= SESSION[0]):
        return []
    ctime = (last["t"] + timedelta(minutes=MINS[p["entry"]])).strftime("%H:%M")
    bias, struct = trend(tc)
    cl = [x["c"] for x in ec]
    e20, e50 = ema(cl, 20)[-1], ema(cl, 50)[-1]
    a = atr(ec)
    rng = last["h"] - last["l"]
    strong = rng > 0 and abs(last["c"] - last["o"]) > 0.5 * rng
    bull, bear = last["c"] > last["o"], last["o"] > last["c"]
    hi, lo = swings(ec)
    er = eff(ec)
    gap = abs(e20 - e50) / a
    f = []
    # --- trend pullbacks ---
    if bias == "UP" and e20 > e50 and e20 + 0.1 * a >= last["l"] and last["c"] > e20 and bull:
        score = 3 + struct + strong
        if not strict or (score >= 4 and er >= MIN_ER and gap >= MIN_GAP):
            sl = min(x["l"] for x in ec[-8:]) - 0.2 * a
            f.append(build(name, p, "BUY", "Continuation", "Price Action + EMA trend pullback",
                           last["c"], sl, a, score, bias, strict, ctime))
    if bias == "DOWN" and e50 > e20 and last["h"] >= e20 - 0.1 * a and e20 > last["c"] and bear:
        score = 3 + struct + strong
        if not strict or (score >= 4 and er >= MIN_ER and gap >= MIN_GAP):
            sl = max(x["h"] for x in ec[-8:]) + 0.2 * a
            f.append(build(name, p, "SELL", "Continuation", "Price Action + EMA trend pullback",
                           last["c"], sl, a, score, bias, strict, ctime))
    # --- liquidity sweep reversals ---
    if hi and last["h"] > hi[-1] and hi[-1] > last["c"] and bear:
        if strict:
            wick = last["h"] - max(last["o"], last["c"])
            deep = last["h"] - hi[-1] >= 0.15 * a
            score = 2 + (bias == "DOWN") + (e50 > e20) + (bias == "DOWN" and struct)
            ok = deep and wick >= 0.4 * rng and er >= MIN_ER and score >= 4
        else:
            score = 3 + (bias != "UP") + (e50 > e20)
            ok = strong and score >= 4
        if ok:
            f.append(build(name, p, "SELL", "Reversal", "Liquidity sweep above swing high",
                           last["c"], last["h"] + 0.2 * a, a, score, bias, strict, ctime))
    if lo and lo[-1] > last["l"] and last["c"] > lo[-1] and bull:
        if strict:
            wick = min(last["o"], last["c"]) - last["l"]
            deep = lo[-1] - last["l"] >= 0.15 * a
            score = 2 + (bias == "UP") + (e20 > e50) + (bias == "UP" and struct)
            ok = deep and wick >= 0.4 * rng and er >= MIN_ER and score >= 4
        else:
            score = 3 + (bias != "DOWN") + (e20 > e50)
            ok = strong and score >= 4
        if ok:
            f.append(build(name, p, "BUY", "Reversal", "Liquidity sweep below swing low",
                           last["c"], last["l"] - 0.2 * a, a, score, bias, strict, ctime))
    return [x for x in f if x]


def pattern_signals(name, p, ec, tc):
    """Turtle Soup, CRT, ICT (proven) + Quasimodo, Order Block (watch only)."""
    try:
        import patterns
        det = patterns.detect_all(name, p, ec, tc)
    except Exception as e:
        print("pattern error:", e)
        return []
    out = []
    for label, proven in LIVE_PATTERNS.items():
        for s in det.get(label, []):
            s = dict(s)
            s["strategy"] = label
            s["strategies"] = [label]
            s["watch"] = not proven
            if label == "ICT":
                mem = [m for m in patterns.ICT_SET
                       if any(x["side"] == s["side"] for x in det.get(m, []))]
                s["strategy"] = "ICT confluence (" + " + ".join(mem) + ")"
                s["strategies"] = ["ICT"] + mem
            out.append(s)
    return out


def merge(found):
    """One signal per side. Proven strategies win over watch-only."""
    out = []
    for side in ("BUY", "SELL"):
        sigs = [s for s in found if s["side"] == side]
        if not sigs:
            continue
        proven = [s for s in sigs if not s.get("watch")]
        head = proven[0] if proven else sigs[0]
        strats = []
        for s in sigs:
            for n in s["strategies"]:
                if n not in strats:
                    strats.append(n)
        also = []
        for s in sigs:
            if s is not head and s["strategy"] != head["strategy"] and s["strategy"] not in also:
                also.append(s["strategy"])
        head["strategies"] = strats
        head["also"] = also
        head["watch"] = not proven
        out.append(head)
    return out


def add_candles(found, name, ec):
    """Adds the matching candle pattern (if any) to SWING signals."""
    if name not in CANDLE_PROFILES:
        return
    try:
        import candles
    except Exception as e:
        print("candle module error:", e)
        return
    for s in found:
        try:
            s["candle"] = candles.candle_signal(ec, s["side"]) or ""
            s["candle_on"] = True
        except Exception as e:
            print("candle check error:", e)


def pips(a, b):
    return abs(a - b) / PIP


def tag_of(s):
    return f"#{s['id']:03d} " if s.get("id") else ""


def fmt(s):
    icon = "🟢" if s["side"] == "BUY" else "🔴"
    lines = []
    prev = s["entry"]
    for i, (t, r) in enumerate(zip(s["tps"], s["rr"])):
        extra = f" (+{pips(t, prev):.0f} from TP{i})" if i else ""
        lines.append(f"TP{i+1}: {t:.2f} | {pips(t, s['entry']):.0f} pips | 1:{r}{extra}")
        prev = t
    word = "above" if s["side"] == "BUY" else "below"
    skip = s["zhi"] if s["side"] == "BUY" else s["zlo"]
    head = "👀 WATCH ONLY | " if s.get("watch") else ""
    also = ("Also agrees: " + ", ".join(s["also"]) + "\n") if s.get("also") else ""
    warn = "Limited testing, small sample. Demo only.\n" if s.get("watch") else ""
    candle = ""
    if s.get("candle_on"):
        if s.get("candle"):
            candle = f"Candle confirmation: {s['candle']} ✓\n"
        else:
            candle = "Candle confirmation: none (no matching candle pattern)\n"
    return (f"{head}{icon} SIGNAL {tag_of(s)}| {s['side']} XAUUSD | {s['profile']} ({s['tf']})\n"
            f"Type: {s['kind']}\nStrategy: {s['strategy']}\n{also}{warn}"
            f"Entry: {s['entry']:.2f}\n"
            f"Entry zone: {s['zlo']:.2f} to {s['zhi']:.2f}\n"
            f"Signal candle closed: {s['ctime']} UTC\n"
            f"SL: {s['sl']:.2f} | {pips(s['sl'], s['entry']):.0f} pips\n"
            + "\n".join(lines) +
            f"\nTrend bias ({s['trend_tf']}): {s['bias']}\n"
            f"{candle}"
            f"Rule score: {s['score']}/5\n\n"
            f"Late? Skip this trade if price is already {word} {skip:.2f}.\n\n"
            f"Trade plan:\n"
            f"- TP1 hit: move SL to entry\n"
            f"- TP2 hit: move SL to TP1\n"
            f"- TP3 hit: close the trade\n"
            f"I will reply to this message at each step and warn you if the market shifts.\n"
            f"Analysis only, not financial advice.")


def send(text, reply_to=None):
    """Send a Telegram message with retries.
    Returns the message id on success, or None if it could not be sent."""
    params = {"chat_id": CHAT_ID, "text": text}
    if reply_to:
        params["reply_to_message_id"] = reply_to
        params["allow_sending_without_reply"] = "true"
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    body = urllib.parse.urlencode(params).encode()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, data=body, timeout=20) as r:
                raw = r.read()
            try:
                return json.loads(raw)["result"]["message_id"]
            except Exception:
                return 0
        except Exception as e:
            print("telegram send failed (try", attempt + 1, "):", e)
            time.sleep(3)
    return None


def floor5(dt):
    return dt.replace(minute=dt.minute - dt.minute % 5, second=0, microsecond=0)


def track(log, c5, now):
    for s in log:
        if s.get("status") != "open":
            continue
        t0 = datetime.fromisoformat(s["time"])
        start = floor5(t0)
        checked = datetime.fromisoformat(s["checked"]) if s.get("checked") else None
        hits = s.get("hits", 0)
        cur = s.get("sl_now", s["sl"])
        buy = s["side"] == "BUY"
        label = f"{tag_of(s)}{s['side']} XAUUSD | {s['profile']}"
        rt = s.get("msg_id")
        for x in c5:
            if start > x["t"] or (checked and checked >= x["t"]):
                continue
            sl_hit = (cur >= x["l"]) if buy else (x["h"] >= cur)
            if sl_hit:  # SL checked first = conservative
                s["status"] = "closed"
                if hits == 0:
                    s["result"] = "SL"
                    send(f"❌ {label}\nSL HIT at {cur:.2f}\nEntry was {s['entry']:.2f}.", rt)
                elif hits == 1:
                    s["result"] = "TP1 then BE"
                    send(f"🟡 {label}\nPrice returned to entry {cur:.2f}. "
                         f"Closed at breakeven after TP1. No loss.", rt)
                else:
                    s["result"] = f"TP{hits} then SL"
                    send(f"🟡 {label}\nTrailing stop hit at {cur:.2f} after TP{hits}. "
                         f"Profit secured from TP{hits-1}.", rt)
                break
            while 3 > hits and ((x["h"] >= s["tps"][hits]) if buy else (s["tps"][hits] >= x["l"])):
                hits += 1
                tp = s["tps"][hits - 1]
                p_ = f"{pips(tp, s['entry']):.0f} pips"
                if hits == 1:
                    cur = s["entry"]
                    send(f"✅ {label}\nTP1 HIT at {tp:.2f} (+{p_})\n"
                         f"ACTION: move SL to entry {cur:.2f}. Trade is now risk-free.", rt)
                elif hits == 2:
                    cur = s["tps"][0]
                    send(f"✅✅ {label}\nTP2 HIT at {tp:.2f} (+{p_})\n"
                         f"ACTION: move SL to TP1 {cur:.2f}.", rt)
                else:
                    send(f"🏆 {label}\nTP3 HIT at {tp:.2f} (+{p_})\n"
                         f"ACTION: close the trade. Full target reached.", rt)
            if hits == 3:
                s["status"] = "closed"
                s["result"] = "TP3"
                break
        s["hits"] = hits
        s["sl_now"] = cur
        s["checked"] = c5[-1]["t"].isoformat()
        if s["status"] == "open" and (now - t0).total_seconds() > 24 * 3600:
            s["status"] = "closed"
            s["result"] = "expired" if hits == 0 else f"TP{hits} then expired"
            send(f"⏱ {label}\nSignal expired after 24h. Consider closing manually "
                 f"if still open.", rt)


def shift_check(log, name, bias_now, found):
    for s in log:
        if s.get("status") != "open" or s["profile"] != name or s.get("warned"):
            continue
        opposite = any(f["side"] != s["side"] and not f.get("watch") for f in found)
        against = (s["side"] == "BUY" and bias_now == "DOWN") or \
                  (s["side"] == "SELL" and bias_now == "UP")
        flipped = against and bias_now != s["bias"]
        if opposite or flipped:
            why = "an opposite setup has formed" if opposite else f"trend bias flipped to {bias_now}"
            send(f"⚠️ MARKET SHIFT | {tag_of(s)}{s['side']} XAUUSD {s['profile']}\n"
                 f"Entry {s['entry']:.2f}. Reason: {why}.\n"
                 f"What to do: if in profit, secure it (close part or all or tighten SL). "
                 f"If still near entry, consider closing early. The market may be reversing.",
                 s.get("msg_id"))
            s["warned"] = True


def main():
    now = datetime.now(timezone.utc)
    log = json.load(open(LOG)) if os.path.exists(LOG) else []
    try:
        c5 = fetch("5min", 288)
        track(log, c5, now)
        for name, p in PROFILES.items():
            if name == "SWING" and now.minute > 9:
                print(name, "skipped (checked at the top of each hour)")
                continue
            ec = c5[-120:] if p["entry"] == "5min" else fetch(p["entry"])
            tc = fetch(p["trend"])
            closed = ec[-1]["t"] + timedelta(minutes=MINS[p["entry"]])
            if (now - closed).total_seconds() / 60 > p["max_age"]:
                print(name, "market closed or data stale")
                continue
            found = analyse(name, p, ec, tc, MODE)
            for s in found:
                s["strategies"] = [s["strategy"]]
                s["watch"] = False
            if name == "SWING":
                found += pattern_signals(name, p, ec, tc)
            found = merge(found)
            add_candles(found, name, ec)
            print(name, "setups found:", len(found))
            shift_check(log, name, trend(tc)[0], found)
            for s in found:
                recent = []
                for x in log:
                    if x["profile"] != name or x["side"] != s["side"]:
                        continue
                    mins = (now - datetime.fromisoformat(x["time"])).total_seconds() / 60
                    old = set(x.get("strategies", [x["strategy"]]))
                    if p["cooldown"] > mins and old & set(s["strategies"]):
                        recent.append(x)
                if recent:
                    continue
                s["id"] = len(log) + 1
                mid = send(fmt(s))
                if mid is None:
                    print("signal not delivered, will retry on the next run")
                    continue
                s["msg_id"] = mid or None
                s["time"] = now.isoformat()
                s["status"] = "open"
                s["hits"] = 0
                s["sl_now"] = s["sl"]
                log.append(s)
    finally:
        with open(LOG, "w") as f:
            json.dump(log, f, indent=1)


if __name__ == "__main__":
    main()
