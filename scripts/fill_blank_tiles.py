"""Write a transparent tile wherever a tile inside the image bounds is missing.

    python scripts/fill_blank_tiles.py tiles/<layer> '{"west": ..., "south": ..., "east": ..., "north": ...}'

gdal2tiles leaves out tiles that hold no imagery. The map asks for every tile that touches
the layer's bounds, so without this step each empty tile is a failed request. The filler is
one 52-byte transparent 512 px WebP image.
"""
import base64
import json
import math
import os
import sys

BLANK = base64.b64decode('UklGRiwAAABXRUJQVlA4TB8AAAAv/8F/EAcQEREQCCT7e89QRP8z/vOf//znP//5z/8BAA==')


def tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    """XYZ tile that holds a point at zoom z."""
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def main():
    root, bounds = sys.argv[1], json.loads(sys.argv[2])
    added = 0
    for name in os.listdir(root):
        if not name.isdigit():
            continue
        z = int(name)
        x0, y0 = tile_xy(bounds['west'], bounds['north'], z)
        x1, y1 = tile_xy(bounds['east'], bounds['south'], z)
        for x in range(x0, x1 + 1):
            os.makedirs(f'{root}/{z}/{x}', exist_ok=True)
            for y in range(y0, y1 + 1):
                path = f'{root}/{z}/{x}/{y}.webp'
                if not os.path.exists(path):
                    with open(path, 'wb') as f:
                        f.write(BLANK)
                    added += 1
    print(f'{added} transparent tiles added under {root}')


if __name__ == '__main__':
    main()
