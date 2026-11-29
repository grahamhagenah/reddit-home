"""Cut museum photos of empty frames into images the page can wrap around a painting.

The photos are of empty frames in The Met's Robert Lehman Collection, public domain (Open Access). For
each: find the frame against its pale backdrop, clear the backdrop outside it and inside its opening to
transparent, crop to the frame, and measure how wide the frame is on each side (the slices CSS
border-image needs). Black-and-white photos can be toned to gilt. Each frame is also saved turned a
quarter, so a landscape painting can have a landscape frame and a portrait one a portrait frame.

Run by hand, not by the build: it needs Pillow and NumPy, which the build doesn't.

    python3 tools/cut-frames.py id[:gilt] ...     # Met object ids; writes frames/ and frames/frames.json
"""
import json
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image

LONGEST = 1000  # px; a side of the frame is shown at well under a fifth of this, so it stays sharp
UA = {"User-Agent": "reddit-home frame cutter (personal homepage)"}
ROOT = Path(__file__).resolve().parent.parent


def backdrop_mask(rgb):
    """Pixels that look like the photo's backdrop: close to the color around the photo's edges (white on
    some photos, pale gray on others) and nearly colorless."""
    a = rgb.astype(np.int16)
    edges = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    backdrop = np.median(edges, axis=0)
    if backdrop.mean() < 170:  # the frame fills the photo to its edges: assume the usual white backdrop
        backdrop = np.array([255, 255, 255])
    near = np.abs(a - backdrop).sum(axis=2) < 150
    spread = a.max(axis=2) - a.min(axis=2)
    return near & (spread < 30) & (a.mean(axis=2) > 150)


def flood(mask, seeds):
    """The part of `mask` connected to any of `seeds`."""
    h, w = mask.shape
    out = np.zeros_like(mask)
    q = deque((y, x) for y, x in seeds if mask[y, x])
    for y, x in q:
        out[y, x] = True
    while q:
        y, x = q.popleft()
        for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not out[ny, nx]:
                out[ny, nx] = True
                q.append((ny, nx))
    return out


def gilt(gray):
    """Tone a black-and-white photo as gilding: shadows a warm brown, highlights pale gold."""
    stops = [(0, (28, 18, 8)), (90, (98, 68, 28)), (170, (176, 138, 64)), (230, (232, 204, 138)), (255, (250, 238, 200))]
    lut = np.zeros((256, 3), np.uint8)
    for (x0, c0), (x1, c1) in zip(stops, stops[1:]):
        for x in range(x0, x1 + 1):
            t = (x - x0) / max(1, x1 - x0)
            lut[x] = [round(a + (b - a) * t) for a, b in zip(c0, c1)]
    return lut[gray]


def cut(src, out_dir, name, tone):
    im = Image.open(src).convert("RGB")
    im.thumbnail((LONGEST, LONGEST))
    rgb = np.array(im)
    h, w = rgb.shape[:2]
    back = backdrop_mask(rgb)

    # Backdrop outside the frame: everything pale connected to the photo's edges
    border = [(0, x) for x in range(w)] + [(h - 1, x) for x in range(w)] + \
             [(y, 0) for y in range(h)] + [(y, w - 1) for y in range(h)]
    outside = flood(back, border)
    frame_px = ~outside
    frow, fcol = frame_px.sum(axis=1), frame_px.sum(axis=0)
    rows, cols = np.where(frow > 0.5 * frow.max())[0], np.where(fcol > 0.5 * fcol.max())[0]
    top, bottom, left, right = rows[0], rows[-1], cols[0], cols[-1]

    # The opening: pale area connected to the middle of the frame
    cy, cx = (top + bottom) // 2, (left + right) // 2
    seeds = [(cy + dy, cx + dx) for dy in range(-20, 21, 5) for dx in range(-20, 21, 5)]
    opening = flood(back & ~outside, seeds)
    oy, ox = np.where(opening)
    if len(oy) == 0:
        raise ValueError(f"{name}: no opening found")
    # The opening's straight sides: the rows and columns it fills most of, so a stray pale spot on the
    # frame's inner edge doesn't move them
    orow = opening.sum(axis=1); ocol = opening.sum(axis=0)
    full_rows = np.where(orow > 0.6 * orow.max())[0]; full_cols = np.where(ocol > 0.6 * ocol.max())[0]
    o_top, o_bottom, o_left, o_right = full_rows[0], full_rows[-1], full_cols[0], full_cols[-1]

    # Colors: the frame toned if asked, and the backdrop and opening cleared
    if tone == "gilt":
        rgb = gilt(np.array(im.convert("L")))
    alpha = np.where(outside | opening, 0, 255).astype(np.uint8)
    rgba = np.dstack([rgb, alpha])[top:bottom + 1, left:right + 1]

    # Slices: the frame's width on each side, a few pixels into the opening so its edge covers the picture's
    pad = 3
    slices = {"top": int(o_top - top + pad), "right": int(right - o_right + pad),
              "bottom": int(bottom - o_bottom + pad), "left": int(o_left - left + pad)}
    picture = Image.fromarray(rgba)
    opening_aspect = (o_right - o_left) / max(1, (o_bottom - o_top))
    # Width relative to the opening, so a broad frame can be drawn a little broader than a slim one
    breadth = sum(slices.values()) / 4 / min(o_right - o_left, o_bottom - o_top)
    made = []
    for turned in (False, True):
        image = picture.transpose(Image.Transpose.ROTATE_270) if turned else picture
        # Turned a quarter clockwise, the left side becomes the top, the top the right, and so on
        sides = ({"top": slices["left"], "right": slices["top"], "bottom": slices["right"], "left": slices["bottom"]}
                 if turned else slices)
        out = out_dir / f"{name}{'-turned' if turned else ''}.webp"
        image.save(out, "WEBP", quality=86, method=6)
        aspect = 1 / opening_aspect if turned else opening_aspect
        print(f"{out.name}: {image.width}x{image.height}, slices {sides}, opening aspect {aspect:.2f}, "
              f"{out.stat().st_size // 1024} KB")
        made.append({"file": out.name, "slice": sides, "aspect": round(float(aspect), 3),
                     "breadth": round(float(breadth), 3)})
    return made


def met(object_id):
    url = f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{object_id}"
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60))




if __name__ == "__main__":
    out_dir = ROOT / "frames"
    src_dir = out_dir / "originals"  # downloads, not committed
    src_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for arg in sys.argv[1:]:
        oid, _, tone = arg.partition(":")
        info = met(oid)
        time.sleep(1)
        if not info.get("isPublicDomain"):
            raise SystemExit(f"{oid} isn't public domain")
        src = src_dir / f"{oid}.jpg"
        if not src.exists():
            src.write_bytes(urllib.request.urlopen(urllib.request.Request(info["primaryImage"], headers=UA),
                                                   timeout=120).read())
        about = {"title": info["title"], "date": info.get("objectDate", ""),
                 "made": info.get("culture") or info.get("country") or "",
                 "link": info.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{oid}"}
        try:
            for version in cut(src, out_dir, f"met-{oid}", tone):
                frames.append({**version, **about})
        except ValueError as error:
            print(f"skipped: {error}")
    (out_dir / "frames.json").write_text(json.dumps(frames, indent=1, ensure_ascii=False) + "\n")
