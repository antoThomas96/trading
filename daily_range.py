"""Distribution of the EUR/USD daily range (lowest low to highest high of each trading day).
Reads the day list written by daily_open_close.py (same days: 17:00-17:00 New York, Feb-Jul 2023
and half days excluded).

Usage: python3 daily_range.py <DAYS_CSV> <OUT_PNG>
"""
import csv
import sys

import numpy as np

BIN = 10

days_csv, out_png = sys.argv[1:3]
rows = list(csv.DictReader(open(days_csv)))
rng = np.array([float(r["day_high_low_range_pips"]) for r in rows])
oc = np.array([float(r["abs_change_pips"]) for r in rows])
lo_edge = np.floor(rng.min() / BIN) * BIN
edges = np.arange(lo_edge, np.ceil(rng.max() / BIN) * BIN + BIN, BIN)
cnt, _ = np.histogram(rng, edges)
mode_i = int(np.argmax(cnt))
n = len(rows)
print(f"days: {n} ({rows[0]['date']} .. {rows[-1]['date']})")
print(f"range: min {rng.min():.1f}, median {np.median(rng):.1f}, mean {rng.mean():.1f}, 25th {np.percentile(rng,25):.1f}, 75th {np.percentile(rng,75):.1f}, 90th {np.percentile(rng,90):.1f}, max {rng.max():.1f}")
print(f"most common: {edges[mode_i]:.0f}-{edges[mode_i+1]:.0f} pips = {cnt[mode_i]} days ({100*cnt[mode_i]/n:.1f}%)")
print(f"open-close as % of range: median {np.median(100*oc/rng):.0f}%")
cum = 0
for e, k in zip(edges[:-1], cnt):
    cum += k
    print(f"  {e:>4.0f}-{e+BIN:<4.0f} {k:>4} {100*k/n:5.1f}%  cum {100*cum/n:5.1f}%")
for r in sorted(rows, key=lambda r: float(r["day_high_low_range_pips"]))[:5]:
    print("smallest", r["date"], r["weekday"], r["day_high_low_range_pips"])
for r in sorted(rows, key=lambda r: -float(r["day_high_low_range_pips"]))[:8]:
    print("largest", r["date"], r["weekday"], r["day_high_low_range_pips"], r["change_pips"])
wd = {}
for r in rows:
    wd.setdefault(r["weekday"], []).append(float(r["day_high_low_range_pips"]))
print("median by weekday:", {k: round(float(np.median(v)), 1) for k, v in wd.items()})
yr = {}
for r in rows:
    yr.setdefault(r["date"][:4], []).append(float(r["day_high_low_range_pips"]))
print("median by year:", {k: round(float(np.median(v)), 1) for k, v in sorted(yr.items())})

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
INK, INK2, GRID, BASE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
BLUE, BLUE_LIGHT = "#257de0", "#9dc8f7"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
                     "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
fig, ax = plt.subplots(figsize=(11, 5.6), dpi=150)
fig.patch.set_facecolor("#ffffff"); ax.set_facecolor("#ffffff")
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.spines["bottom"].set_color(BASE)
ax.grid(axis="y", color=GRID, linewidth=0.8); ax.set_axisbelow(True); ax.tick_params(length=0)
ax.bar(edges[:-1] + BIN / 2, cnt, width=BIN - 1.2, color=[BLUE if i == mode_i else BLUE_LIGHT for i in range(len(cnt))])
med = np.median(rng)
ax.axvline(med, color=INK2, lw=1, ls=(0, (3, 3)))
ax.text(med - 1.5, cnt[mode_i] * 1.02, f"median {med:.0f} pips", color=INK2, fontsize=9, ha="right", va="bottom")
ax.annotate(f"Most days: {edges[mode_i]:.0f}-{edges[mode_i+1]:.0f} pips\n{cnt[mode_i]} days ({100*cnt[mode_i]/n:.0f}%)",
            (edges[mode_i] + BIN / 2 + 4, cnt[mode_i]), xytext=(edges[mode_i] + 8 * BIN, cnt[mode_i] * 0.85),
            color=INK, fontsize=10, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
ax.set_ylim(0, cnt[mode_i] * 1.12)
ax.set_title(f"EUR/USD: daily range, lowest to highest price of the day, {n} trading days", loc="left", fontsize=12, color=INK, pad=12)
ax.set_xlabel("Daily high minus daily low, pips (10-pip buckets)"); ax.set_ylabel("Number of days")
ax.set_xlim(0, edges[-1]); ax.set_xticks(np.arange(0, edges[-1] + 1, 20))
fig.text(0.01, 0.01, f"Source: HistData.com EUR/USD 1-minute bid prices, {rows[0]['date']} to {rows[-1]['date']}. "
         "Day = 17:00-17:00 New York. Feb-Jul 2023 (data holes) and half days excluded.", color=INK2, fontsize=8)
fig.tight_layout(rect=(0, 0.03, 1, 1))
fig.savefig(out_png, facecolor="#ffffff")
print("saved", out_png)
