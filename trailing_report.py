"""Run the full sweep for rules A-D and write trailing_grid.csv, trailing_events.csv, trailing_summary.txt.

Usage: python3 trailing_report.py <CSV_DIR> <OUT_DIR>
Runs trailing_validate.py first and refuses to continue unless a timezone rule fits all three anchors.
"""
import csv
import io
import os
import subprocess
import sys

import numpy as np

import engine as E
import trailing_test as T

csv_dir, out_dir = sys.argv[1:3]
os.makedirs(out_dir, exist_ok=True)

v = subprocess.run([sys.executable, "trailing_validate.py", csv_dir], capture_output=True, text=True)
print(v.stdout)
if v.returncode != 0:
    sys.exit("STOP: neither timezone rule aligns; not running the test.")
rule_used = "measured" if "ADOPTED: RULE Y" in v.stdout else "spec"
d = E.load(csv_dir, rule_used, exclude=[])
ev_t = [T.epoch(t) for t, _ in T.EVENTS]

# ---------- sweep ----------
results = {r: [] for r in "ABCD"}
for rule in "ABCD":
    for p in T.combos(rule):
        per = [T.run_event(d, t, rule, p) for t in ev_t]
        results[rule].append(dict(p=p, per=per, pess=T.stats(per, "pess"), opt=T.stats(per, "opt"),
                                  amb=sum(e["amb"] for e in per if e)))
    results[rule].sort(key=lambda r: (-r["pess"].get("avg_event", -1e9), -r["opt"].get("avg_event", -1e9)))
best = {r: results[r][0] for r in "ABCD"}
n_events = len([e for e in best["A"]["per"] if e])
fmt = lambda x, k=2: "" if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))) else f"{x:.{k}f}"
pf = lambda x: "inf" if isinstance(x, float) and np.isinf(x) else fmt(x)

# ---------- FILE 1: trailing_grid.csv ----------
grid_path = os.path.join(out_dir, "trailing_grid.csv")
cols = ["rule", "N", "D", "S", "T", "B", "M", "cost", "trades", "win_pct_pess", "avg_pips_per_event_pess", "total_pips_pess",
        "profit_factor_pess", "max_drawdown_pess", "t_stat_pess", "win_pct_opt", "avg_pips_per_event_opt", "total_pips_opt",
        "profit_factor_opt", "max_drawdown_opt", "t_stat_opt", "ambiguous_bars"]
with open(grid_path, "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(cols)
    for rule in "ABCD":
        for r in results[rule]:
            p, a, o = r["p"], r["pess"], r["opt"]
            w.writerow([rule] + [p.get(k, "") for k in ("N", "D", "S", "T", "B", "M", "cost")] +
                       [a.get("trades", 0), fmt(a.get("win"), 1), fmt(a.get("avg_event")), fmt(a.get("total"), 1), pf(a.get("pf")),
                        fmt(a.get("maxdd"), 1), fmt(a.get("t")), fmt(o.get("win"), 1), fmt(o.get("avg_event")), fmt(o.get("total"), 1),
                        pf(o.get("pf")), fmt(o.get("maxdd"), 1), fmt(o.get("t")), r["amb"]])

# ---------- FILE 2: trailing_events.csv ----------
ev_path = os.path.join(out_dir, "trailing_events.csv")
with open(ev_path, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["rule", "params", "date_utc", "release", "direction_filled", "entry_pips_from_ref", "max_favourable_excursion_pips",
                "captured_pips", "pct_of_move_captured", "exit_reason_pess", "exit_reason_opt", "result_pips_pess",
                "result_pips_opt", "ambiguous_bars"])
    for rule in "ABCD":
        b = best[rule]; ps = " ".join(f"{k}={v}" for k, v in b["p"].items())
        for (t, name), e in zip(T.EVENTS, b["per"]):
            if e is None:
                w.writerow([rule, ps, t, name, "NO DATA"] + [""] * 9); continue
            pp = e["pess_path"]
            if not e["filled"]:
                w.writerow([rule, ps, t, name, "-", "", "", "", "", "no fill", "no fill", "0.0", "0.0", e["amb"]]); continue
            cap = pp["gross"]
            w.writerow([rule, ps, t, name, e["side"], f"{b['p']['N']}", fmt(pp["mfe"], 1), fmt(cap, 1),
                        fmt(100 * cap / pp["mfe"], 0) if pp["mfe"] > 0 else "", pp["reason"], e["opt_path"]["reason"],
                        fmt(e["pess"], 1), fmt(e["opt"], 1), e["amb"]])

# ---------- FILE 3: trailing_summary.txt ----------
S = io.StringIO()
S.write("EUR/USD EVENT BREAKOUT - FOUR EXIT RULES - summary\n\n")
S.write("SAMPLE SIZE WARNING: 24 events is a small sample. Treat every number below as indicative, not proven.\n\n")
S.write("1) VALIDATION\n" + v.stdout.strip() + "\n\n")
S.write(f"Events with data: {n_events} of {len(T.EVENTS)}. Grid: " +
        ", ".join(f"rule {r} {len(results[r])} sets" for r in "ABCD") + f", total {sum(len(results[r]) for r in 'ABCD')}.\n")
S.write("Ranking: PESSIMISTIC average pips per event over all events (unfilled = 0).\n"
        "Ambiguity: every event run along two consistent intrabar paths (low-first, high-first); pessimistic = worse, optimistic = better.\n\n")


def row(r):
    p, a, o = r["p"], r["pess"], r["opt"]
    return (" ".join(f"{k}={v}" for k, v in p.items()) +
            f" | trades {a['trades']} | ambiguous {r['amb']} | win {a['win']:.0f}% | avg/event pess {a['avg_event']:+.2f} opt {o['avg_event']:+.2f}"
            f" | total pess {a['total']:+.1f} | PF {pf(a['pf'])} | maxDD {a['maxdd']:.1f} | t {a['t']:+.2f}")


S.write("2) TOP 5 PARAMETER SETS PER RULE\n")
for rule in "ABCD":
    S.write(f" Rule {rule}:\n")
    for r in results[rule][:5]:
        S.write("   " + row(r) + "\n")
S.write("\n3) BEST OF EACH RULE, SIDE BY SIDE\n")
S.write(f" {'rule':<5}{'params':<34}{'trades':>7}{'ambig':>7}{'win%':>6}{'avg pess':>10}{'avg opt':>9}{'total pess':>11}{'PF':>6}{'maxDD':>7}{'t':>7}\n")
for rule in "ABCD":
    r = best[rule]; a, o = r["pess"], r["opt"]
    S.write(f" {rule:<5}{' '.join(f'{k}={v}' for k, v in r['p'].items()):<34}{a['trades']:>7}{r['amb']:>7}{a['win']:>6.0f}"
            f"{a['avg_event']:>+10.2f}{o['avg_event']:>+9.2f}{a['total']:>+11.1f}{pf(a['pf']):>6}{a['maxdd']:>7.1f}{a['t']:>+7.2f}\n")

# best trailing set = better of best A and best B
bt = max((best["A"], best["B"]), key=lambda r: r["pess"]["avg_event"])
bt_rule = "A" if bt is best["A"] else "B"
fl = [e for e in bt["per"] if e and e["filled"]]
reasons = [e["pess_path"]["reason"] for e in fl]
S.write(f"\n4) BEST TRAILING SET (rule {bt_rule}, {' '.join(f'{k}={v}' for k, v in bt['p'].items())}), pessimistic path\n")
S.write(f"   trades {len(fl)}: trailed/stopped out {sum('stop' in x for x in reasons)} (of which in profit "
        f"{sum(1 for e in fl if 'stop' in e['pess_path']['reason'] and e['pess_path']['gross'] > 0)}), target {reasons.count('target')}, "
        f"time exit {reasons.count('time exit')}\n")
mfe = np.array([e["pess_path"]["mfe"] for e in fl]); cap = np.array([e["pess_path"]["gross"] for e in fl])
S.write(f"   average max favourable excursion (fill to minute M) {mfe.mean():.1f} pips vs average captured {cap.mean():+.1f} pips "
        f"(before cost) = {100 * cap.sum() / mfe.sum():.0f}% of the available move\n")

S.write("\n5) SLIPPAGE subtracted from every entry (pessimistic, after cost): avg pips per event\n")
S.write(f" {'rule':<6}{'0':>8}{'2':>8}{'5':>8}{'8':>8}\n")
for rule in "ABCD":
    tr = [e["pess"] for e in best[rule]["per"] if e and e["filled"]]
    S.write(f" {rule:<6}" + "".join(f"{(sum(tr) - s * len(tr)) / n_events:>+8.2f}" for s in (0, 2, 5, 8)) + "\n")

S.write("\n6) ROBUSTNESS AND PASS MARK (best set of each rule, pessimistic)\n")
for rule in "ABCD":
    r = best[rule]; ev = [e for e in r["per"] if e]; h = len(ev) // 2
    h1 = sum(e["pess"] for e in ev[:h]); h2 = sum(e["pess"] for e in ev[h:])
    pos = sum(x["pess"].get("avg_event", -1) > 0 for x in results[rule])
    neigh = []
    for k in r["p"]:
        vals = T.GRID[k]; i = vals.index(r["p"][k])
        for j in (i - 1, i + 1):
            if 0 <= j < len(vals):
                q = dict(r["p"]); q[k] = vals[j]
                m = next((x for x in results[rule] if x["p"] == q), None)
                if m:
                    neigh.append((k, vals[j], m["pess"]["avg_event"]))
    a = r["pess"]
    checks = {"at least 30 trades": a["trades"] >= 30, "positive on pessimistic": a["avg_event"] > 0, "|t| >= 2": abs(a["t"]) >= 2,
              "both halves positive": h1 > 0 and h2 > 0, "neighbouring grid cells positive": bool(neigh) and all(x[2] > 0 for x in neigh)}
    S.write(f" Rule {rule}: trades {a['trades']} | first half {h1:+.1f} / second half {h2:+.1f} pips | grid cells positive {pos} of {len(results[rule])}\n")
    S.write("   neighbours: " + ", ".join(f"{k}={vv}: {x:+.2f}" for k, vv, x in neigh) + "\n")
    S.write("   " + "; ".join(f"[{'x' if ok else ' '}] {c}" for c, ok in checks.items()) +
            f"  -> {'PASS' if all(checks.values()) else 'INCONCLUSIVE'}\n")
S.write("\n7) VERDICT\n   (written after the run, see the chat reply)\n")
sum_path = os.path.join(out_dir, "trailing_summary.txt")
open(sum_path, "w").write(S.getvalue())
print(S.getvalue())
for pth in (grid_path, ev_path, sum_path):
    print(os.path.abspath(pth))
