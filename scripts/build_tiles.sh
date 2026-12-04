#!/usr/bin/env bash
# Build one imagery layer of the map as a folder of WebP tiles under tiles/<layer>/.
#
#   scripts/build_tiles.sh <layer> <source.tif> [<east shift> <north shift>]
#
# <layer> is the id the page uses: ortho, ndvi, ndre, sipi2 or thermal. The source is the
# delivered GeoTIFF for that layer (see data/README.md). The orthomosaic is cut at 10 cm per
# pixel with WebP quality 90 and the other layers at 20 cm with quality 75, which keeps the
# whole site under the 1 GB limit of GitHub Pages. Set WEBP_QUALITY to use another quality.
#
# The optional shift moves the source georeferencing, in the units of its own grid, before it
# is reprojected. The orthomosaic is in NAD83(2011), which GDAL converts to WGS 84 with no
# shift although the two differ by about 1.6 m here; scripts/datum_shift.py prints the
# values to pass (-1.563 0.275 for the flights of late August 2026).
#
# Tiles are 512 px XYZ tiles in Web Mercator: tile z/x/y covers the standard z/x/y extent, so
# the page reads them with tileSize 512 and zoomOffset -1. Tiles without imagery are written
# as one 52-byte transparent image, so the page never asks for a file that is not there.
#
# Needs GDAL 3.6 or newer with the WEBP driver. Set GDAL2TILES if gdal2tiles.py is not on the
# path, e.g. GDAL2TILES="python3 -m osgeo_utils.gdal2tiles". The reprojected copy of the
# source goes to $TMPDIR (a few GB for the orthomosaic) and is removed afterward.
set -euo pipefail

layer="${1:?layer id}"
src="${2:?source GeoTIFF}"
shift_e="${3:-0}"
shift_n="${4:-0}"
root="$(cd "$(dirname "$0")/.." && pwd)"
out="$root/tiles/$layer"
work="$(mktemp -d "${TMPDIR:-/tmp}/tiles_${layer}_XXXX")"
trap 'rm -rf "$work"' EXIT

case "$layer" in
  ortho) max_z=19; quality=90 ;;                      # 512 px tiles at z19 = 10 cm per pixel here
  ndvi|ndre|sipi2|thermal) max_z=18; quality=75 ;;    # 20 cm per pixel
  *) echo "unknown layer: $layer" >&2; exit 1 ;;
esac
min_z=11
quality="${WEBP_QUALITY:-$quality}"
# Web Mercator resolution of 512 px tiles at max_z, in projected meters per pixel:
res="$(python3 -c "print(repr(40075016.68557849 / (512 * 2 ** $max_z)))")"

# 0. Apply the datum shift, if any, through a VRT that re-states the corner coordinates.
warp_src="$src"
if [ "$shift_e" != 0 ] || [ "$shift_n" != 0 ]; then
  ullr="$(gdalinfo -json "$src" | python3 -c "
import json, sys
info = json.load(sys.stdin)
g, (w, h) = info['geoTransform'], info['size']
de, dn = float(sys.argv[1]), float(sys.argv[2])
print(repr(g[0] + de), repr(g[3] + dn), repr(g[0] + w * g[1] + de), repr(g[3] + h * g[5] + dn))
" "$shift_e" "$shift_n")"
  # shellcheck disable=SC2086
  gdal_translate -q -of VRT -a_ullr $ullr "$src" "$work/shifted.vrt"
  warp_src="$work/shifted.vrt"
fi

# 1. Reproject to Web Mercator on the tile grid. -srcalpha reads the last band as
#    transparency, which the orthomosaic needs because its fourth band is not tagged as alpha.
#    -srcnodata None ignores any nodata value the file declares, so that band alone decides
#    what is empty: the 10 cm orthomosaic declares 256, which GDAL reads as 255 and which
#    would turn pure white roofs and road markings transparent.
gdalwarp -q -t_srs EPSG:3857 -tr "$res" "$res" -tap -r cubic -ovr AUTO \
  -srcnodata None -srcalpha -dstalpha -multi -wo NUM_THREADS=ALL_CPUS -wm 2048 \
  -co TILED=YES -co COMPRESS=DEFLATE -co PREDICTOR=2 -co BIGTIFF=YES \
  "$warp_src" "$work/$layer.tif"

# 2. Cut the pyramid.
rm -rf "$out"
${GDAL2TILES:-gdal2tiles.py} -q --xyz --tilesize=512 -z "$min_z-$max_z" \
  --tiledriver=WEBP --webp-quality="$quality" -r average --processes="$(nproc)" -x -w none \
  "$work/$layer.tif" "$out"
rm -f "$out"/*.xml

# 3. gdal2tiles skips tiles without imagery (-x). Fill the gaps inside the image bounds with a
#    transparent tile, so the map gets an image for every tile it requests.
bounds="$(gdalinfo -json "$work/$layer.tif" | python3 -c "
import json, sys
c = json.load(sys.stdin)['wgs84Extent']['coordinates'][0]
xs = [p[0] for p in c]; ys = [p[1] for p in c]
print(json.dumps({'west': min(xs), 'south': min(ys), 'east': max(xs), 'north': max(ys)}))")"
python3 "$root/scripts/fill_blank_tiles.py" "$out" "$bounds"

echo "$layer: $(find "$out" -name '*.webp' | wc -l) tiles, $(du -sh "$out" | cut -f1)"
echo "bounds $bounds"
