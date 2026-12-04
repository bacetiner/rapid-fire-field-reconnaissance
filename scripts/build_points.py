"""Rebuild the sample points embedded in index.html from the field records.

Five kinds of point are written to the POINTS constant of the page:

- Field spectrometer scans, from the 'Combined' sheet of the scan metadata workbook. Each
  scan is placed at the spectrometer's own GPS fix for the target scan, which every scan
  has; the Survey123 position is not used.
- Soil samples, from the sampling CSV export. Each sample is placed at its 'Location'
  latitude and longitude. Rows without a position (blanks, unused sample ids) are skipped.
- Wipe samples and ash samples, from the 'Physical Samples' sheet of the Survey123 sampling
  workbook; the 'Matrix Collected' column tells them apart.
- FTIR readings, from the 'Gasmet FTIR' sheet of the same workbook.

The Survey123 records are placed at their x and y columns (longitude and latitude).

Only the id, kind, time and position of each point go into the page. Notes, names and
addresses in the source files are left out.

Run from the repository root:

    uv run --with openpyxl python scripts/build_points.py \\
        --scans RPD1195_SVC_HR1024i_Scan_Metadata_Combined.xlsx \\
        --soil "Old Trails Fire - 2026-08-27 - data csv.csv" \\
        --sampling "S123_RPD1195 Sampling Combined.xlsx"
"""
import argparse
import csv
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
# Dates corrected by the field team, as (sheet, sample id): (year, month, day) in UTC. The
# workbook dates FTIR record 00172 Sep 15, a day before the readings entered around it.
DATE_CORRECTIONS = {('Gasmet FTIR', '00172'): (2026, 9, 16)}
PAGE = ROOT / 'index.html'
LOCAL = ZoneInfo('America/Los_Angeles')


def label(when: datetime) -> str:
    """Format a local time the way the page shows it, e.g. 'Aug 27, 2026 · 1:21 PM'."""
    hour = when.hour % 12 or 12
    return f"{when:%b} {when.day}, {when.year} · {hour}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def read_scans(path: Path) -> list[dict]:
    """One point per spectrometer scan, at the instrument GPS fix of the target scan."""
    sheet = openpyxl.load_workbook(path, data_only=True)['Combined']
    rows = sheet.iter_rows(values_only=True)
    col = {name: i for i, name in enumerate(next(rows))}
    points = []
    for row in rows:
        scan = row[col['Scan #']]
        if scan is None:
            continue
        # The instrument clock is local time:
        when = datetime.strptime(str(row[col['SIG target scan time (instrument clock, local)']]),
                                 '%Y-%m-%d %H:%M:%S').replace(tzinfo=LOCAL)
        points.append({
            'id': 'RPD1195.' + str(scan).zfill(4), 'kind': 'scan', 'date': label(when),
            'lat': round(float(row[col['Lat, SIG spectrometer GPS (target scan)']]), 6),
            'lon': round(float(row[col['Lon, SIG spectrometer GPS (target scan)']]), 6),
            '_t': when,
        })
    return points


def read_soil(path: Path) -> list[dict]:
    """One point per soil sample that has a recorded location."""
    text = path.read_text(encoding='utf-8-sig')
    # The export starts with a 'Summary' preamble before the header row:
    text = text[text.index('SampleId'):]
    points = []
    for row in csv.DictReader(io.StringIO(text)):
        if not row['Location Latitude'] or not row['Location Longitude']:
            continue
        # The export gives times in UTC:
        when = datetime.fromisoformat(row['Date Collected']).replace(tzinfo=timezone.utc).astimezone(LOCAL)
        points.append({
            'id': row['SampleId'].strip(), 'kind': 'soil', 'date': label(when),
            'lat': round(float(row['Location Latitude']), 6),
            'lon': round(float(row['Location Longitude']), 6),
            '_t': when,
        })
    return points


def read_sampling(path: Path) -> list[dict]:
    """Wipe and ash samples and FTIR readings from the Survey123 sampling workbook."""
    book = openpyxl.load_workbook(path, data_only=True)
    matrix_kind = {'wipe': 'wipe', 'ash': 'ash'}
    points = []
    for sheet_name in ('Physical Samples', 'Gasmet FTIR'):
        rows = book[sheet_name].iter_rows(values_only=True)
        col = {name: i for i, name in enumerate(next(rows))}
        for row in rows:
            sample = row[col['Sample ID']]
            if sample is None or row[col['x']] is None or row[col['y']] is None:
                continue
            if sheet_name == 'Gasmet FTIR':
                kind = 'ftir'
            else:
                matrix = str(row[col['Matrix Collected']]).strip().lower()
                if matrix not in matrix_kind:
                    sys.exit(f"{sheet_name}: sample {sample} has an unknown matrix, {row[col['Matrix Collected']]!r}")
                kind = matrix_kind[matrix]
            # Survey123 exports times in UTC:
            when = row[col['Date and Time']].replace(tzinfo=timezone.utc)
            if (sheet_name, str(sample).strip()) in DATE_CORRECTIONS:
                year, month, day = DATE_CORRECTIONS[(sheet_name, str(sample).strip())]
                when = when.replace(year=year, month=month, day=day)
            when = when.astimezone(LOCAL)
            points.append({
                'id': str(sample).strip(), 'kind': kind, 'date': label(when),
                'lat': round(float(row[col['y']]), 6),
                'lon': round(float(row[col['x']]), 6),
                '_t': when,
            })
    return points


KINDS = {'scan': 'scans', 'soil': 'soil samples', 'wipe': 'wipe samples', 'ash': 'ash samples', 'ftir': 'FTIR readings'}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--scans', type=Path, required=True, help='scan metadata workbook (.xlsx)')
    ap.add_argument('--soil', type=Path, required=True, help='soil sampling export (.csv)')
    ap.add_argument('--sampling', type=Path, required=True, help='Survey123 sampling workbook (.xlsx)')
    args = ap.parse_args()

    points = sorted(read_scans(args.scans) + read_soil(args.soil) + read_sampling(args.sampling),
                    key=lambda p: (p['_t'], p['id']))
    for p in points:
        del p['_t']
    line = 'const POINTS = ' + json.dumps(points, ensure_ascii=True) + ';'

    html = PAGE.read_text(encoding='utf-8')
    new, n = re.subn(r'^const POINTS = \[.*\];$', lambda m: line, html, count=1, flags=re.M)
    if n != 1:
        sys.exit('POINTS constant not found in index.html')
    PAGE.write_text(new, encoding='utf-8')
    counts = ', '.join(f"{sum(p['kind'] == kind for p in points)} {name}" for kind, name in KINDS.items())
    print(f'wrote {len(points)} points to {PAGE.name}: {counts}')


if __name__ == '__main__':
    main()
