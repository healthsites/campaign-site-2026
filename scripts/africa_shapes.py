#!/usr/bin/env python3
"""Build the outline map of Africa for /campaigns/ (the "Map" view).

Reads Natural Earth 1:50m country shapes, as packaged by the world-atlas
project (TopoJSON), keeps the 54 countries in data/countries.csv plus
Western Sahara, projects them, simplifies the outlines and writes
data/africa_shapes.json: one SVG path per country. The page draws them
inline, so there are no map tiles to download.

It also adds the medical regions of every country that has a boundary file
(theme/static/geojson/<iso3>_admin1.geojson, field adm1_name), so the map
can show which regions are validated (validated_regions in countries.csv).
Re-run it after adding or changing a boundary file.

Usage:
    python3 scripts/africa_shapes.py                       download and build
    python3 scripts/africa_shapes.py countries-50m.json    build from a saved file

You only need to run this again to change the map's size or level of
detail; statuses never live in this file.

Data: Natural Earth (public domain), via world-atlas 2.0.2 (ISC licence).
Natural Earth draws de facto boundaries. Somaliland is merged into Somalia,
and Western Sahara is kept apart as a disputed territory with no status.
Standard library only.
"""
import argparse
import csv
import json
import math
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTER = ROOT / "data" / "countries.csv"
ADMIN1 = ROOT / "theme" / "static" / "geojson"
REGION_TOLERANCE = 0.3   # medical regions are small at this scale: keep more detail
MIN_REGION_RING = 0.08
OUT = ROOT / "data" / "africa_shapes.json"
SOURCE_URL = "https://cdn.jsdelivr.net/npm/world-atlas@2.0.2/countries-50m.json"

WIDTH = 520            # SVG units; the height follows from the projection
MARGIN = 6
TOLERANCE = 0.55       # Douglas-Peucker tolerance, in SVG units
MIN_RING_AREA = 0.6    # drop specks smaller than this (SVG units squared)
MARKER_AREA = 40       # countries smaller than this also get a round marker
LON0, LAT0 = 17.0, 2.0 # centre of the projection
WINDOW = (-27.0, -36.0, 60.0, 38.5)  # keep land inside lon/lat box: drops far islands (Prince Edward, Rodrigues)

DISPUTED = {"732": ("ESH", "Western Sahara")}
MERGE_BY_NAME = {"Somaliland": "706"}  # drawn as part of Somalia
# Where a country's flag symbols would sit on a neighbour, nudge them (SVG units).
# Senegal's centre falls on The Gambia, so its flags sit a little east, inland.
LABEL_NUDGE = {"SEN": (6, 7)}


def load_topology(source):
    if source:
        return json.loads(Path(source).read_text(encoding="utf-8"))
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "campaigns.healthsites.io"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def decode_arcs(topo):
    """Quantised, delta-encoded arcs -> lists of (lon, lat)."""
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)
    return arcs


def ring(arcs, indexes):
    pts = []
    for i in indexes:
        seg = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts.extend(seg if not pts else seg[1:])
    return pts


def polygons(geom, arcs):
    if geom["type"] == "Polygon":
        return [[ring(arcs, r) for r in geom["arcs"]]]
    if geom["type"] == "MultiPolygon":
        return [[ring(arcs, r) for r in poly] for poly in geom["arcs"]]
    return []


def project(lon, lat):
    """Lambert azimuthal equal-area, centred on Africa. Returns (x, y) with y pointing down."""
    l, p, l0, p0 = map(math.radians, (lon, lat, LON0, LAT0))
    k = math.sqrt(2 / (1 + math.sin(p0) * math.sin(p) + math.cos(p0) * math.cos(p) * math.cos(l - l0)))
    x = k * math.cos(p) * math.sin(l - l0)
    y = k * (math.cos(p0) * math.sin(p) - math.sin(p0) * math.cos(p) * math.cos(l - l0))
    return x, -y


def inside_window(pts):
    w, s, e, n = WINDOW
    return any(w <= lon <= e and s <= lat <= n for lon, lat in pts)


def area(pts):
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))


def centroid(pts):
    a = area(pts)
    if abs(a) < 1e-9:
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        f = x0 * y1 - x1 * y0
        cx += (x0 + x1) * f
        cy += (y0 + y1) * f
    return cx / (6 * a), cy / (6 * a)


def simplify(pts, tol):
    """Douglas-Peucker on an open polyline; keeps both ends."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy) or 1e-12
        best, idx = 0.0, None
        for i in range(a + 1, b):
            px, py = pts[i]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / norm if (dx or dy) else math.hypot(px - ax, py - ay)
            if d > best:
                best, idx = d, i
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def path(rings):
    out = []
    for r in rings:
        coords = [f"{x:.1f} {y:.1f}" for x, y in r]
        out.append("M" + "L".join(coords) + "Z")
    return "".join(out)


def geojson_rings(geometry):
    """Outer rings of a GeoJSON Polygon or MultiPolygon, as (lon, lat) lists."""
    if geometry["type"] == "Polygon":
        return [[tuple(p[:2]) for p in geometry["coordinates"][0]]]
    if geometry["type"] == "MultiPolygon":
        return [[tuple(p[:2]) for p in poly[0]] for poly in geometry["coordinates"]]
    if geometry["type"] == "GeometryCollection":  # some QGIS exports (e.g. Maniema in cod_admin1)
        return [r for g in geometry["geometries"] for r in geojson_rings(g)]
    return []


def region_shapes(isos, fit):
    """Medical regions from the <iso3>_admin1.geojson boundary files, in map units."""
    out = {}
    for iso in sorted(isos):
        f = ADMIN1 / f"{iso.lower()}_admin1.geojson"
        if not f.exists():
            continue
        regions = []
        for feat in json.loads(f.read_text(encoding="utf-8"))["features"]:
            name = (feat.get("properties") or {}).get("adm1_name")
            if not name or not feat.get("geometry"):
                continue
            raw = [[fit(project(lon, lat)) for lon, lat in r] for r in geojson_rings(feat["geometry"])]
            if not raw:
                continue
            rings = [simplify(r, REGION_TOLERANCE) for r in raw if abs(area(r)) >= MIN_REGION_RING]
            rings = [r for r in rings if len(r) >= 4] or [max(raw, key=lambda r: abs(area(r)))]  # keep tiny regions (Dakar, Banjul)
            regions.append({"name": name, "d": path(rings)})
        out[iso] = regions
    return out


def build(topo, iso_by_num):
    arcs = decode_arcs(topo)
    wanted = dict(iso_by_num)
    wanted.update({k: v[0] for k, v in DISPUTED.items()})
    raw = {}  # iso3 -> list of rings in lon/lat (outer rings only; Africa has no holes worth drawing)
    for g in topo["objects"]["countries"]["geometries"]:
        num = g.get("id") or MERGE_BY_NAME.get(g["properties"].get("name"))
        iso = wanted.get(num)
        if not iso:
            continue
        for poly in polygons(g, arcs):
            outer = poly[0]
            if inside_window(outer):
                raw.setdefault(iso, []).append(outer)
    missing = sorted(set(wanted.values()) - set(raw))
    if missing:
        raise SystemExit(f"Error: no shapes found for {', '.join(missing)}")

    projected = {iso: [[project(lon, lat) for lon, lat in r] for r in rings] for iso, rings in raw.items()}
    xs = [x for rs in projected.values() for r in rs for x, _ in r]
    ys = [y for rs in projected.values() for r in rs for _, y in r]
    scale = (WIDTH - 2 * MARGIN) / (max(xs) - min(xs))
    height = round((max(ys) - min(ys)) * scale + 2 * MARGIN)
    fit = lambda p: (MARGIN + (p[0] - min(xs)) * scale, MARGIN + (p[1] - min(ys)) * scale)

    countries, disputed = {}, {}
    for iso, rings in sorted(projected.items()):
        rings = [[fit(p) for p in r] for r in rings]
        sized = sorted(((abs(area(r)), r) for r in rings), key=lambda t: -t[0])
        total = sum(a for a, _ in sized)
        keep = [simplify(r, TOLERANCE) for a, r in sized if a >= MIN_RING_AREA] or [sized[0][1]]
        keep = [r for r in keep if len(r) >= 4] or [sized[0][1]]
        cx, cy = centroid(sized[0][1])
        nx, ny = LABEL_NUDGE.get(iso, (0, 0))
        cx, cy = cx + nx, cy + ny
        entry = {"d": path(keep), "x": round(cx, 1), "y": round(cy, 1), "marker": total < MARKER_AREA}
        if iso in {v[0] for v in DISPUTED.values()}:
            name = next(v[1] for v in DISPUTED.values() if v[0] == iso)
            disputed[iso] = {"name": name, "d": entry["d"]}
        else:
            countries[iso] = entry
    regions = region_shapes(set(iso_by_num.values()), fit)
    return {
        "source": "Natural Earth 1:50m (public domain), via world-atlas 2.0.2 (ISC licence); "
                  "medical regions from the site's <iso3>_admin1.geojson boundary files",
        "projection": f"Lambert azimuthal equal-area, centre {LON0}E {LAT0}N",
        "note": "Simplified outlines. Somaliland is drawn as part of Somalia; Western Sahara as disputed.",
        "width": WIDTH,
        "height": height,
        "countries": countries,
        "disputed": disputed,
        "regions": regions,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("source", nargs="?", help="a saved countries-50m.json (default: download it)")
    args = p.parse_args(argv)
    with REGISTER.open(newline="", encoding="utf-8") as f:
        iso_by_num = {r["iso_num"].zfill(3): r["iso3"] for r in csv.DictReader(f)}
    shapes = build(load_topology(args.source), iso_by_num)
    OUT.write_text(json.dumps(shapes, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    size = OUT.stat().st_size
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(shapes['countries'])} countries, "
          f"{len(shapes['disputed'])} disputed, medical regions for {', '.join(shapes['regions']) or 'none'}, "
          f"{shapes['width']} x {shapes['height']}, {size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
