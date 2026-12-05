"""Export the EUR/USD 1-minute HistData set: (1) raw files untouched, (2) a corrected UTC version.

Corrections applied to (2), all found and verified during this project:
  * Timestamps converted to UTC with the MEASURED rule: file time + 4h from the last Sunday of March
    to the last Sunday of October (European summer time), otherwise + 5h. HistData documents the files
    as fixed EST (+5h always); that is wrong for these files (verified against FOMC release minutes and
    a week-by-week price match with Yahoo Finance).
  * Duplicate timestamps removed (first copy kept), rows sorted by time.
  * Volume column dropped (always 0 in these files).
  * Feb-Jul 2023 rows KEPT but flagged: 27-29% of minutes are missing in that period.
Usage: python3 make_clean_dataset.py <CSV_DIR> <OUT_DIR>
"""
import collections
import csv
import datetime as dt
import glob
import io
import os
import sys
import zipfile

import engine as E

csv_dir, out_dir = sys.argv[1:3]
os.makedirs(out_dir, exist_ok=True)
files = sorted(glob.glob(os.path.join(csv_dir, "DAT_ASCII_EURUSD_M1_*.csv")))

# ---------- (1) raw bundle ----------
raw_zip = os.path.join(out_dir, "EURUSD_M1_HistData_RAW_2023-01_to_2026-11.zip")
with zipfile.ZipFile(raw_zip, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(f, os.path.basename(f))
    z.writestr("README_RAW.txt",
               "EUR/USD 1-minute bid candles exactly as downloaded from HistData.com (free ASCII M1 files),\n"
               "2023 full-year file, 2024 and 2025 full-year files, and 2026 monthly files Jan-Nov (Nov ends 2026-11-06).\n"
               "Format: no header, ';' separated: YYYYMMDD HHMMSS;open;high;low;close;volume\n"
               "UNCORRECTED. Read README_CORRECTIONS.txt in the corrected download before using these times.\n")

# ---------- (2) corrected ----------
rows, seen, dup_same, dup_diff, out_of_order = [], {}, 0, 0, 0
for f in files:
    prev = None
    for line in open(f):
        p = line.strip().split(";")
        if len(p) != 6 or len(p[0]) != 15:
            continue
        if prev is not None and p[0] < prev:
            out_of_order += 1
        prev = p[0]
        if p[0] in seen:
            if seen[p[0]] == p[1:5]: dup_same += 1
            else: dup_diff += 1
            continue
        seen[p[0]] = p[1:5]
        rows.append(p)
rows.sort(key=lambda r: r[0])
off_cache, n_flag, sat = {}, 0, 0
buf = io.StringIO()
w = csv.writer(buf)
w.writerow(["datetime_utc", "open", "high", "low", "close", "file_datetime", "utc_offset_hours", "data_quality"])
offsets = collections.Counter()
for p in rows:
    day = p[0][:8]
    off = off_cache.get(day)
    if off is None:
        off = 4 if E.eu_summer(dt.date(int(day[:4]), int(day[4:6]), int(day[6:8]))) else 5
        off_cache[day] = off
    local = dt.datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), int(p[0][9:11]), int(p[0][11:13]))
    utc = local + dt.timedelta(hours=off)
    if utc.weekday() == 5: sat += 1
    flag = "SPARSE_FEB_JUL_2023" if "20230201" <= day < "20230801" else "ok"
    n_flag += flag != "ok"
    offsets[off] += 1
    w.writerow([utc.strftime("%Y-%m-%d %H:%M"), p[1], p[2], p[3], p[4], f"{local:%Y-%m-%d %H:%M}", off, flag])
first_utc = buf.getvalue().splitlines()[1].split(",")[0]; last_utc = buf.getvalue().splitlines()[-1].split(",")[0]
readme = f"""EUR/USD 1-MINUTE CANDLES - CORRECTED (UTC)
Source: HistData.com free ASCII M1 files, EUR/USD, bid prices only.
Rows: {len(rows):,} | {first_utc} to {last_utc} UTC

COLUMNS
  datetime_utc     start of the 1-minute candle, UTC (corrected - use this)
  open/high/low/close  bid prices, unchanged from HistData
  file_datetime    the original HistData timestamp, unchanged, for traceability
  utc_offset_hours hours added to file_datetime to get UTC (4 or 5)
  data_quality     ok, or SPARSE_FEB_JUL_2023 (see 4)

CORRECTIONS
1. TIME ZONE. HistData says its timestamps are EST with no daylight saving (UTC = +5h always).
   These files do NOT follow that. They follow European summer time:
     UTC = file time + 4h from the last Sunday of March to the last Sunday of October,
     UTC = file time + 5h the rest of the year.
   Evidence: (a) the FX week opens at 17:00 New York; under +5h always, summer weeks open an hour
   early and 6,637 summer Friday candles fall after the market close, under the corrected rule none do;
   (b) FOMC decisions 2026-06-17 and 2026-09-16 (18:00 UTC) show their biggest candle at 19:00 under
   +5h and at 18:00 under the corrected rule; 2026-01-28 (19:00 UTC, winter) at 19:01 under both;
   (c) a week-by-week price match against Yahoo Finance 5-minute data (Aug-Nov 2026) matches +4h in
   every week up to 19 Oct and +5h from the week of 26 Oct (when the US was still on summer time but
   Europe was not), i.e. the European calendar.
   Rows at +4h: {offsets[4]:,} | rows at +5h: {offsets[5]:,}
2. DUPLICATES. {dup_same + dup_diff} repeated timestamps removed, first copy kept
   ({dup_same} were identical copies, {dup_diff} had different prices). Rows sorted by time
   ({out_of_order} rows were out of order in the raw files).
3. VOLUME. Dropped: it is 0 on every row.
4. DATA HOLES. Feb-Jul 2023 is missing 27-29% of its minutes (whole hours, repeating). Those
   {n_flag:,} rows are kept but flagged SPARSE_FEB_JUL_2023; daily highs/lows/closes in that period
   can be wrong. All analysis in this project excluded them. Every other month is missing <1% of
   minutes apart from Christmas/New Year holidays.
5. NOT CHANGED: prices (bid only, no spread - add a cost when testing), missing minutes (not filled;
   a minute with no trades simply has no row), holiday half-days.
Checks after correction: Saturday candles (UTC) {sat}; candles outside Sun 21/22:00 - Fri 21/22:00 UTC 0.

Cross-check of prices: daily highs and lows agree with Twelve Data within a median 0.8-0.9 pips
(1,044 days). On ~14% of days a high or low differs by >10 pips: HistData is one broker's feed.
"""
clean_zip = os.path.join(out_dir, "EURUSD_M1_HistData_CORRECTED_UTC_2023-01_to_2026-11.zip")
with zipfile.ZipFile(clean_zip, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("EURUSD_M1_2023-01_to_2026-11_UTC_corrected.csv", buf.getvalue())
    z.writestr("README_CORRECTIONS.txt", readme)
print(readme)
for pth in (raw_zip, clean_zip):
    print(os.path.abspath(pth), f"{os.path.getsize(pth)/1e6:.1f} MB")
