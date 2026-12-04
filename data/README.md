# Data files

## Imagery tiles (`tiles/`)

Five imagery layers are stored as folders of WebP tiles, `tiles/<layer>/{z}/{x}/{y}.webp`, cut from the delivered GeoTIFFs with `scripts/build_tiles.sh`.

| Layer | Source GeoTIFF | Resolution in the page | WebP quality |
|---|---|---|---|
| `ortho` | Old Trails Fire Orthomosaic_D2M_PIX4Dmatic_rgb_10cm_bilinear.tif (10 cm) | 10 cm | 90 |
| `ndvi` | Old Trails Fire NDVI_AltumPT_PIX4Dfields.rgb.tif (10 cm) | 20 cm | 75 |
| `ndre` | Old Trails Fire NDRE_AltumPT_PIX4Dfields.rgb.tif (10 cm) | 20 cm | 75 |
| `sipi2` | Old Trails Fire SIPI2_AltumPT_PIX4Dfields.rgb.tif (10 cm) | 20 cm | 75 |
| `thermal` | Old Trails Fire Thermal_AltumPT_PIX4Dfields.rgb.tif (10 cm) | 20 cm | 75 |

- Tiles are 512 px XYZ tiles in Web Mercator. Tile `z/x/y` covers the standard XYZ extent at twice the usual pixel count, so the page reads them with `tileSize: 512` and `zoomOffset: -1`. The deepest folder is 19 for the orthomosaic and 18 for the other layers.
- Tiles inside a layer's bounds that hold no imagery are a 52-byte transparent image, so the map never requests a file that is not there.
- The resolutions and qualities keep the site under the 1 GB limit of GitHub Pages: about 745 MB in about 21,900 files, of which the orthomosaic tiles are 538 MB. The full-resolution orthomosaic would need several GB.
- The 10 cm orthomosaic is a downsampled copy of the 1.9 cm delivery, Old Trails Fire Orthomosaic_D2M_PIX4Dmatic_rgb_full.tif. Tiles cut from either look the same; the 10 cm copy is 5.5 GB where the full file is 130 GB. The 10 cm copy declares a nodata value of 256, which GDAL reads as 255, so the script ignores declared nodata values and takes transparency from the fourth band alone. Without that, pure white roofs and road markings come out transparent.
- The orthomosaic is delivered in NAD83(2011) and the four AltumPT layers in WGS 84. GDAL converts between the two with no shift, although they differ by about 1.6 m at this site, so the orthomosaic tiles are built with that difference applied: 1.563 m west and 0.275 m north on the Washington North grid, for late August 2026 (`scripts/datum_shift.py` prints the values). About 0.9 m of disagreement between the orthomosaic and the AltumPT layers remains, from the two separate flights and processing runs.

Regenerate one layer with:

```
scripts/build_tiles.sh ortho "/path/to/Old Trails Fire Orthomosaic_D2M_PIX4Dmatic_rgb_10cm_bilinear.tif" -1.563 0.275
scripts/build_tiles.sh ndvi "/path/to/Old Trails Fire NDVI_AltumPT_PIX4Dfields.rgb.tif"
```

The script prints the layer's bounds, which go into the `LAYERS` list in `index.html`.

The pre-fire layer is not stored in the repository. The page loads it as tiles from Esri's World Imagery Wayback server, release of 2026-06-30 (release number 32246 in the tile address in `LAYERS`), so that layer needs an internet connection. It is sharp to about 20 cm per pixel; the page requests tiles down to zoom 20 and enlarges them beyond that.

- The layer is limited to the box around the drive tracks in `tracks.json` with a 100 m margin, 10.2 by 16.3 km, which also holds the whole fire perimeter. The box is the `bounds` of the `before` entry; update it by hand if the tracks change.
- 2026-06-30 is the date Esri published the release, not the date the imagery was taken. At this site the tiles of that release were last changed in the releases of 2025-01-30 to 2026-02-26, so the pictures are older than the label.
- Esri's terms ask for the attribution the page shows with the layer. Copies of the tiles are not kept here.

## damage.json and damage.js

Building footprints with a damage level, and outlines of burned vehicles. The page loads `damage.js`, which assigns the same JSON to `window.DAMAGE_DATA`, through a script tag so it works when opened from disk and on GitHub Pages alike. `damage.json` is the same data for other tools.

- Buildings: 3,578 footprints. `l` is the damage level, 0 (no damage), 1 (affected), 2 (minor), 3 (major) or 4 (destroyed), or null for the 34 footprints that were not assessed. `g` is the polygon as rings of lon, lat pairs.
- Each building also carries what the Buildings tab filters on: `a`, the footprint area in m²; `in`, 1 when it lies inside the fire perimeter (1,378 do); `d`, the distance to the fire line in meters; and `hsi`, the hyperspectral tile that holds it, or null (198 are in a tile). These are computed from the perimeter and the tiles embedded in `index.html`, so rebuild the file after either of them changes.
- Vehicles: 238 outlines of burned vehicles, `g` as above. They come from a second detection run on the 1.9 cm orthomosaic, reviewed by a person, and form one layer whether or not a vehicle was also found in the earlier 10 cm run.
- The damage levels and the vehicle class were inferred using rAPIdtools from aerial and street-level imagery. The model's written justification, its name and the detection confidence are not included.
- The building outlines were drawn on the AltumPT imagery, so they sit a little under a meter off the orthomosaic layer. The vehicle outlines were detected on the orthomosaic and are placed on it: the source map had moved them 1.908 m west and 0.949 m north onto its 10 cm tiles, and `--vehicle-shift 0.361 -0.597` undoes that and applies the datum correction of the orthomosaic tiles.

Regenerate with:

```
uv run --with "shapely>=2.0" --with pyproj python scripts/build_damage.py --page /path/to/old_trails_fire_map_2cm.html --vehicle-shift 0.361 -0.597
```

## tracks.json and tracks.js

Drive tracks of the street-level image survey, downloaded from Mapillary and loaded by the page the same way as `damage.js` (`window.TRACKS_DATA`).

| Capture date (UTC) | Sequences | Images | Length |
|---|---|---|---|
| Aug 27, 2026 | 133 | 88,619 | 129.4 km |
| Sep 15, 2026 | 351 | 21,928 | 30.1 km |
| Sep 16, 2026 | 814 | 50,885 | 68.3 km |
| All | 1,298 | 161,432 | 227.8 km |

- The lines come from the `sequence` layer of Mapillary's zoom 14 coverage tiles, limited to what the RAPID Facility's account uploaded and to the area in the file's `area` field: the fire perimeter, the orthomosaic and the routes driven to them. The survey also covers the other fires of the regional complex, which are outside that area. Images are counted from the `image` layer of the same tiles.
- A sequence is cut where it crosses a tile border, so its pieces are joined again where their ends meet, clipped to the area and simplified to within 0.5 m. That gives 1,381 lines with 6,652 points. Each track has `d`, the capture date, and `g`, the line as lon, lat pairs.
- The dates are the capture dates as Mapillary gives them, in UTC. The afternoon of Sep 15 in Spokane runs past midnight UTC, so that one session carries both September dates.

Regenerate with a Mapillary access token:

```
uv run --with requests --with mapbox-vector-tile --with "shapely>=2.0" --with pyproj python scripts/build_tracks.py --token-file mapillary_token.txt
```

## Sample points

The points are embedded in `index.html` as the `POINTS` constant, written by `scripts/build_points.py` from the field records.

- Field spectrometer scans: 73 scans (RPD1195.0000 to RPD1195.0072) from the scan metadata workbook, each at the spectrometer's own GPS fix for the target scan. The Survey123 position is not used.
- Soil samples: 12 samples (S01 to S12) from the sampling export, each at its recorded location. Sample ids without a position, the blanks and the general event row are not drawn.
- Wipe samples: 35 samples from the Physical Samples sheet of the Survey123 sampling workbook (S123_RPD1195 Sampling Combined.xlsx), the rows whose matrix is Wipe. Most were taken on fire hydrants and utility boxes; two are controls outside the burned area, one of them just east of the orthomosaic.
- Ash samples: the 6 rows of the same sheet whose matrix is Ash.
- FTIR readings: 29 records from the Gasmet FTIR sheet of that workbook, most of them at the landfill. A record can stand for a run of readings; its id is the reading number or range as entered, for example `00178-00236`.
- The Survey123 records are placed at their `x` and `y` columns, and their times are converted from UTC to Pacific time. The workbook dates FTIR record 00172 Sep 15, a day before the readings entered around it; the page shows it as Sep 16, a correction kept in `DATE_CORRECTIONS` in the script. The workbook itself is unchanged.
- Each point carries only its id, kind, local time and position. Notes, names and addresses in the source files are left out, and the source files are not part of this repository.

Regenerate with:

```
uv run --with openpyxl python scripts/build_points.py --scans <scan workbook.xlsx> --soil <export.csv> --sampling <sampling workbook.xlsx>
```

## Fire perimeter

`FIRE_GEOJSON` in `index.html` holds the Old Trails Fire perimeter (incident 2026-WANES-001845) from the WFIGS Interagency Fire Perimeters service of the National Interagency Fire Center. It is the approved public Wildfire Daily Fire Perimeter, mapped by infrared image interpretation, with a polygon date of Aug 5, 2026, 7:45 PM PDT and 3,176 GIS acres. Coordinates are rounded to six decimals.

## Hyperspectral tiles

`HSI_GEOJSON` in `index.html` holds 8 of the 11 flight planning extents in 1195_HSI_Extents_Combined.kmz. Tiles 1195CAHP01, 02 and 04, which the KMZ marks yellow and orange, are left out.
