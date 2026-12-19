"""Export 3 years of HistData 1-minute candles for one pair as Excel: RAW (as downloaded) and CORRECTED (UTC).

Before correcting, the timestamp rule is checked FOR THIS PAIR (the EUR/USD finding is not assumed):
  RULE X: UTC = file + 5h always (what HistData documents)
  RULE Y: UTC = file + 4h from the last Sunday of March to the last Sunday of October, else + 5h
Checks:
  1. Candles that land in a closed market. FX: the week runs Sunday 17:00 to Friday 17:00 New York.
     XAU/USD also has a daily break 17:00-18:00 New York and opens Sunday 18:00 New York.
  2. FOMC anchors (14:00 New York): most volatile minute within +/-90 min of 2026-06-17 18:00 UTC,
     2026-09-16 18:00 UTC (US summer) and 2026-01-28 19:00 UTC (US winter).
The rule with all anchors within 5 minutes and the fewest closed-market candles is adopted.

Usage: python3 export_pairs.py <PAIR> <CSV_DIR> <OUT_DIR>
"""
import collections
import datetime as dt
import glob
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Font

import engine as E

PAIR, CSV_DIR, OUT_DIR = sys.argv[1:4]
os.makedirs(OUT_DIR, exist_ok=True)
GOLD = PAIR.upper().startswith("XAU")
DEC = {"USDJPY": "0.000", "XAUUSD": "0.000", "EURGBP": "0.00000", "GBPUSD": "0.00000"}.get(PAIR.upper(), "0.00000")
ANCHORS = ["2026-06-17 18:00", "2026-09-16 18:00", "2026-01-28 19:00"]
EPOCH = dt.datetime(1970, 1, 1)

# ---------------- load raw ----------------
raw, seen, dups_same, dups_diff, out_of_order = [], set(), 0, 0, 0
first_vals = {}
conflict = set()           # minutes that appear more than once with DIFFERENT prices
for f in sorted(glob.glob(os.path.join(CSV_DIR, f"DAT_ASCII_{PAIR.upper()}_M1_*.csv"))):
    prev = None
    for line in open(f):
        p = line.strip().split(";")
        if len(p) != 6 or len(p[0]) != 15:
            continue
        if prev is not None and p[0] < prev:
            out_of_order += 1
        prev = p[0]
        raw.append(p)
        if p[0] in first_vals:
            if first_vals[p[0]] == p[1:5]: dups_same += 1
            else: dups_diff += 1; conflict.add(p[0])
        else:
            first_vals[p[0]] = p[1:5]
clean = sorted(({k: [k] + v for k, v in first_vals.items()}).values(), key=lambda r: r[0])


def file_dt(s):
    return dt.datetime(int(s[:4]), int(s[4:6]), int(s[6:8]), int(s[9:11]), int(s[11:13]))


def offset(rule, d):
    return 5 if rule == "X" else (4 if E.eu_summer(d) else 5)


def closed(utc):
    """True if a candle at this UTC minute is in a closed market (New York clock from the US DST rule)."""
    ny = utc - dt.timedelta(hours=4 if E.us_summer(utc.date()) else 5)
    wd, m = ny.weekday(), ny.hour * 60 + ny.minute
    if wd == 5:
        return True
    if wd == 6:
        return m < (18 * 60 if GOLD else 17 * 60)
    if wd == 4 and m >= 17 * 60:
        return True
    if GOLD and 17 * 60 <= m < 18 * 60:
        return True
    return False


report = []
best_rule, verdicts = None, {}
for rule in ("X", "Y"):
    ts, rng = [], []
    n_closed = 0
    for r in clean:
        fd = file_dt(r[0])
        u = fd + dt.timedelta(hours=offset(rule, fd.date()))
        n_closed += closed(u)
        ts.append(u); rng.append(float(r[2]) - float(r[3]))
    import bisect
    offs = []
    for a in ANCHORS:
        t0 = dt.datetime.strptime(a, "%Y-%m-%d %H:%M")
        i0 = bisect.bisect_left(ts, t0 - dt.timedelta(minutes=90)); i1 = bisect.bisect_right(ts, t0 + dt.timedelta(minutes=90))
        if i1 <= i0:
            offs.append((a, None, None)); continue
        k = max(range(i0, i1), key=lambda i: rng[i])
        offs.append((a, ts[k], int((ts[k] - t0).total_seconds() // 60)))
    ok = all(o[2] is not None and abs(o[2]) <= 5 for o in offs)
    verdicts[rule] = (ok, n_closed)
    report.append(f"RULE {rule} ({'+5h always' if rule == 'X' else '+4h last Sun Mar-last Sun Oct, else +5h'}): "
                  f"anchors {'ALL WITHIN 5 MIN' if ok else 'FAIL'}, candles in a closed market {n_closed:,}")
    for a, t, o in offs:
        report.append(f"   FOMC {a} UTC: most volatile minute {t:%H:%M} UTC, offset {o:+d} min" if t else f"   FOMC {a} UTC: no data")
cands = [r for r in ("X", "Y") if verdicts[r][0]]
best_rule = min(cands, key=lambda r: verdicts[r][1]) if cands else None
if best_rule is None:
    print("\n".join(report)); sys.exit(f"STOP: no timestamp rule aligns for {PAIR}")
report.append(f"ADOPTED: RULE {best_rule}")

# ---------------- corrected rows + 3-year window ----------------
corr = []
for r in clean:
    fd = file_dt(r[0]); off = offset(best_rule, fd.date())
    corr.append([fd + dt.timedelta(hours=off), float(r[1]), float(r[2]), float(r[3]), float(r[4]), fd, off, r[0] in conflict])
end = corr[-1][0]
MONTHS = int(os.environ.get("WINDOW_MONTHS", "30"))   # 30 months = 2.5 years (keeps each workbook under 30 MB)
_y, _m = divmod(end.year * 12 + end.month - 1 - MONTHS, 12)
start = end.replace(year=_y, month=_m + 1)
corr = [c for c in corr if c[0] > start]
start_file = corr[0][5]
raw_win = [p for p in raw if file_dt(p[0]) >= start_file]

# data-quality flag: months whose trading minutes are > 10% missing (gaps of 2 min to 24 h inside a session)
miss = collections.Counter(); have = collections.Counter()
for a, b in zip(corr, corr[1:]):
    m = a[0].strftime("%Y-%m"); have[m] += 1
    g = (b[0] - a[0]).total_seconds() / 60
    if 1 < g < 24 * 60 and not (GOLD and 55 <= g <= 65):        # gold's daily 1h break is not a hole
        miss[m] += g - 1
sparse = {m for m in have if miss[m] / (have[m] + miss[m]) > 0.10}
month_lines = [f"   {m}: {have[m]:,} candles, {100 * miss[m] / (have[m] + miss[m]):.1f}% of minutes missing"
               + ("  <- FLAGGED SPARSE" if m in sparse else "") for m in sorted(have)]
sat = sum(1 for c in corr if c[0].weekday() == 5)

readme = [f"{PAIR.upper()} 1-MINUTE CANDLES, HistData.com free ASCII M1 files, BID prices only",
          f"Window: last {MONTHS} months ({MONTHS/12:g} years) of available data: {corr[0][0]:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC",
          f"Raw rows in window: {len(raw_win):,} | corrected rows: {len(corr):,}", "",
          "TIMESTAMP CHECK (done for this pair, not assumed from EUR/USD)"] + report + ["",
          "CORRECTIONS APPLIED IN THE CORRECTED FILE",
          f"1. Time zone: UTC = file time + {'4h (last Sun Mar - last Sun Oct) / 5h' if best_rule == 'Y' else '5h always'}.",
          f"2. Duplicate timestamps removed, first copy kept: {dups_same + dups_diff} in the full download "
          f"({dups_same} identical, {dups_diff} with different prices). Rows sorted ({out_of_order} were out of order).",
          "3. Volume dropped (always 0).",
          f"3b. Minutes that appeared more than once with DIFFERENT prices keep the first copy and are flagged "
          f"DUPLICATE_CONFLICT in data_quality (the true candle is unknown): {sum(c[7] for c in corr):,} rows in the window"
          + (", by month: " + ", ".join(f"{m} {n}" for m, n in sorted(collections.Counter(c[0].strftime('%Y-%m') for c in corr if c[7]).items())) if any(c[7] for c in corr) else "") + ".",
          "   data_quality is BLANK for normal rows and filled only for flagged rows.",
          f"4. Months with >10% of minutes missing are flagged SPARSE in the data_quality column: {', '.join(sorted(sparse)) or 'none'}.",
          "5. Not changed: prices, missing minutes (not filled), holidays.",
          f"Checks: Saturday candles in UTC {sat}; candles in a closed market under the adopted rule {verdicts[best_rule][1]:,}.",
          "", "MISSING MINUTES BY MONTH (UTC)"] + month_lines

# ---------------- Excel ----------------
def write_book(path, sheets, header, rows_fn, readme_lines):
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("README")
    for ln in readme_lines:
        ws.append([ln])
    for name, rows in sheets:
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(rows_fn(r))
    wb.save(path)


def cell(v, fmt):
    from openpyxl.cell import WriteOnlyCell
    return v, fmt


by_year_raw = collections.defaultdict(list)
for p in raw_win:
    by_year_raw[p[0][:4]].append(p)
by_year_corr = collections.defaultdict(list)
for c in corr:
    by_year_corr[str(c[0].year)].append(c)

from openpyxl.cell import WriteOnlyCell
wb_raw = Workbook(write_only=True)
ws = wb_raw.create_sheet("README")
for ln in ([f"{PAIR.upper()} RAW 1-minute candles exactly as in the HistData files (NOT corrected).",
            "Columns as in the files: file_datetime (HistData clock; stored as an Excel date-time and displayed as YYYYMMDD HHMMSS,",
            "exactly as in the file), open, high, low, close, volume.",
            "Duplicates and the original row order are kept. Do NOT read file_datetime as UTC: see the corrected workbook README.",
            f"Rows: {len(raw_win):,}, one sheet per calendar year of the file clock (Excel's limit is 1,048,576 rows per sheet)."]):
    ws.append([ln])
for y in sorted(by_year_raw):
    ws = wb_raw.create_sheet(f"{y} raw")
    ws.append(["file_datetime", "open", "high", "low", "close", "volume"])
    for p in by_year_raw[y]:
        t0 = WriteOnlyCell(ws, value=file_dt(p[0]).replace(second=int(p[0][13:15])))
        t0.number_format = "yyyymmdd hhmmss"          # displays exactly like the HistData text
        row = [t0]
        for v in p[1:5]:
            c = WriteOnlyCell(ws, value=float(v)); c.number_format = DEC; row.append(c)
        row.append(int(float(p[5])))
        ws.append(row)
raw_path = os.path.join(OUT_DIR, f"{PAIR.upper()}_M1_RAW_{corr[0][0]:%Y%m}_to_{end:%Y%m}.xlsx")
wb_raw.save(raw_path)

wb_c = Workbook(write_only=True)
ws = wb_c.create_sheet("README")
for ln in readme:
    ws.append([ln])
for y in sorted(by_year_corr):
    ws = wb_c.create_sheet(f"{y} UTC")
    ws.append(["datetime_utc", "open", "high", "low", "close", "utc_offset_hours", "data_quality"])
    for c in by_year_corr[y]:
        d0 = WriteOnlyCell(ws, value=c[0]); d0.number_format = "yyyy-mm-dd hh:mm"
        row = [d0]
        for v in c[1:5]:
            x = WriteOnlyCell(ws, value=v); x.number_format = DEC; row.append(x)
        q = "DUPLICATE_CONFLICT" if c[7] else ("SPARSE" if c[0].strftime("%Y-%m") in sparse else None)   # blank = ok
        row += [c[6], q]
        ws.append(row)
corr_path = os.path.join(OUT_DIR, f"{PAIR.upper()}_M1_CORRECTED_UTC_{corr[0][0]:%Y%m}_to_{end:%Y%m}.xlsx")
wb_c.save(corr_path)

print("\n".join(readme[:12 + len(report)]))
print(f"flagged sparse months: {sorted(sparse) or 'none'}")
import zipfile, shutil
for pth in (raw_path, corr_path):                     # re-pack the .xlsx with maximum compression
    tmp = pth + ".tmp"
    with zipfile.ZipFile(pth) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for item in zin.infolist():
            zout.writestr(item.filename, zin.read(item.filename))
    shutil.move(tmp, pth)
for pth in (raw_path, corr_path):
    print(os.path.abspath(pth), f"{os.path.getsize(pth) / 1e6:.1f} MB")
