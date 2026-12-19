# EUR/USD 1-minute data (HistData.com)

- Source: HistData.com free ASCII M1 files, bid prices only. The volume column is always 0.
- Coverage: 2023-01-01 to 2026-11-06 (file clock).
- Prepare: `bash data/prepare.sh` unzips into `data/csv/`, which git ignores.
- Use: `python3 run_tests.py data/csv measured 0.8`

Known issues (see `audit/` and `results/data_audit_monthly.txt`). `engine.py` handles them:
- Feb–Jul 2023: 27–29% of minutes missing. Excluded via `engine.EXCLUDE`.
- 128 duplicate timestamps. The first copy is kept.
- Timestamps follow European summer time: UTC = file + 4h from the last Sunday of March
  to the last Sunday of October, + 5h otherwise (`tz_mode="measured"`).

## Other pairs (added later): XAU/USD, USD/JPY, GBP/USD, EUR/GBP
- Raw HistData zips for 2023-01 to 2026-11 are in `data/histdata/` (`HISTDATA_COM_ASCII_<PAIR>_M1_*.zip`).
- `python3 export_pairs.py <PAIR> <CSV_DIR> exports` checks the timestamp rule for that pair, then writes a RAW and a
  CORRECTED (UTC) Excel workbook for the last 2.5 years (WINDOW_MONTHS=30, each workbook under 30 MB) into `exports/` (git-ignored, rebuildable).
- All four pairs follow the same European-summer-time clock as EUR/USD (checked per pair against FOMC releases and
  closed-market candles). XAU/USD files from Jun 2026 on contain minutes repeated with different prices; those are
  flagged DUPLICATE_CONFLICT in the corrected workbook.
