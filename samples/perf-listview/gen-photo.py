#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
"""Generate assets/photo.jpg (2400x1600, synthetic) so the repository holds no binary image.
Uses Pillow; the pattern only needs to be large and non-trivial to decode."""
import math, sys
from pathlib import Path
try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow (python3 -m pip install pillow) is required to generate assets/photo.jpg")
w, h = 2400, 1600
img = Image.new("RGB", (w, h))
px = img.load()
for y in range(h):
    for x in range(w):
        px[x, y] = (int(127 + 127 * math.sin(x * 0.011)), int(127 + 127 * math.sin(y * 0.017 + x * 0.003)), (x * 7 + y * 3) % 256)
out = Path(__file__).resolve().parent / "assets" / "photo.jpg"
out.parent.mkdir(exist_ok=True)
img.save(out, quality=90)
print(out, out.stat().st_size, "bytes")
