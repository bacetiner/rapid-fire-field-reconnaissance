"""Build data/damage.json and data/damage.js: building footprints with a damage level, and burned vehicles.

The source is a pair of GeoJSON FeatureCollections, either as .geojson files or as the
`buildings` and `burnedVehicles` constants of a Leaflet page that embeds them. Only the
outlines and the building damage level are kept; the model's written justification,
its name and the detection confidence are left out.

Each building also gets what the Buildings tab of the page filters on: its footprint area,
whether it lies inside the fire perimeter, its distance to the fire line and the
hyperspectral tile it falls in. The perimeter and the tiles are read from index.html, so
run this again after either of them changes.

--vehicle-shift moves the vehicle outlines by a number of meters east and north. The
vehicles of the 2 cm map were detected on the orthomosaic and then moved 1.908 m west and
0.949 m north to sit on that map's 10 cm tiles. Undoing that move and applying the datum
correction of the orthomosaic tiles (1.546 m west, 0.352 m north on the UTM grid, see scripts/datum_shift.py)
puts them back on the imagery they were found in: --vehicle-shift 0.361 -0.597.

The .js file assigns the same JSON to window.DAMAGE_DATA so index.html can load it with a
script tag, which works from disk as well as from a web server.

Run from the repository root:

    uv run --with "shapely>=2.0" --with pyproj python scripts/build_damage.py \\
        --page old_trails_fire_map_2cm.html --vehicle-shift 0.361 -0.597
    uv run --with "shapely>=2.0" --with pyproj python scripts/build_damage.py \\
        --buildings buildings.geojson --vehicles vehicles.geojson
"""
import argparse
import json
import sys
from pathlib import Path

import pyproj
from shapely.affinity import translate
from shapely.geometry import mapping, shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / 'index.html'
OUT = ROOT / 'data' / 'damage.json'
LEVELS = {'0', '1', '2', '3', '4'}


def embedded(html: str, name: str) -> dict:
    """Return the FeatureCollection declared as `const <name> = {...}` in a page."""
    marker = f'const {name} = '
    at = html.find(marker)
    if at < 0:
        sys.exit(f'{name} not found in the page')
    value, _ = json.JSONDecoder().raw_decode(html, at + len(marker))
    return value


def page_shapes(to_m) -> tuple:
    """The fire perimeter and the hyperspectral tiles of the page, in meters (UTM 11N)."""
    html = PAGE.read_text(encoding='utf-8')
    fire = unary_union([transform(to_m, shape(f['geometry'])) for f in embedded(html, 'FIRE_GEOJSON')['features']])
    tiles = [(f['properties']['name'], transform(to_m, shape(f['geometry'])))
             for f in embedded(html, 'HSI_GEOJSON')['features']]
    return fire, tiles


def rings(feature: dict, moved=None) -> list:
    """Polygon rings as [lon, lat] pairs rounded to about a centimeter.

    `moved`, when given, is a function that takes the feature's geometry and returns the
    GeoJSON geometry to use in its place.
    """
    geom = moved(feature['geometry']) if moved else feature['geometry']
    if geom['type'] != 'Polygon':
        sys.exit(f"unexpected geometry type {geom['type']}")
    return [[[round(x, 7), round(y, 7)] for x, y, *_ in ring] for ring in geom['coordinates']]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--page', type=Path, help='Leaflet page with embedded buildings and burnedVehicles')
    ap.add_argument('--buildings', type=Path, help='building footprints GeoJSON')
    ap.add_argument('--vehicles', type=Path, help='burned vehicles GeoJSON')
    ap.add_argument('--vehicle-shift', type=float, nargs=2, default=(0.0, 0.0), metavar=('EAST', 'NORTH'),
                    help='move the vehicle outlines by this many meters east and north')
    args = ap.parse_args()
    if args.page:
        html = args.page.read_text(encoding='utf-8')
        buildings, vehicles = embedded(html, 'buildings'), embedded(html, 'burnedVehicles')
    elif args.buildings and args.vehicles:
        buildings = json.loads(args.buildings.read_text(encoding='utf-8'))
        vehicles = json.loads(args.vehicles.read_text(encoding='utf-8'))
    else:
        ap.error('give --page, or both --buildings and --vehicles')

    to_m = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32611', always_xy=True).transform
    fire, tiles = page_shapes(to_m)
    fire_line = fire.boundary
    out_b = []
    for f in buildings['features']:
        level = f['properties'].get('gemini_chs_level')
        level = int(level) if str(level) in LEVELS else None
        poly = transform(to_m, shape(f['geometry']))
        center = poly.representative_point()
        out_b.append({
            'l': level, 'g': rings(f),
            'a': int(round(poly.area)),
            'in': 1 if fire.contains(center) else 0,
            'd': int(round(poly.distance(fire_line))),
            'hsi': next((name for name, tile in tiles if tile.contains(center)), None),
        })
    to_deg = pyproj.Transformer.from_crs('EPSG:32611', 'EPSG:4326', always_xy=True).transform
    east, north = args.vehicle_shift

    def moved(geometry: dict) -> dict:
        """The outline shifted on the UTM grid, back in lon, lat."""
        return mapping(transform(to_deg, translate(transform(to_m, shape(geometry)), east, north)))

    out_v = [{'g': rings(f, moved if (east or north) else None)} for f in vehicles['features']
             if f['properties'].get('gemini_class', 'Burned Vehicle') == 'Burned Vehicle']

    counts = {str(k): sum(b['l'] == k for b in out_b) for k in (0, 1, 2, 3, 4)}
    counts['none'] = sum(b['l'] is None for b in out_b)
    data = {
        'fields': 'buildings: l = damage level 0 to 4 (null when not assessed), g = polygon rings as '
                  'lon, lat pairs, a = footprint area in m2, in = 1 inside the fire perimeter, '
                  'd = distance to the fire line in m, hsi = hyperspectral tile holding the footprint '
                  'or null; vehicles: g = polygon rings of a burned vehicle',
        'levels': {'0': 'No damage', '1': 'Affected', '2': 'Minor', '3': 'Major', '4': 'Destroyed'},
        'counts': counts,
        'buildings': out_b,
        'vehicles': out_v,
    }
    text = json.dumps(data, separators=(',', ':'))
    OUT.write_text(text, encoding='utf-8')
    OUT.with_suffix('.js').write_text('window.DAMAGE_DATA = ' + text + ';\n', encoding='utf-8')
    inside = sum(b['in'] for b in out_b)
    in_tile = sum(b['hsi'] is not None for b in out_b)
    print(f'wrote {len(out_b)} buildings {counts} and {len(out_v)} vehicles, {len(text) / 1e6:.2f} MB')
    print(f'{inside} buildings inside the fire perimeter, {in_tile} inside a hyperspectral tile')


if __name__ == '__main__':
    main()
