"""EUR/USD event breakout straddle test (steps 2-6 of the brief).

NOT TO BE RUN until Step 1 (event_validate.py) passes for the chosen timestamp rule.

Per event and parameter set (N trigger, S stop, T target, M minutes, COST):
  * ref = CLOSE of the minute bar immediately before the release minute (no look-ahead).
  * BUY STOP at ref + N pips, SELL STOP at ref - N pips, from the release minute onward.
  * First level touched fills AT that level; the other order is cancelled.
    Both levels touched in one bar -> AMBIGUOUS entry: pessimistic takes the side that then does
    worse, optimistic the side that does better (both sides are simulated).
  * After the fill: stop S, target T from the entry.
    - Stop and target both touched in one later bar -> AMBIGUOUS exit (pess = stop, opt = target).
    - The fill bar itself: whatever it touched after the fill cannot be ordered against the fill,
      so a stop/target touch in the fill bar is also AMBIGUOUS (pess = stop if touched,
      opt = target if touched).
  * No exit within M minutes of the release -> exit at the close of minute M.
  * Result = pips - COST (once per completed trade). Unfilled event = no trade, 0 pips.
  * Bid-only data: COST stands in for the spread; slippage is reported separately (part D).

Usage: python3 event_breakout.py <CSV_DIR> <spec|measured> <OUT_PREFIX>
"""
import csv
import datetime as dt
import itertools
import math
import sys

import numpy as np

import engine as E

EVENTS = [
    ("2025-12-10 19:00", "FOMC"), ("2026-01-28 19:00", "FOMC"), ("2026-02-05 13:15", "ECB"),
    ("2026-02-11 13:30", "US payrolls (delayed Jan)"), ("2026-03-06 13:30", "US payrolls"),
    ("2026-03-18 18:00", "FOMC"), ("2026-03-19 13:15", "ECB"), ("2026-04-29 18:00", "FOMC"),
    ("2026-04-30 12:15", "ECB"), ("2026-06-11 12:15", "ECB (hiked)"), ("2026-06-17 18:00", "FOMC (Warsh first)"),
    ("2026-07-02 12:30", "US payrolls"), ("2026-07-14 12:30", "US CPI"), ("2026-07-23 12:15", "ECB"),
    ("2026-07-29 18:00", "FOMC"), ("2026-08-28 14:00", "Jackson Hole"), ("2026-09-04 12:30", "US payrolls"),
    ("2026-09-10 12:15", "ECB (hiked)"), ("2026-09-16 18:00", "FOMC (hiked)"), ("2026-10-02 12:30", "US payrolls"),
    ("2026-10-14 12:30", "US CPI"), ("2026-10-28 18:00", "FOMC"), ("2026-10-29 13:15", "ECB"),
    ("2026-11-05 12:00", "Bank of England"),
]
GRID_N = [3, 5, 8, 10]
GRID_S = [6, 8, 10, 15, 20]
GRID_T = [15, 20, 30, 40, 60]
GRID_M = [30, 60, 120]
COSTS = [0.8, 1.5]
P = E.PIP


def epoch(s):
    return int((dt.datetime.strptime(s, "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds())


def manage(d, side, entry, fill_i, last_i, S, T):
    """After a fill at `entry` in bar fill_i: returns (pess_pips, opt_pips, pess_reason, opt_reason, n_ambiguous)."""
    stop = entry - side * S * P
    tgt = entry + side * T * P
    amb = 0
    res = {}
    for mode in ("pess", "opt"):
        out = None
        for i in range(fill_i, last_i + 1):
            hi, lo = d["h"][i], d["l"][i]
            hit_s = lo <= stop if side > 0 else hi >= stop
            hit_t = hi >= tgt if side > 0 else lo <= tgt
            if i == fill_i:
                # A stop/target touch in the fill bar may have happened BEFORE the fill (then it does
                # not count) or after it. Pessimistic: a stop touch counts, a target touch does not.
                # Optimistic: a target touch counts, a stop touch does not.
                if hit_s or hit_t:
                    if mode == "pess":
                        amb += 1
                    if mode == "pess" and hit_s:
                        out = (-S, "stop (fill bar, ambiguous)")
                    elif mode == "opt" and hit_t:
                        out = (T, "target (fill bar, ambiguous)")
                    # otherwise: ignore the touch and keep walking forward
            elif hit_s and hit_t:
                if mode == "pess":
                    amb += 1
                out = (-S, "stop (ambiguous)") if mode == "pess" else (T, "target (ambiguous)")
            elif hit_s:
                out = (-S, "stop")
            elif hit_t:
                out = (T, "target")
            if out:
                break
        if out is None:
            out = (side * (d["c"][last_i] - entry) / P, "time")
        res[mode] = out
    return res["pess"][0], res["opt"][0], res["pess"][1], res["opt"][1], amb


def run_event(d, t_rel, N, S, T, M, cost):
    ts = d["ts"]
    rel = int(np.searchsorted(ts, t_rel))                       # first bar at/after the release
    if rel == 0 or ts[rel] - t_rel >= 60 or t_rel - ts[rel - 1] > 300:
        return None                                              # data gap around the release
    ref = d["c"][rel - 1]                                        # close of the bar before release
    last = int(np.searchsorted(ts, t_rel + M * 60, side="left")) - 1  # last bar inside M minutes
    buy, sell = ref + N * P, ref - N * P
    for i in range(rel, last + 1):
        up, dn = d["h"][i] >= buy, d["l"][i] <= sell
        if not (up or dn):
            continue
        both_levels_later = False
        if up and dn:                                            # AMBIGUOUS entry
            a = manage(d, +1, buy, i, last, S, T)
            b = manage(d, -1, sell, i, last, S, T)
            pess = min((a[0], "BUY", a[2]), (b[0], "SELL", b[2]))
            opt = max((a[1], "BUY", a[3]), (b[1], "SELL", b[3]))
            return dict(filled=True, side="BOTH (ambiguous)", entry_from_ref=N, amb=1 + a[4] + b[4],
                        pess=pess[0] - cost, opt=opt[0] - cost, reason_p=f"{pess[1]} {pess[2]}",
                        reason_o=f"{opt[1]} {opt[2]}", whipsaw=True)
        side = 1 if up else -1
        entry = buy if up else sell
        p, o, rp, ro, amb = manage(d, side, entry, i, last, S, T)
        # whipsaw = the cancelled side's level was also reached later inside M minutes
        if side > 0:
            both_levels_later = bool((d["l"][i + 1:last + 1] <= sell).any())
        else:
            both_levels_later = bool((d["h"][i + 1:last + 1] >= buy).any())
        return dict(filled=True, side="BUY" if up else "SELL", entry_from_ref=N, amb=amb,
                    pess=p - cost, opt=o - cost, reason_p=rp, reason_o=ro, whipsaw=both_levels_later)
    return dict(filled=False, side="-", entry_from_ref=None, amb=0, pess=0.0, opt=0.0,
                reason_p="no fill", reason_o="no fill", whipsaw=False)


def stats(per_event, key):
    trades = [e[key] for e in per_event if e and e["filled"]]
    n_ev = len([e for e in per_event if e])
    if not trades:
        return dict(trades=0)
    a = np.array(trades)
    wins, losses = a[a > 0].sum(), -a[a < 0].sum()
    eq = np.cumsum([e[key] if e and e["filled"] else 0.0 for e in per_event])
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    sd = a.std(ddof=1) if len(a) > 1 else float("nan")
    return dict(trades=len(a), win=100 * (a > 0).mean(), avg_event=a.sum() / n_ev, avg_trade=a.mean(),
                total=a.sum(), pf=(wins / losses if losses > 0 else float("inf")), maxdd=dd,
                t=(a.mean() / (sd / math.sqrt(len(a))) if len(a) > 1 and sd > 0 else float("nan")))


if __name__ == "__main__":
    csv_dir, tz_mode, out = sys.argv[1:4]
    d = E.load(csv_dir, tz_mode, exclude=[])
    rows = []
    for N, S, T, M, cost in itertools.product(GRID_N, GRID_S, GRID_T, GRID_M, COSTS):
        if T <= S:
            continue
        per = [run_event(d, epoch(t), N, S, T, M, cost) for t, _ in EVENTS]
        sp, so = stats(per, "pess"), stats(per, "opt")
        rows.append(dict(N=N, S=S, T=T, M=M, cost=cost, per=per, pess=sp, opt=so,
                         amb=sum(e["amb"] for e in per if e)))
    rows.sort(key=lambda r: -r["pess"].get("avg_event", -1e9))   # ranked on the PESSIMISTIC result
    with open(out + "_grid.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["N", "S", "T", "M", "cost", "trades", "win%_pess", "avg_per_event_pess", "avg_per_event_opt",
                    "total_pess", "total_opt", "pf_pess", "maxdd_pess", "t_pess", "ambiguous_bars"])
        for r in rows:
            p, o = r["pess"], r["opt"]
            w.writerow([r["N"], r["S"], r["T"], r["M"], r["cost"], p.get("trades", 0), f"{p.get('win', 0):.0f}",
                        f"{p.get('avg_event', 0):.2f}", f"{o.get('avg_event', 0):.2f}", f"{p.get('total', 0):.1f}",
                        f"{o.get('total', 0):.1f}", f"{p.get('pf', 0):.2f}", f"{p.get('maxdd', 0):.1f}",
                        f"{p.get('t', float('nan')):.2f}", r["amb"]])
    print(f"{len(rows)} parameter sets x {len(EVENTS)} events written to {out}_grid.csv")
