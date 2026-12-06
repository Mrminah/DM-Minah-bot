from datetime import timedelta
import bot


def piv(c, k=2):
    raw = []
    for i in range(k, len(c) - k):
        w = c[i - k:i + k + 1]
        if c[i]["h"] == max(x["h"] for x in w):
            raw.append((i, "H", c[i]["h"]))
        if c[i]["l"] == min(x["l"] for x in w):
            raw.append((i, "L", c[i]["l"]))
    out = []
    for q in raw:
        if out and out[-1][1] == q[1]:
            more = q[2] >= out[-1][2] if q[1] == "H" else out[-1][2] >= q[2]
            if more:
                out[-1] = q
        else:
            out.append(q)
    return out


def mk(cx, side, sl, score):
    return bot.build(cx["name"], cx["p"], side, "Pattern", "x", cx["last"]["c"], sl,
                     cx["a"], score, cx["bias"], True, cx["ct"])


def gaps(ec, a):
    n = len(ec)
    out = []
    for i in range(n - 2, max(2, n - 40), -1):
        c1, c3 = ec[i - 2], ec[i]
        if c3["l"] > c1["h"] and c3["l"] - c1["h"] >= 0.2 * a:
            out.append((i, "bull", c3["l"], c1["h"]))
        elif c1["l"] > c3["h"] and c1["l"] - c3["h"] >= 0.2 * a:
            out.append((i, "bear", c1["l"], c3["h"]))
    return out


def turtle_soup(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    prev = ec[-21:-1]
    hh = max(x["h"] for x in prev)
    ll = min(x["l"] for x in prev)
    out = []
    if last["h"] > hh and hh > last["c"] and last["o"] > last["c"]:
        out.append(mk(cx, "SELL", last["h"] + 0.2 * a, 3 + (bias == "DOWN")))
    if ll > last["l"] and last["c"] > ll and last["c"] > last["o"]:
        out.append(mk(cx, "BUY", last["l"] - 0.2 * a, 3 + (bias == "UP")))
    return out


def crt(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    tm = timedelta(minutes=bot.MINS[cx["p"]["trend"]])
    rc = None
    for c in reversed(cx["tc"]):
        if last["t"] >= c["t"] + tm:
            rc = c
            break
    out = []
    if rc is None:
        return out
    if last["h"] > rc["h"] and rc["h"] > last["c"] and last["c"] > rc["l"] and last["o"] > last["c"]:
        out.append(mk(cx, "SELL", last["h"] + 0.2 * a, 3 + (bias == "DOWN")))
    if rc["l"] > last["l"] and last["c"] > rc["l"] and rc["h"] > last["c"] and last["c"] > last["o"]:
        out.append(mk(cx, "BUY", last["l"] - 0.2 * a, 3 + (bias == "UP")))
    return out


def po3(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    hr = last["t"].hour
    out = []
    if 7 > hr or hr >= 11:
        return out
    day = last["t"].date()
    asia = [x for x in ec if x["t"].date() == day and 7 > x["t"].hour]
    if 0.7 * 420 / bot.MINS[cx["p"]["entry"]] > len(asia):
        return out
    ah = max(x["h"] for x in asia)
    al = min(x["l"] for x in asia)
    if last["h"] > ah and ah > last["c"] and last["o"] > last["c"]:
        out.append(mk(cx, "SELL", last["h"] + 0.2 * a, 3 + (bias == "DOWN")))
    if al > last["l"] and last["c"] > al and last["c"] > last["o"]:
        out.append(mk(cx, "BUY", last["l"] - 0.2 * a, 3 + (bias == "UP")))
    return out


def fvg(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    n = len(ec)
    out = []
    for i, kind, top, bottom in gaps(ec, a):
        after = ec[i + 1:n - 1]
        if kind == "bull" and bias == "UP":
            if all(x["l"] > top for x in after) and top >= last["l"] and last["c"] > bottom and last["c"] > last["o"]:
                out.append(mk(cx, "BUY", min(last["l"], bottom) - 0.2 * a, 4))
                break
        if kind == "bear" and bias == "DOWN":
            if all(bottom > x["h"] for x in after) and last["h"] >= bottom and top > last["c"] and last["o"] > last["c"]:
                out.append(mk(cx, "SELL", max(last["h"], top) + 0.2 * a, 4))
                break
    return out


def ifvg(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    n = len(ec)
    out = []
    for i, kind, top, bottom in gaps(ec, a):
        after = ec[i + 1:n - 1]
        if kind == "bear":
            j = next((q for q, x in enumerate(after) if x["c"] > top), None)
            if j is not None and all(x["c"] > bottom for x in after[j:]):
                if top >= last["l"] and last["c"] > top and last["c"] > last["o"]:
                    out.append(mk(cx, "BUY", min(last["l"], bottom) - 0.2 * a, 3 + (bias == "UP")))
                    break
        else:
            j = next((q for q, x in enumerate(after) if bottom > x["c"]), None)
            if j is not None and all(top > x["c"] for x in after[j:]):
                if last["h"] >= bottom and bottom > last["c"] and last["o"] > last["c"]:
                    out.append(mk(cx, "SELL", max(last["h"], top) + 0.2 * a, 3 + (bias == "DOWN")))
                    break
    return out


def order_block(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    n = len(ec)
    out = []
    for k in range(n - 5, max(1, n - 45), -1):
        ob = ec[k]
        imp = ec[k + 1:k + 4]
        if bias == "UP" and ob["o"] > ob["c"]:
            up = max(x["h"] for x in imp) - ob["h"]
            if up >= a and any(x["c"] > ob["h"] for x in imp):
                if all(x["l"] > ob["h"] for x in ec[k + 4:n - 1]) and ob["h"] >= last["l"] and last["c"] > ob["l"] and last["c"] > last["o"]:
                    out.append(mk(cx, "BUY", min(last["l"], ob["l"]) - 0.2 * a, 4))
                    break
        if bias == "DOWN" and ob["c"] > ob["o"]:
            dn = ob["l"] - min(x["l"] for x in imp)
            if dn >= a and any(ob["l"] > x["c"] for x in imp):
                if all(ob["l"] > x["h"] for x in ec[k + 4:n - 1]) and last["h"] >= ob["l"] and ob["h"] > last["c"] and last["o"] > last["c"]:
                    out.append(mk(cx, "SELL", max(last["h"], ob["h"]) + 0.2 * a, 4))
                    break
    return out


def quasimodo(cx, ec):
    last, a = cx["last"], cx["a"]
    pv = cx["pv"]
    n = len(ec)
    out = []
    for s in range(len(pv) - 4, max(-1, len(pv) - 8), -1):
        (i0, t0, v0), (i1, t1, v1), (i2, t2, v2), (i3, t3, v3) = pv[s:s + 4]
        if n - 60 > i3:
            continue
        post = ec[i3 + 1:n - 1]
        if t0 == "L" and v3 > v1 and v2 > v0 and any(v2 > x["c"] for x in post):
            if last["h"] >= v1 - 0.1 * a and v1 > last["c"] and last["o"] > last["c"] and v3 > last["h"]:
                out.append(mk(cx, "SELL", v3 + 0.2 * a, 4))
                break
        if t0 == "H" and v1 > v3 and v0 > v2 and any(x["c"] > v2 for x in post):
            if v1 + 0.1 * a >= last["l"] and last["c"] > v1 and last["c"] > last["o"] and last["l"] > v3:
                out.append(mk(cx, "BUY", v3 - 0.2 * a, 4))
                break
    return out


def double_tb(cx, ec):
    last, a = cx["last"], cx["a"]
    pv = cx["pv"]
    n = len(ec)
    prev = ec[-2]
    out = []
    for s in range(len(pv) - 3, max(-1, len(pv) - 6), -1):
        (i0, t0, v0), (i1, t1, v1), (i2, t2, v2) = pv[s:s + 3]
        if n - 40 > i2:
            continue
        if t0 == "H" and 0.4 * a >= abs(v0 - v2) and min(v0, v2) - v1 >= 1.5 * a:
            if v1 > last["c"] and prev["c"] >= v1 and last["o"] > last["c"]:
                out.append(mk(cx, "SELL", max(v0, v2) + 0.2 * a, 4))
                break
        if t0 == "L" and 0.4 * a >= abs(v0 - v2) and v1 - max(v0, v2) >= 1.5 * a:
            if last["c"] > v1 and v1 >= prev["c"] and last["c"] > last["o"]:
                out.append(mk(cx, "BUY", min(v0, v2) - 0.2 * a, 4))
                break
    return out


def head_shoulders(cx, ec):
    last, a = cx["last"], cx["a"]
    pv = cx["pv"]
    n = len(ec)
    prev = ec[-2]
    out = []
    for s in range(len(pv) - 5, max(-1, len(pv) - 8), -1):
        (i0, t0, v0), (i1, t1, v1), (i2, t2, v2), (i3, t3, v3), (i4, t4, v4) = pv[s:s + 5]
        if n - 50 > i4:
            continue
        if t0 == "H" and v2 > v0 and v2 > v4 and a >= abs(v0 - v4):
            neck = min(v1, v3)
            if v2 - neck >= 1.5 * a and neck > last["c"] and prev["c"] >= neck and last["o"] > last["c"]:
                out.append(mk(cx, "SELL", v4 + 0.2 * a, 4))
                break
        if t0 == "L" and v0 > v2 and v4 > v2 and a >= abs(v0 - v4):
            neck = max(v1, v3)
            if neck - v2 >= 1.5 * a and last["c"] > neck and neck >= prev["c"] and last["c"] > last["o"]:
                out.append(mk(cx, "BUY", v4 - 0.2 * a, 4))
                break
    return out


def supply_demand(cx, ec):
    last, a, bias = cx["last"], cx["a"], cx["bias"]
    n = len(ec)
    out = []
    for k in range(n - 4, max(1, n - 50), -1):
        b = ec[k]
        imp = ec[k + 1]
        if 0.8 * a >= b["h"] - b["l"]:
            if bias == "UP" and imp["c"] - imp["o"] >= 1.2 * a and imp["c"] > b["h"]:
                if all(x["l"] > b["h"] for x in ec[k + 2:n - 1]) and b["h"] >= last["l"] and last["c"] > b["l"] and last["c"] > last["o"]:
                    out.append(mk(cx, "BUY", min(last["l"], b["l"]) - 0.2 * a, 4))
                    break
            if bias == "DOWN" and imp["o"] - imp["c"] >= 1.2 * a and b["l"] > imp["c"]:
                if all(b["l"] > x["h"] for x in ec[k + 2:n - 1]) and last["h"] >= b["l"] and b["h"] > last["c"] and last["o"] > last["c"]:
                    out.append(mk(cx, "SELL", max(last["h"], b["h"]) + 0.2 * a, 4))
                    break
    return out


def liq(cx, ec):
    out = []
    for s in bot.analyse(cx["name"], cx["p"], ec, cx["tc"], "old"):
        if s["kind"] == "Reversal":
            out.append(dict(s))
    return out


DETECTORS = [("Turtle Soup", turtle_soup), ("CRT", crt), ("PO3", po3),
             ("FVG", fvg), ("IFVG", ifvg), ("Order Block", order_block),
             ("Quasimodo", quasimodo), ("Double Top/Bottom", double_tb),
             ("Head & Shoulders", head_shoulders), ("Supply & Demand", supply_demand),
             ("Liquidity Sweep", liq)]
LABELS = [l for l, _ in DETECTORS] + ["ICT", "SMC"]
SMC_SET = ["Order Block", "FVG", "IFVG", "Quasimodo", "Liquidity Sweep", "Turtle Soup"]
ICT_SET = ["Turtle Soup", "CRT", "PO3", "FVG", "IFVG", "Order Block"]


def detect_all(name, p, ec, tc):
    last = ec[-1]
    bias, struct = bot.trend(tc)
    cx = {"name": name, "p": p, "last": last, "a": bot.atr(ec), "bias": bias,
          "struct": struct, "tc": tc, "pv": piv(ec),
          "ct": (last["t"] + timedelta(minutes=bot.MINS[p["entry"]])).strftime("%H:%M")}
    found = {}
    for label, fn in DETECTORS:
        found[label] = [s for s in fn(cx, ec) if s]
        for s in found[label]:
            s["strategy"] = label
    hr = last["t"].hour
    kz = (10 > hr >= 7) or (15 > hr >= 12)
    for conf, members, need_kz in (("SMC", SMC_SET, False), ("ICT", ICT_SET, True)):
        found[conf] = []
        if need_kz and not kz:
            continue
        for side in ("BUY", "SELL"):
            hit = [s for m in members for s in found[m] if s["side"] == side]
            if len(hit) >= 2:
                s = dict(hit[0])
                s["strategy"] = conf
                found[conf].append(s)
    return found
