"""Daily open-to-close movement of EUR/USD from the HistData 1-minute data.

A trading day runs 17:00 New York -> 17:00 New York (the FX rollover), as in engine.py.
Open = first minute's open, close = last minute's close. Days with fewer than 600 one-minute
bars (holidays / half days) are excluded. Feb-Jul 2023 is excluded by engine.EXCLUDE (data holes).

Usage: python3 daily_open_close.py <CSV_DIR> <OUT_CSV> <OUT_PNG>
"""
import csv
import datetime as dt
import sys

import numpy as np

import engine as E

BIN = 10  # pips


def daily(d):
    td = d["tday"]
    starts = np.r_[0, np.where(np.diff(td) != 0)[0] + 1]
    ends = np.r_[starts[1:] - 1, len(td) - 1]
    out = []
    for a, b in zip(starts, ends):
        day = dt.date.fromordinal(int(td[a]))
        if day.weekday() > 4 or b - a + 1 < 600:
            continue
        o, c = d["o"][a], d["c"][b]
        out.append(dict(date=day.isoformat(), weekday=day.strftime("%a"), open=o, close=c,
                        high=float(d["h"][a:b + 1].max()), low=float(d["l"][a:b + 1].min()),
                        change_pips=(c - o) / E.PIP, bars=int(b - a + 1)))
    return out


if __name__ == "__main__":
    csv_dir, out_csv, out_png = sys.argv[1:4]
    days = daily(E.load(csv_dir, "measured"))
    chg = np.array([x["change_pips"] for x in days]); absd = np.abs(chg)
    with open(out_csv, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["date", "weekday", "open", "close", "change_pips", "abs_change_pips", "day_high_low_range_pips", "minute_bars"])
        for x in days:
            w.writerow([x["date"], x["weekday"], f"{x['open']:.5f}", f"{x['close']:.5f}", f"{x['change_pips']:.1f}",
                        f"{abs(x['change_pips']):.1f}", f"{(x['high'] - x['low']) / E.PIP:.1f}", x["bars"]])

    # ---- tables ----
    edges = np.arange(0, np.ceil(absd.max() / BIN) * BIN + BIN, BIN)
    cnt, _ = np.histogram(absd, edges)
    mode_i = int(np.argmax(cnt))
    print(f"days: {len(days)}  ({days[0]['date']} .. {days[-1]['date']})")
    print(f"open->close |change|: median {np.median(absd):.1f}, mean {absd.mean():.1f}, 75th pct {np.percentile(absd,75):.1f}, 90th {np.percentile(absd,90):.1f}, max {absd.max():.1f}")
    print(f"up days {int((chg>0).sum())}, down days {int((chg<0).sum())}, flat {int((chg==0).sum())}")
    print(f"most common range: {edges[mode_i]:.0f}-{edges[mode_i+1]:.0f} pips = {cnt[mode_i]} days ({100*cnt[mode_i]/len(days):.1f}%)")
    cum = 0
    for lo, n in zip(edges[:-1], cnt):
        cum += n
        print(f"  {lo:>4.0f}-{lo+BIN:<4.0f} {n:>4} days {100*n/len(days):5.1f}%  cumulative {100*cum/len(days):5.1f}%")
    sedges = np.arange(np.floor(chg.min() / BIN) * BIN, np.ceil(chg.max() / BIN) * BIN + BIN, BIN)
    scnt, _ = np.histogram(chg, sedges)

    # ---- chart (reference palette; single-hue magnitude, blue/red polarity) ----
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    INK, INK2, GRID, BASE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    BLUE, BLUE_LIGHT, RED = "#257de0", "#9dc8f7", "#ec4647"
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2})
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 9), dpi=150)
    fig.patch.set_facecolor("#ffffff")
    for ax in (ax1, ax2):
        ax.set_facecolor("#ffffff")
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color(BASE)
        ax.grid(axis="y", color=GRID, linewidth=0.8); ax.set_axisbelow(True)
        ax.tick_params(length=0)

    colors = [BLUE if i == mode_i else BLUE_LIGHT for i in range(len(cnt))]
    ax1.bar(edges[:-1] + BIN / 2, cnt, width=BIN - 1.2, color=colors)
    ax1.annotate(f"Most days: {edges[mode_i]:.0f}-{edges[mode_i+1]:.0f} pips\n{cnt[mode_i]} days ({100*cnt[mode_i]/len(days):.0f}%)",
                 (edges[mode_i] + BIN / 2, cnt[mode_i]), xytext=(edges[mode_i] + 7 * BIN, cnt[mode_i] * 0.80),
                 color=INK, fontsize=10, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
    med = np.median(absd)
    ax1.axvline(med, color=INK2, lw=1, ls=(0, (3, 3)))
    ax1.text(med + 1.5, cnt[mode_i] * 0.81, f"median {med:.0f} pips:\nhalf of all days\nmoved less", color=INK2, fontsize=9, va="top")
    ax1.set_title(f"EUR/USD: size of the daily open-to-close move (either direction), {len(days)} trading days",
                  loc="left", fontsize=12, color=INK, pad=12)
    ax1.set_xlabel("Open-to-close move, pips (10-pip buckets)"); ax1.set_ylabel("Number of days")
    ax1.set_xticks(edges[::2]); ax1.set_xlim(0, edges[-1])

    centers = sedges[:-1] + BIN / 2
    ax2.bar(centers, scnt, width=BIN - 1.2, color=[RED if c < 0 else BLUE for c in centers])
    ax2.axvline(0, color=BASE, lw=1)
    ax2.set_title(f"Direction of the daily move: {int((chg>0).sum())} up days (blue) vs {int((chg<0).sum())} down days (red)",
                  loc="left", fontsize=12, color=INK, pad=12)
    ax2.set_xlabel("Close minus open, pips (negative = euro fell)"); ax2.set_ylabel("Number of days")
    lim = max(abs(sedges[0]), abs(sedges[-1]))
    ax2.set_xlim(-lim, lim); ax2.set_xticks(np.arange(-np.floor(lim / 40) * 40, lim + 1, 40))
    fig.text(0.01, 0.005, f"Source: HistData.com EUR/USD 1-minute bid prices, {days[0]['date']} to {days[-1]['date']}. "
             "Day = 17:00-17:00 New York. Feb-Jul 2023 (data holes) and half days excluded.", color=INK2, fontsize=8)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(out_png, facecolor="#ffffff")
    print("saved", out_png)
