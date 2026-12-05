"""EUR/USD event breakout with four exit rules (A trailing, B trailing + target cap,
C breakeven then target, D fixed stop/target), on 1-minute HistData bid candles.

HOW AMBIGUITY IS HANDLED
A 1-minute candle only gives open, high, low, close: the order of the high and the low is unknown.
Every event is simulated twice, each time with ONE consistent path through EVERY candle:
    path L: open -> low -> high -> close      (price dips first)
    path H: open -> high -> low -> close      (price rises first)
Along a path, price moves in straight segments, so the order in which levels are touched is exact:
which entry order triggers first, whether the stop or target comes first, and how far a
trailing stop has moved before a dip arrives.
    PESSIMISTIC result = the worse of the two paths for that event
    OPTIMISTIC  result = the better of the two paths
An AMBIGUOUS candle: at every candle the other order is also tried from the SAME incoming state;
if the two orders end that candle differently (different side filled, exit vs no exit, different
exit price, or a different trailing-stop level) the candle is counted. Per event the larger of
the two paths' counts is reported.

ENTRY (identical for all rules)
  ref = CLOSE of the candle immediately before the release minute (nothing at or after it is used).
  BUY STOP at ref + N, SELL STOP at ref - N, live from the release minute. The first level the path
  touches fills AT that level; the other order is cancelled. A candle that OPENS beyond a level
  (a gap) still fills at the level, as the brief specifies; such gap fills are counted and reported.

EXITS (pips are measured in the trade's favour from the entry)
  A: stop starts at -D; stop = max(stop, best - D); exit on stop or at minute M.
  B: as A, plus exit at +T.
  C: stop at -S; once best >= +B the stop moves to 0 (entry) and stays; exit at +T, stop, or minute M.
  D: stop -S, target +T, exit at minute M.
  Minute M: exit at the close of the last candle that starts before release + M minutes.
  The stop never moves backwards. COST is charged once per completed trade.

Usage: python3 trailing_test.py <CSV_DIR> <OUT_DIR>      (writes the three report files)
"""
import csv
import datetime as dt
import itertools
import math
import os
import sys

import numpy as np

import engine as E

P = E.PIP
EVENTS = [
    ("2025-12-10 19:00", "FOMC"), ("2026-01-28 19:00", "FOMC"), ("2026-02-05 13:15", "ECB"),
    ("2026-02-11 13:30", "US payrolls (delayed January)"), ("2026-03-06 13:30", "US payrolls"),
    ("2026-03-18 18:00", "FOMC"), ("2026-03-19 13:15", "ECB"), ("2026-04-29 18:00", "FOMC"),
    ("2026-04-30 12:15", "ECB"), ("2026-06-11 12:15", "ECB (hiked)"), ("2026-06-17 18:00", "FOMC (Warsh's first meeting)"),
    ("2026-07-02 12:30", "US payrolls"), ("2026-07-14 12:30", "US CPI"), ("2026-07-23 12:15", "ECB"),
    ("2026-07-29 18:00", "FOMC"), ("2026-08-28 14:00", "Jackson Hole speech"), ("2026-09-04 12:30", "US payrolls"),
    ("2026-09-10 12:15", "ECB (hiked)"), ("2026-09-16 18:00", "FOMC (hiked)"), ("2026-10-02 12:30", "US payrolls"),
    ("2026-10-14 12:30", "US CPI"), ("2026-10-28 18:00", "FOMC"), ("2026-10-29 13:15", "ECB"),
    ("2026-11-05 12:00", "Bank of England"),
]
GRID = dict(N=[5, 8, 10, 12], D=[8, 10, 12, 15, 20, 25], S=[10, 15, 20], T=[30, 40, 60], B=[10, 15], M=[60, 120], cost=[0.8, 1.5])
RULE_PARAMS = {"A": ["N", "D", "M", "cost"], "B": ["N", "D", "T", "M", "cost"],
               "C": ["N", "S", "T", "B", "M", "cost"], "D": ["N", "S", "T", "M", "cost"]}


def epoch(s):
    return int((dt.datetime.strptime(s, "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds())


def combos(rule):
    keys = RULE_PARAMS[rule]
    for vals in itertools.product(*(GRID[k] for k in keys)):
        p = dict(zip(keys, vals))
        if "T" in p and (("S" in p and p["T"] <= p["S"]) or ("D" in p and p["T"] <= p["D"])):
            continue
        yield p


# ---------------- trade state machine along one intrabar path ----------------
def new_trade(rule, p):
    stop = -p["D"] if rule in ("A", "B") else -p["S"]
    tgt = p["T"] if rule in ("B", "C", "D") else None
    return dict(best=0.0, stop=float(stop), tgt=tgt, exit=None, reason=None)


def raise_stop(rule, p, tr):
    if rule in ("A", "B"):
        tr["stop"] = max(tr["stop"], tr["best"] - p["D"])
    elif rule == "C" and tr["best"] >= p["B"]:
        tr["stop"] = max(tr["stop"], 0.0)


def walk(rule, p, tr, pts):
    """Move the open trade along price points pts (in favourable pips). Stops at the first exit."""
    for k in range(1, len(pts)):
        x, y = pts[k - 1], pts[k]
        if y > x:                                       # favourable segment
            if tr["tgt"] is not None and y >= tr["tgt"]:
                tr["exit"], tr["reason"] = tr["tgt"], "target"; return
            tr["best"] = max(tr["best"], y); raise_stop(rule, p, tr)
        elif y < x:                                     # adverse segment
            if y <= tr["stop"]:
                lvl = tr["stop"]
                tr["exit"] = min(lvl, x)                # x < stop only for a gap at the candle open
                tr["reason"] = ("trailing stop" if rule in ("A", "B") and lvl > -p["D"] else
                                "breakeven stop" if rule == "C" and lvl == 0.0 else "stop"); return


def candle_points(o, h, l, c, order):
    return [o, l, h, c] if order == "L" else [o, h, l, c]


def step(state, rule, p, ref, candle, order):
    """Advance one candle along one intrabar order. state is copied, never mutated."""
    import copy
    st = copy.deepcopy(state)
    if st["done"]:
        return st
    o, h, l, c = candle
    pts = candle_points(o, h, l, c, order)
    if st["side"] is None:
        buy, sell = ref + p["N"] * P, ref - p["N"] * P
        for k, v in enumerate(pts):
            if v >= buy or v <= sell:
                st["side"] = 1 if v >= buy else -1
                st["entry"] = buy if st["side"] > 0 else sell       # fills AT the level
                st["gap"] = (k == 0)                                 # candle opened beyond the level
                st["tr"] = new_trade(rule, p)
                fav = [st["side"] * (q - st["entry"]) / P for q in pts]
                walk(rule, p, st["tr"], [0.0] + fav[max(k, 1):])     # rest of the path after the fill
                break
    else:
        walk(rule, p, st["tr"], [st["side"] * (q - st["entry"]) / P for q in pts])
    if st["tr"] is not None and st["tr"]["exit"] is not None:
        st["done"] = True
    return st


def signature(st):
    tr = st["tr"]
    # only state that changes the outcome: side filled, stop level (carries the trail / breakeven), exit
    return (st["side"], None if tr is None else (round(tr["stop"], 6), None if tr["exit"] is None else round(tr["exit"], 6), tr["reason"]))


def run_path(d, rel, last, ref, rule, p, order):
    """Simulate one event along one consistent intrabar order. At every candle the OTHER order is also
    tried from the same incoming state; if it ends the candle differently, the candle is AMBIGUOUS."""
    other = "H" if order == "L" else "L"
    st = dict(side=None, entry=None, tr=None, done=False, gap=False)
    amb = 0
    for i in range(rel, last + 1):
        candle = (d["o"][i], d["h"][i], d["l"][i], d["c"][i])
        a = step(st, rule, p, ref, candle, order)
        b = step(st, rule, p, ref, candle, other)
        if signature(a) != signature(b):
            amb += 1
        st = a
        if st["done"]:
            break
    if st["side"] is None:
        return dict(filled=False, side=None, gross=0.0, reason="no fill", mfe=0.0, gap=False, amb=amb)
    tr = st["tr"]
    if tr["exit"] is None:
        tr["exit"] = st["side"] * (d["c"][last] - st["entry"]) / P; tr["reason"] = "time exit"
    fill_i = rel   # MFE window: from the release minute (fill can only be at/after it) to minute M
    hh, ll = d["h"][fill_i:last + 1], d["l"][fill_i:last + 1]
    mfe = float((hh.max() - st["entry"]) / P if st["side"] > 0 else (st["entry"] - ll.min()) / P)
    return dict(filled=True, side="BUY" if st["side"] > 0 else "SELL", gross=float(tr["exit"]), reason=tr["reason"],
                mfe=max(mfe, 0.0), gap=st["gap"], amb=amb)


def run_event(d, t_rel, rule, p):
    ts = d["ts"]
    rel = int(np.searchsorted(ts, t_rel))
    if rel == 0 or rel >= len(ts) or ts[rel] - t_rel >= 60 or t_rel - ts[rel - 1] > 300:
        return None                                       # data gap around the release
    ref = d["c"][rel - 1]                                 # close of the candle BEFORE the release
    last = int(np.searchsorted(ts, t_rel + p["M"] * 60, side="left")) - 1
    L = run_path(d, rel, last, ref, rule, p, "L")
    H = run_path(d, rel, last, ref, rule, p, "H")
    rL = L["gross"] - p["cost"] if L["filled"] else 0.0
    rH = H["gross"] - p["cost"] if H["filled"] else 0.0
    pess, opt = (L, H) if rL <= rH else (H, L)
    return dict(filled=L["filled"] or H["filled"], pess=min(rL, rH), opt=max(rL, rH), pess_path=pess, opt_path=opt,
                side=pess["side"] if pess["side"] == opt["side"] else f"{pess['side'] or '-'} (pess) / {opt['side'] or '-'} (opt)",
                amb=max(L["amb"], H["amb"]), gap=L["gap"] or H["gap"])


def stats(per, key):
    ev = [e for e in per if e is not None]
    tr = [e[key] for e in ev if e["filled"]]
    if not tr:
        return dict(trades=0)
    a = np.array(tr)
    eq = np.cumsum([e[key] if e["filled"] else 0.0 for e in ev])
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    sd = a.std(ddof=1) if len(a) > 1 else float("nan")
    wins, losses = a[a > 0].sum(), -a[a < 0].sum()
    return dict(trades=len(a), win=100 * (a > 0).mean(), avg_event=a.sum() / len(ev), total=a.sum(),
                pf=(wins / losses if losses > 0 else float("inf")), maxdd=dd,
                t=(a.mean() / (sd / math.sqrt(len(a))) if len(a) > 1 and sd > 0 else float("nan")))
