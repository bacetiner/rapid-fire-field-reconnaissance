"""Build data/tracks.json and data/tracks.js: the drive tracks of the street-level image survey.

The tracks are downloaded from Mapillary. Its coverage tiles carry, at zoom 14, a `sequence`
layer with the line of every image sequence and an `image` layer with a point per image.
This script reads the tiles over the survey area, keeps what the RAPID Facility's account
uploaded, joins the pieces of each sequence across tile borders, clips them to the area and
simplifies them to within half a meter. Images are only counted.

The .js file assigns the same JSON to window.TRACKS_DATA so index.html can load it with a
script tag, which works from disk as well as from a web server.

A Mapillary access token is needed, in the MAPILLARY_TOKEN environment variable or in a file
given with --token-file. Run from the repository root:

    uv run --with requests --with mapbox-vector-tile --with "shapely>=2.0" --with pyproj \\
        python scripts/build_tracks.py --token-file mapillary_token.txt
"""
import argparse
import gzip
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import mapbox_vector_tile
import pyproj
import requests
from shapely.geometry import LineString, box
from shapely.ops import transform

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'data' / 'tracks.json'
TILE_URL = 'https://tiles.mapillary.com/maps/vtp/mly1_public/2/{z}/{x}/{y}'
ZOOM = 14
RAPID_CREATOR_ID = 107708041466249          # the RAPID Facility's Mapillary account
# West, south, east, north: the fire perimeter, the orthomosaic and the routes driven to them.
AREA = (-117.552, 47.6055, -117.412, 47.7553)
TOLERANCE_M = 0.5
JOIN_M = 2.0                                # pieces of one sequence closer than this are joined
MIN_LENGTH_M = 3.0


def tile_of(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    return int((lon + 180.0) / 360.0 * n), int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)


def fetch_tile(x: int, y: int, token: str) -> dict:
    """One decoded coverage tile, or an empty dict for a tile without imagery."""
    for attempt in range(4):
        try:
            response = requests.get(TILE_URL.format(z=ZOOM, x=x, y=y), params={'access_token': token}, timeout=30)
            response.raise_for_status()
            raw = response.content
            if not raw:
                return {}
            if raw[:2] == b'\x1f\x8b':
                raw = gzip.decompress(raw)
            return mapbox_vector_tile.decode(raw)
        except requests.RequestException as error:
            if attempt == 3:
                # never print the request URL: it carries the token
                sys.exit(f'tile {ZOOM}/{x}/{y} could not be read: {type(error).__name__}')
            time.sleep(1.5 * (attempt + 1))
    return {}


def capture_date(captured_ms: int) -> str:
    """The capture date as Mapillary gives it, in UTC.

    The afternoon of Sep 15 in Spokane runs past midnight UTC, so that session carries two
    dates. Converting to local time is not safe: it would put the August survey on the
    evening of Aug 26, hours the team was not driving, so the camera clock of that day was
    probably not on UTC.
    """
    return datetime.fromtimestamp(captured_ms / 1000, timezone.utc).strftime('%Y-%m-%d')


def join_pieces(pieces: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Chain the pieces of one sequence whose ends meet (tile borders cut a sequence up)."""
    lines = [list(p) for p in pieces]
    joined = True
    while joined:
        joined = False
        for i in range(len(lines)):
            for j in range(len(lines)):
                if i == j:
                    continue
                a, b = lines[i], lines[j]
                for first, second in ((a, b), (a, b[::-1]), (a[::-1], b), (a[::-1], b[::-1])):
                    if math.dist(first[-1], second[0]) <= JOIN_M:
                        lines[i] = first + second[1:]
                        del lines[j]
                        joined = True
                        break
                if joined:
                    break
            if joined:
                break
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--token-file', type=Path, help='file holding the Mapillary access token')
    args = ap.parse_args()
    token = args.token_file.read_text().strip() if args.token_file else os.environ.get('MAPILLARY_TOKEN', '')
    if not token:
        sys.exit('give --token-file or set MAPILLARY_TOKEN')

    west, south, east, north = AREA
    x0, y0 = tile_of(west, north, ZOOM)
    x1, y1 = tile_of(east, south, ZOOM)
    to_m = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32611', always_xy=True).transform
    to_deg = pyproj.Transformer.from_crs('EPSG:32611', 'EPSG:4326', always_xy=True).transform
    area_m = transform(to_m, box(west, south, east, north))

    pieces = defaultdict(list)       # sequence id -> line pieces in UTM meters
    seq_date = {}
    images = Counter()               # capture date -> images inside the area
    n = 2 ** ZOOM
    tiles = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    for k, (x, y) in enumerate(tiles, 1):
        decoded = fetch_tile(x, y, token)

        def lonlat(px, py, extent):
            lon = (x + px / extent) / n * 360.0 - 180.0
            lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + (extent - py) / extent) / n))))
            return lon, lat

        layer = decoded.get('sequence') or {}
        extent = layer.get('extent', 4096)
        tile_box = box(0, 0, extent, extent)
        for feature in layer.get('features', []):
            props = feature['properties']
            if props.get('creator_id') != RAPID_CREATOR_ID:
                continue
            seq_date[props['id']] = capture_date(props['captured_at'])
            geom = feature['geometry']
            parts = [geom['coordinates']] if geom['type'] == 'LineString' else geom['coordinates']
            for part in parts:
                if len(part) < 2:
                    continue
                # tiles overlap by a margin; keep only what lies inside this tile
                inside = LineString(part).intersection(tile_box)
                for line in getattr(inside, 'geoms', [inside]):
                    if line.geom_type != 'LineString' or len(line.coords) < 2:
                        continue
                    pieces[props['id']].append([to_m(*lonlat(px, py, extent)) for px, py in line.coords])

        layer = decoded.get('image') or {}
        extent = layer.get('extent', 4096)
        for feature in layer.get('features', []):
            props = feature['properties']
            if props.get('creator_id') != RAPID_CREATOR_ID:
                continue
            px, py = feature['geometry']['coordinates']
            if not (0 <= px < extent and 0 <= py < extent):
                continue
            lon, lat = lonlat(px, py, extent)
            if west <= lon <= east and south <= lat <= north:
                images[capture_date(props['captured_at'])] += 1
        print(f'\rtile {k}/{len(tiles)}', end='', file=sys.stderr)
    print(file=sys.stderr)

    tracks, length_m, by_date = [], 0.0, defaultdict(lambda: {'sequences': set(), 'km': 0.0})
    for seq, parts in pieces.items():
        for coords in join_pieces(parts):
            clipped = LineString(coords).intersection(area_m)
            for line in getattr(clipped, 'geoms', [clipped]):
                if line.geom_type != 'LineString' or line.length < MIN_LENGTH_M:
                    continue
                length_m += line.length
                day = seq_date[seq]
                by_date[day]['sequences'].add(seq)
                by_date[day]['km'] += line.length / 1000
                simple = transform(to_deg, line.simplify(TOLERANCE_M, preserve_topology=False))
                tracks.append({'d': day, 'g': [[round(px, 6), round(py, 6)] for px, py in simple.coords]})
    tracks.sort(key=lambda t: (t['d'], t['g'][0]))

    dates = sorted(by_date)
    data = {
        'fields': 'tracks: d = capture date (UTC, as Mapillary gives it), g = line as lon, lat pairs, simplified to within '
                  f'{TOLERANCE_M} m; by_date: sequences, images and km of each capture date',
        'source': f'Mapillary coverage tiles, zoom {ZOOM}, read {datetime.now(timezone.utc):%Y-%m-%d}',
        'area': {'west': west, 'south': south, 'east': east, 'north': north},
        'sequences': sum(len(by_date[d]['sequences']) for d in dates),
        'frames': sum(images.values()),
        'length_km': round(length_m / 1000, 1),
        'dates': dates,
        'by_date': {d: {'sequences': len(by_date[d]['sequences']), 'frames': images.get(d, 0),
                        'km': round(by_date[d]['km'], 1)} for d in dates},
        'tracks': tracks,
    }
    text = json.dumps(data, separators=(',', ':'))
    OUT.write_text(text, encoding='utf-8')
    OUT.with_suffix('.js').write_text('window.TRACKS_DATA = ' + text + ';\n', encoding='utf-8')
    points = sum(len(t['g']) for t in tracks)
    print(f"wrote {len(tracks)} lines of {data['sequences']} sequences, {data['frames']} images, "
          f"{data['length_km']} km, {points} points, {len(text) / 1e3:.0f} KB")
    for d in dates:
        print(' ', d, data['by_date'][d])


if __name__ == '__main__':
    main()
