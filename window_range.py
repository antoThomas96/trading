"""EUR/USD low-to-high range inside a fixed daily clock window (default 06:00-22:00 UAE time).

UAE is UTC+4 all year (no daylight saving), so 06:00-22:00 UAE = 02:00-18:00 UTC.
For each weekday (Mon-Fri) date: lowest low and highest high of the 1-minute bars inside the
window, plus open (first bar) and close (last bar). Days with < 600 of the 960 minutes present are
skipped when < 60% of the window minutes are present (holidays, half days); Feb-Jul 2023 is excluded by engine.EXCLUDE (data holes).

Usage: python3 window_range.py <CSV_DIR> <OUT_CSV> <OUT_PNG> [START_HH] [END_HH] [UTC_OFFSET] [LABEL]
"""
import csv
import datetime as dt
import sys

import numpy as np

import engine as E

BIN = 10
csv_dir, out_csv, out_png = sys.argv[1:4]
START, END, OFF = (int(x) for x in (sys.argv[4:7] if len(sys.argv) > 6 else (6, 22, 4)))
LABEL = sys.argv[7] if len(sys.argv) > 7 else "UAE"

d = E.load(csv_dir, "measured")
local = d["ts"] + OFF * 3600                       # local wall-clock seconds
lday = local // 86400
lmin = (local % 86400) // 60
inwin = (lmin >= START * 60) & (lmin < END * 60)
idx = np.where(inwin)[0]
rows = []
starts = idx[np.r_[0, np.where(np.diff(lday[idx]) != 0)[0] + 1]]
for s in starts:
    sel = idx[lday[idx] == lday[s]]
    day = dt.date(1970, 1, 1) + dt.timedelta(days=int(lday[s]))
    if day.weekday() > 4 or len(sel) < 0.6 * (END - START) * 60:
        continue
    hi_i = sel[np.argmax(d["h"][sel])]; lo_i = sel[np.argmin(d["l"][sel])]
    rows.append(dict(date=day.isoformat(), weekday=day.strftime("%a"),
                     open=d["o"][sel[0]], close=d["c"][sel[-1]], high=d["h"][hi_i], low=d["l"][lo_i],
                     range_pips=(d["h"][hi_i] - d["l"][lo_i]) / E.PIP,
                     open_close_pips=(d["c"][sel[-1]] - d["o"][sel[0]]) / E.PIP,
                     high_time=E.utc(d["ts"][hi_i] + OFF * 3600).strftime("%H:%M"),
                     low_time=E.utc(d["ts"][lo_i] + OFF * 3600).strftime("%H:%M"),
                     minutes=len(sel)))

with open(out_csv, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["date", "weekday", f"open_{START:02d}00_{LABEL}", f"close_{END:02d}00_{LABEL}", "high", f"high_time_{LABEL}",
                "low", f"low_time_{LABEL}", "range_pips", "open_close_pips", "minute_bars"])
    for r in rows:
        w.writerow([r["date"], r["weekday"], f"{r['open']:.5f}", f"{r['close']:.5f}", f"{r['high']:.5f}", r["high_time"],
                    f"{r['low']:.5f}", r["low_time"], f"{r['range_pips']:.1f}", f"{r['open_close_pips']:.1f}", r["minutes"]])

rng = np.array([r["range_pips"] for r in rows]); n = len(rows)
edges = np.arange(np.floor(rng.min() / BIN) * BIN, np.ceil(rng.max() / BIN) * BIN + BIN, BIN)
cnt, _ = np.histogram(rng, edges); mode_i = int(np.argmax(cnt))
modes = [i for i in range(len(cnt)) if cnt[i] == cnt[mode_i]]   # ties are all highlighted
print(f"window {START:02d}:00-{END:02d}:00 {LABEL} (UTC{OFF:+d}); days {n} ({rows[0]['date']} .. {rows[-1]['date']})")
print(f"range: min {rng.min():.1f}, 25th {np.percentile(rng,25):.1f}, median {np.median(rng):.1f}, mean {rng.mean():.1f}, 75th {np.percentile(rng,75):.1f}, 90th {np.percentile(rng,90):.1f}, max {rng.max():.1f}")
print("most common: " + " and ".join(f"{edges[i]:.0f}-{edges[i+1]:.0f}" for i in modes) + f" = {cnt[mode_i]} days each ({100*cnt[mode_i]/n:.1f}%)")
cum = 0
for e, k in zip(edges[:-1], cnt):
    cum += k; print(f"  {e:>4.0f}-{e+BIN:<4.0f} {k:>4} {100*k/n:5.1f}%  cum {100*cum/n:5.1f}%")
for r in sorted(rows, key=lambda r: r["range_pips"])[:3]: print("smallest", r["date"], r["weekday"], round(r["range_pips"], 1))
for r in sorted(rows, key=lambda r: -r["range_pips"])[:6]: print("largest", r["date"], r["weekday"], round(r["range_pips"], 1))
wd = {}
for r in rows: wd.setdefault(r["weekday"], []).append(r["range_pips"])
print("median by weekday:", {k: round(float(np.median(v)), 1) for k, v in wd.items()})
yr = {}
for r in rows: yr.setdefault(r["date"][:4], []).append(r["range_pips"])
print("median by year:", {k: round(float(np.median(v)), 1) for k, v in sorted(yr.items())})
hh = lambda t: int(t[:2])
import collections
print("hour of day HIGH (local):", dict(sorted(collections.Counter(hh(r["high_time"]) for r in rows).items())))
print("hour of day LOW  (local):", dict(sorted(collections.Counter(hh(r["low_time"]) for r in rows).items())))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
INK, INK2, GRID, BASE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, BLUE_LIGHT = "#257de0", "#9dc8f7"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
                     "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
fig, ax = plt.subplots(figsize=(11, 5.6), dpi=150)
fig.patch.set_facecolor("#ffffff"); ax.set_facecolor("#ffffff")
for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
ax.spines["bottom"].set_color(BASE)
ax.grid(axis="y", color=GRID, linewidth=0.8); ax.set_axisbelow(True); ax.tick_params(length=0)
ax.bar(edges[:-1] + BIN / 2, cnt, width=BIN - 1.2, color=[BLUE if i in modes else BLUE_LIGHT for i in range(len(cnt))])
med = np.median(rng)
ax.axvline(med, color=INK2, lw=1, ls=(0, (3, 3)))
ax.text(med + 1.5, cnt[mode_i] * 1.02, f"median {med:.0f} pips", color=INK2, fontsize=9, ha="left", va="bottom")
if len(modes) == 1:
    note = f"Most days: {edges[mode_i]:.0f}-{edges[mode_i+1]:.0f} pips\n{cnt[mode_i]} days ({100*cnt[mode_i]/n:.0f}%)"
else:
    note = ("Most days (tie): " + " and ".join(f"{edges[i]:.0f}-{edges[i+1]:.0f}" for i in modes) +
            f" pips\n{cnt[mode_i]} days each; together {len(modes)*cnt[mode_i]} days ({100*len(modes)*cnt[mode_i]/n:.0f}%)")
ax.annotate(note,
            (edges[modes[-1]] + BIN / 2 + 4, cnt[mode_i]), xytext=(edges[modes[-1]] + 8 * BIN, cnt[mode_i] * 0.85),
            color=INK, fontsize=10, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
ax.set_ylim(0, cnt[mode_i] * 1.12)
ax.set_title(f"EUR/USD: low-to-high range from {START:02d}:00 to {END:02d}:00 {LABEL} time, {n} weekdays", loc="left", fontsize=12, color=INK, pad=12)
ax.set_xlabel(f"Highest minus lowest price between {START:02d}:00 and {END:02d}:00 {LABEL}, pips (10-pip buckets)"); ax.set_ylabel("Number of days")
ax.set_xlim(0, edges[-1]); ax.set_xticks(np.arange(0, edges[-1] + 1, 20))
fig.text(0.01, 0.01, f"Source: HistData.com EUR/USD 1-minute bid prices, {rows[0]['date']} to {rows[-1]['date']}. "
         f"{START:02d}:00-{END:02d}:00 {LABEL} = {(START-OFF)%24:02d}:00-{(END-OFF)%24:02d}:00 UTC. Feb-Jul 2023 (data holes) and half days excluded.", color=INK2, fontsize=8)
fig.tight_layout(rect=(0, 0.03, 1, 1))
fig.savefig(out_png, facecolor="#ffffff")
print("saved", out_png)
