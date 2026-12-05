"""STEP 1 of the event breakout test: check the timestamp conversion.

For each FOMC decision (14:00 New York), find the single most volatile 1-minute bar (largest
high - low) within +/- 90 minutes of the expected UTC time, and report how far it is from that
time. Run under a timestamp rule:
  spec     : UTC = file time + 5 h always (the rule in the brief)
  measured : UTC = file time + 4 h from the last Sunday of March to the last Sunday of October,
             else + 5 h (what earlier checks of this data found)
Usage: python3 event_validate.py <CSV_DIR> [spec|measured]
"""
import datetime as dt
import sys

import numpy as np

import engine as E

FOMC = [("2026-06-17 18:00", "FOMC"), ("2026-09-16 18:00", "FOMC"), ("2026-01-28 19:00", "FOMC (US winter time)")]

csv_dir = sys.argv[1]
mode = sys.argv[2] if len(sys.argv) > 2 else "spec"
d = E.load(csv_dir, mode, exclude=[])
ts = d["ts"]
print(f"timestamp rule: {mode}")
for when, name in FOMC:
    t0 = int((dt.datetime.strptime(when, "%Y-%m-%d %H:%M") - dt.datetime(1970, 1, 1)).total_seconds())
    sel = np.where((ts >= t0 - 90 * 60) & (ts <= t0 + 90 * 60))[0]
    rng = (d["h"][sel] - d["l"][sel]) / E.PIP
    k = sel[int(np.argmax(rng))]
    off = (ts[k] - t0) // 60
    print(f"  {when} UTC {name}: most volatile minute {E.utc(ts[k]):%H:%M} UTC ({rng.max():.1f} pips), "
          f"{off:+d} min from expected -> {'OK' if abs(off) <= 5 else 'MISALIGNED'}")
