"""Steps 2-7: run the event breakout sweep and write event_results.csv, parameter_grid.csv, summary.txt.

Usage: python3 event_breakout_report.py <CSV_DIR> <spec|measured> <OUT_DIR>
Refuses to run unless Step 1 passes (all three FOMC checks within 5 minutes) for the chosen rule.
"""
import csv
import datetime as dt
import io
import itertools
import os
import subprocess
import sys

import numpy as np

import engine as E
import event_breakout as B

csv_dir, tz_mode, out_dir = sys.argv[1:4]
os.makedirs(out_dir, exist_ok=True)

# ---------- Step 1 gate ----------
val = subprocess.run([sys.executable, "event_validate.py", csv_dir, tz_mode], capture_output=True, text=True).stdout
print(val)
if "MISALIGNED" in val:
    sys.exit("STOP: Step 1 failed for this timestamp rule; not running the test.")

d = E.load(csv_dir, tz_mode, exclude=[])
ev_t = [B.epoch(t) for t, _ in B.EVENTS]

# ---------- Step 5 sweep ----------
rows = []
for N, S, T, M, cost in itertools.product(B.GRID_N, B.GRID_S, B.GRID_T, B.GRID_M, B.COSTS):
    if T <= S:
        continue
    per = [B.run_event(d, t, N, S, T, M, cost) for t in ev_t]
    rows.append(dict(N=N, S=S, T=T, M=M, cost=cost, per=per, pess=B.stats(per, "pess"), opt=B.stats(per, "opt"),
                     amb=sum(e["amb"] for e in per if e)))
missing = [B.EVENTS[i][0] for i, e in enumerate(rows[0]["per"]) if e is None]
rows.sort(key=lambda r: (-r["pess"].get("avg_event", -1e9), -r["opt"].get("avg_event", -1e9)))
best = rows[0]
n_events = len([e for e in best["per"] if e])

f = lambda x, p=2: "" if x is None or (isinstance(x, float) and np.isnan(x)) else (f"{x:.{p}f}" if isinstance(x, float) else str(x))

# ---------- parameter_grid.csv (every combination) ----------
grid_path = os.path.join(out_dir, "parameter_grid.csv")
with open(grid_path, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["rank", "N", "S", "T", "M", "cost", "trades", "win_pct_pess", "avg_pips_per_event_pess", "total_pips_pess",
                "profit_factor_pess", "max_drawdown_pess", "t_stat_pess", "win_pct_opt", "avg_pips_per_event_opt",
                "total_pips_opt", "profit_factor_opt", "max_drawdown_opt", "t_stat_opt", "ambiguous_bars"])
    for k, r in enumerate(rows, 1):
        p, o = r["pess"], r["opt"]
        w.writerow([k, r["N"], r["S"], r["T"], r["M"], r["cost"], p.get("trades", 0),
                    f(p.get("win"), 1), f(p.get("avg_event")), f(p.get("total"), 1), f(p.get("pf")), f(p.get("maxdd"), 1), f(p.get("t")),
                    f(o.get("win"), 1), f(o.get("avg_event")), f(o.get("total"), 1), f(o.get("pf")), f(o.get("maxdd"), 1), f(o.get("t")),
                    r["amb"]])

# ---------- event_results.csv (part B, best set) ----------
ev_path = os.path.join(out_dir, "event_results.csv")
with open(ev_path, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["date_utc", "release", "direction_filled", "entry_pips_from_ref", "exit_reason_pess", "exit_reason_opt",
                "result_pips_pess", "result_pips_opt", "ambiguous_bars"])
    for (t, name), e in zip(B.EVENTS, best["per"]):
        if e is None:
            w.writerow([t, name, "NO DATA", "", "", "", "", "", ""]); continue
        w.writerow([t, name, e["side"], "" if e["entry_from_ref"] is None else f"{'+' if e['side']=='BUY' else '-' if e['side']=='SELL' else '+/-'}{e['entry_from_ref']}",
                    e["reason_p"], e["reason_o"], f"{e['pess']:.1f}" if e["filled"] else "0.0",
                    f"{e['opt']:.1f}" if e["filled"] else "0.0", e["amb"]])

# ---------- part D ----------
per = [e for e in best["per"] if e]
filled = [e for e in per if e["filled"]]
amb_entry = sum(e["side"].startswith("BOTH") for e in filled)
whip = sum(e["whipsaw"] for e in filled)
def reason_counts(key):
    c = {"target": 0, "stop": 0, "time": 0}
    for e in filled:
        r = e[key]
        for k in c:
            if k in r:
                c[k] += 1; break
    return c
rp, ro = reason_counts("reason_p"), reason_counts("reason_o")
slip_lines = []
for slip in (0, 2, 5, 8):
    for key in ("pess", "opt"):
        a = np.array([e[key] - slip for e in filled])
        slip_lines.append(f"  slippage {slip} pips, {key:4}: avg per trade {a.mean():+.2f} | avg per event {a.sum()/len(per):+.2f} | total {a.sum():+.1f}")

# robustness checks on the best set (pessimistic)
def cell(N, S, T, M, cost):
    for r in rows:
        if (r["N"], r["S"], r["T"], r["M"], r["cost"]) == (N, S, T, M, cost):
            return r
def nb(vals, v):
    i = vals.index(v); return [vals[j] for j in (i - 1, i + 1) if 0 <= j < len(vals)]
neigh = []
for dim, vals in (("N", B.GRID_N), ("S", B.GRID_S), ("T", B.GRID_T), ("M", B.GRID_M)):
    for v in nb(vals, best[dim]):
        k = dict(N=best["N"], S=best["S"], T=best["T"], M=best["M"], cost=best["cost"]); k[dim] = v
        c = cell(**k)
        if c:
            neigh.append((dim, v, c["pess"].get("avg_event", 0)))
half = len(per) // 2
h1 = sum(e["pess"] for e in per[:half] if e["filled"]); h2 = sum(e["pess"] for e in per[half:] if e["filled"])
pos_cells = sum(r["pess"].get("avg_event", -1) > 0 for r in rows)
pos_cells_c15 = sum(r["pess"].get("avg_event", -1) > 0 for r in rows if r["cost"] == 1.5)
p = best["pess"]
checks = {
    "at least 30 trades": p["trades"] >= 30,
    "positive on pessimistic": p["avg_event"] > 0,
    "|t| >= 2 (pessimistic)": abs(p["t"]) >= 2,
    "both halves of the event list positive (pessimistic)": h1 > 0 and h2 > 0,
    "plateau: every neighbouring grid cell positive (pessimistic)": all(x[2] > 0 for x in neigh),
}

top10 = io.StringIO()
top10.write("N | S | T | M | cost | trades | win% | avg pips/event | total pips | profit factor | max drawdown | t-stat | ambiguous bars   [pessimistic; optimistic avg in brackets]\n")
for r in rows[:10]:
    q, o = r["pess"], r["opt"]
    top10.write(f"{r['N']} | {r['S']} | {r['T']} | {r['M']} | {r['cost']} | {q['trades']} | {q['win']:.0f}% | {q['avg_event']:+.2f} ({o['avg_event']:+.2f}) | "
                f"{q['total']:+.1f} | {q['pf']:.2f} | {q['maxdd']:.1f} | {q['t']:+.2f} | {r['amb']}\n")

partB = io.StringIO()
partB.write("date | release | direction filled | entry pips from ref | exit reason (pess / opt) | result pips (pessimistic) | result pips (optimistic)\n")
for (t, name), e in zip(B.EVENTS, best["per"]):
    if e is None:
        partB.write(f"{t} | {name} | NO DATA\n"); continue
    partB.write(f"{t} | {name} | {e['side']} | {'' if e['entry_from_ref'] is None else e['entry_from_ref']} | {e['reason_p']} / {e['reason_o']} | "
                f"{e['pess'] if e['filled'] else 0.0:+.1f} | {e['opt'] if e['filled'] else 0.0:+.1f}\n")

summary = f"""EUR/USD EVENT BREAKOUT TEST - summary
Generated {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC from HistData.com 1-minute EUR/USD bid bars.
Timestamp rule used: {tz_mode} ({'UTC = file + 4h from the last Sunday of March to the last Sunday of October, else + 5h' if tz_mode == 'measured' else 'UTC = file + 5h always'}).

A) VALIDATION (Step 1)
{val.strip()}
The brief's rule (UTC = file + 5h always) put the two summer FOMC decisions exactly +60 min off, so the test was
NOT run on it. The measured rule above passes all three checks and is the one used throughout.

SAMPLE
Events: {n_events} with data{(' (missing: ' + ', '.join(missing) + ')') if missing else ''}. The brief's header says 22 events; it lists 24, all used.
Parameter sets tested: {len(rows)} (T <= S skipped), each run pessimistic and optimistic.
Ranking: by PESSIMISTIC average pips per event (unfilled events count as 0; all {n_events} events in the denominator).

B) PER-EVENT RESULTS, best set N={best['N']} S={best['S']} T={best['T']} M={best['M']} cost={best['cost']}
{partB.getvalue()}
C) TOP 10 PARAMETER SETS
{top10.getvalue()}
D) BEST SET DETAIL (N={best['N']} S={best['S']} T={best['T']} M={best['M']} cost={best['cost']})
  trades (events filled): {len(filled)} of {n_events}
  both levels touched in the same minute (ambiguous entry): {amb_entry}
  "filled both directions": impossible as specified (the second order is cancelled); events where price ALSO reached the
     cancelled order's level later within M minutes (whipsaw): {whip}
  exits, pessimistic: target {rp['target']} / stop {rp['stop']} / time {rp['time']}
  exits, optimistic:  target {ro['target']} / stop {ro['stop']} / time {ro['time']}
  ambiguous bars: {best['amb']}
  results after cost, with slippage subtracted from every entry:
{chr(10).join(slip_lines)}

ROBUSTNESS (best set, pessimistic)
  first half of events {h1:+.1f} pips, second half {h2:+.1f} pips
  neighbouring grid cells (one parameter moved one step), avg pips/event: {', '.join(f'{k}={v}: {x:+.2f}' for k, v, x in neigh)}
  grid cells positive on pessimistic: {pos_cells} of {len(rows)} (cost 1.5 only: {pos_cells_c15} of {len(rows)//2})
  pass mark: {'; '.join(f"[{'x' if ok else ' '}] {k}" for k, ok in checks.items())}
  verdict: {'PASS' if all(checks.values()) else 'INCONCLUSIVE'}
"""
sum_path = os.path.join(out_dir, "summary.txt")
with open(sum_path, "w") as fh:
    fh.write(summary)
print(summary)
for pth in (ev_path, grid_path, sum_path):
    print("saved", os.path.abspath(pth))
