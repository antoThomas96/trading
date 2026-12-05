"""Section 1-2 of the trailing brief: data stats and empirical timestamp check.

RULE X: UTC = file + 5h always.  RULE Y: UTC = file + 4h from the last Sunday of March to the
last Sunday of October, else + 5h. For each rule, find the most volatile 1-minute candle
(high - low) within +/- 90 min of each FOMC anchor. Adopt the rule that puts all three within
5 minutes. Usage: python3 trailing_validate.py <CSV_DIR>  -> prints report, exits 1 if neither rule fits.
"""
import collections
import datetime as dt
import glob
import os
import sys

import numpy as np

import engine as E

ANCHORS = [("2026-06-17 18:00", "US summer time"), ("2026-09-16 18:00", "US summer time"), ("2026-01-28 19:00", "US winter time")]
RULES = {"X": "spec", "Y": "measured"}


def raw_stats(csv_dir):
    stamps = []
    for f in sorted(glob.glob(os.path.join(csv_dir, "DAT_ASCII_EURUSD_M1_*.csv"))):
        with open(f) as fh:
            stamps += [line[:15] for line in fh if len(line) > 15 and line[8] == " "]
    dup = sum(v - 1 for v in collections.Counter(stamps).values() if v > 1)
    sat = sum(1 for s in stamps if dt.date(int(s[:4]), int(s[4:6]), int(s[6:8])).weekday() == 5)
    return len(stamps), min(stamps), max(stamps), dup, sat


def check(csv_dir, rule):
    d = E.load(csv_dir, RULES[rule], exclude=[])
    out = []
    for when, note in ANCHORS:
        t0 = int((dt.datetime.strptime(when, "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds())
        sel = np.where((d["ts"] >= t0 - 5400) & (d["ts"] <= t0 + 5400))[0]
        rng = (d["h"][sel] - d["l"][sel]) / E.PIP
        k = sel[int(np.argmax(rng))]
        out.append((when, note, E.utc(d["ts"][k]).strftime("%H:%M"), float(rng.max()), int((d["ts"][k] - t0) // 60)))
    sat_utc = sum(1 for t in d["ts"] if E.utc(t).weekday() == 5)
    return out, d, sat_utc


if __name__ == "__main__":
    csv_dir = sys.argv[1]
    n, lo, hi, dup, sat = raw_stats(csv_dir)
    print(f"Candles loaded (raw rows): {n:,} | file-clock range {lo} .. {hi} | duplicate timestamps: {dup} "
          f"| Saturday candles on the file clock: {sat}")
    adopted = None
    for rule in ("X", "Y"):
        res, d, sat_utc = check(csv_dir, rule)
        ok = all(abs(r[4]) <= 5 for r in res)
        print(f"RULE {rule} ({'+5h always' if rule == 'X' else '+4h late Mar-late Oct, else +5h'}): "
              f"{'ALL WITHIN 5 MIN' if ok else 'FAILS'} | candles kept after FX-week filter {len(d['ts']):,}, "
              f"dropped outside Sun 21/22:00-Fri 21/22:00 UTC {d['dropped']:,}, Saturday candles in UTC {sat_utc}")
        for when, note, at, size, off in res:
            print(f"   {when} UTC FOMC ({note}): most volatile minute {at} UTC ({size:.1f} pips), offset {off:+d} min")
        if ok and adopted is None:
            adopted = rule
    if adopted is None:
        print("NEITHER RULE ALIGNS - STOP."); sys.exit(1)
    print(f"ADOPTED: RULE {adopted}")
