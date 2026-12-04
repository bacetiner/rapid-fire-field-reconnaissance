"""Grid shift that moves a NAD83(2011) raster onto WGS 84 (ITRF2014) at a given date.

    uv run --with pyproj --with rasterio python scripts/datum_shift.py <source.tif> 2026.65

GDAL converts NAD83(2011) to WGS 84 with no shift, although the two differ by about 1.5 m in
Washington and drift apart by 1 to 2 cm a year. This prints the easting and northing offset,
in the units of the raster's own grid, that puts each pixel where it belongs in WGS 84 on
that date. Over a few kilometers the offset is the same everywhere to within a millimeter,
so scripts/build_tiles.sh applies it as a plain shift of the georeferencing.
"""
import sys

import rasterio
from pyproj import CRS, Transformer
from pyproj.transformer import TransformerGroup


def main():
    path, epoch = sys.argv[1], float(sys.argv[2])
    with rasterio.open(path) as ds:
        crs = CRS.from_wkt(ds.crs.to_wkt())
        b = ds.bounds
    horizontal = crs.sub_crs_list[0] if crs.is_compound else crs
    if 'NAD83(2011)' not in horizontal.name:
        sys.exit(f'{horizontal.name} is not a NAD83(2011) grid')
    geographic = horizontal.geodetic_crs
    to_geo = Transformer.from_crs(horizontal, geographic, always_xy=True)
    to_grid = Transformer.from_crs(geographic, horizontal, always_xy=True)
    # Time-dependent Helmert transformation between the two frames:
    to_itrf = TransformerGroup('EPSG:6319', 'EPSG:7912', always_xy=True).transformers[0]

    shifts = []
    for x, y in ((b.left, b.top), (b.right, b.top), (b.right, b.bottom), (b.left, b.bottom),
                 ((b.left + b.right) / 2, (b.bottom + b.top) / 2)):
        lon, lat = to_geo.transform(x, y)
        lon2, lat2, _, _ = to_itrf.transform(lon, lat, 600.0, epoch)
        # Write the WGS 84 numbers back as if they were NAD83(2011), so the no-shift
        # conversion GDAL applies later lands on the right spot:
        x2, y2 = to_grid.transform(lon2, lat2)
        shifts.append((x2 - x, y2 - y))
    east = [s[0] for s in shifts]
    north = [s[1] for s in shifts]
    print(f'{horizontal.name}, epoch {epoch}')
    print(f'shift east {east[-1]:.3f}, north {north[-1]:.3f} (grid units)')
    print(f'spread over the raster: {max(east) - min(east):.4f} east, {max(north) - min(north):.4f} north')


if __name__ == '__main__':
    main()
