"""Export the web story map assets: simplified reserves, pilot overlays (PNG in
Web Mercator with bounds) and the numbers the story quotes (story.json)."""
import json
import os
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import yaml
from PIL import Image
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from parkpulse import pilots as P  # noqa: E402
from parkpulse import units as U  # noqa: E402

OUT = os.path.join(ROOT, "web")
ALBERS = "+proj=aea +lat_0=0 +lon_0=25 +lat_1=-24 +lat_2=-33 +datum=WGS84 +units=m +no_defs"
TYPES = {"People and climate": 3, "Mainly people": 2, "Mainly climate": 1, "Lower pressure": 0}


def to_mercator(arr, prof, resampling=Resampling.nearest, max_px=1400):
    src_t, src_crs = prof["transform"], prof["crs"]
    h, w = arr.shape
    t, W, H = calculate_default_transform(src_crs, "EPSG:3857", w, h, *array_bounds(h, w, src_t))
    scale = max(1.0, max(W, H) / max_px)
    W2, H2 = int(W / scale), int(H / scale)
    t2 = t * t.scale(W / W2, H / H2)
    dst = np.full((H2, W2), np.nan, "float32")
    reproject(arr.astype("float32"), dst, src_transform=src_t, src_crs=src_crs, dst_transform=t2,
              dst_crs="EPSG:3857", resampling=resampling, src_nodata=np.nan, dst_nodata=np.nan)
    left, bottom, right, top = array_bounds(H2, W2, t2)
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    (lo0, la0), (lo1, la1) = tr.transform(left, bottom), tr.transform(right, top)
    return dst, [[round(lo0, 5), round(la1, 5)], [round(lo1, 5), round(la1, 5)],
                 [round(lo1, 5), round(la0, 5)], [round(lo0, 5), round(la0, 5)]]


def ramp(stops):
    """stops: list of (value, '#rrggbb', alpha 0-255) -> function array -> RGBA."""
    vals = np.array([s[0] for s in stops], float)
    cols = np.array([[int(s[1][i:i + 2], 16) for i in (1, 3, 5)] + [s[2]] for s in stops], float)

    def f(a):
        out = np.zeros(a.shape + (4,), "uint8")
        ok = np.isfinite(a)
        x = np.clip(a[ok], vals[0], vals[-1])
        for ch in range(4):
            out[..., ch][ok] = np.interp(x, vals, cols[:, ch]).round().astype("uint8")
        return out
    return f


GREEN_TREND = ramp([(-10, "#8C5A2B", 230), (-2, "#D9B98C", 150), (0, "#F2EFE6", 0),
                    (2, "#A9C98F", 150), (10, "#2F6B3A", 230)])
BARE_TREND = ramp([(-10, "#2F6B3A", 230), (-2, "#A9C98F", 150), (0, "#F2EFE6", 0),
                   (2, "#E2B47F", 160), (10, "#7A3A16", 235)])
WATER = ramp([(10, "#9CC3DD", 0), (25, "#7FB0D6", 170), (100, "#1F5F8B", 240)])
BUILT = {1: (90, 90, 90, 220), 2: (194, 106, 46, 235), 3: (142, 59, 90, 235)}


def save_png(rgba, path, colours=48):
    """Palette PNG (with alpha) keeps the overlays small for the web."""
    img = Image.fromarray(rgba, "RGBA").quantize(colours, method=Image.Quantize.FASTOCTREE)
    img.save(path, optimize=True)


def export_units():
    g = gpd.read_file(os.path.join(ROOT, "data", "outputs", "park_pulse_za.gpkg"), layer="units").to_crs(ALBERS)
    g["geometry"] = g.geometry.simplify(120, preserve_topology=True)
    g = g.to_crs(4326)
    keep = {"uid": "id", "name": "n", "site_type": "t", "kind": "k", "province": "p", "area_km2": "a",
            "people_inside_2025": "pi", "people_ring_2025": "pr", "pop_growth_ring_pct": "pg",
            "built_growth_ring_pct": "bg", "built_share_ring_2025": "bs", "tmax_trend_c_decade": "tt",
            "def_trend_mm_decade": "dt", "warming_2050_c": "w5", "warming_2050_c_ssp585": "w8",
            "ppt_change_2050_pct_ssp245": "pc", "drier_models_ssp245": "dm", "score_dependence": "sd",
            "score_human": "sh", "score_climate": "sc", "small": "sm"}
    out = g[list(keep) + ["geometry"]].rename(columns=keep)
    out["ty"] = g.pressure_type.map(TYPES)
    for c in out.columns:
        if c in ("geometry", "id", "n", "t", "k", "p"):
            continue
        out[c] = out[c].astype(int) if out[c].dtype == bool else out[c].astype(float).round(3 if c in ("sd", "sh", "sc", "tt") else 1)
    out["k"] = out.k.map({"protected_area": "pa", "biosphere_reserve": "br"})
    out.to_file(os.path.join(OUT, "units.geojson"), driver="GeoJSON", COORDINATE_PRECISION=4)


def main():
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config", "park_pulse_za.yaml"), encoding="utf-8"))
    os.makedirs(os.path.join(OUT, "pilots"), exist_ok=True)
    units = U.load_units(cfg, ROOT)
    rings = U.rings(units, cfg["units"]["ring_km"])
    t = pd.read_csv(os.path.join(ROOT, "data", "outputs", "park_pulse_za_indicators.csv")).set_index("uid")
    export_units()
    story = {"run": json.load(open(os.path.join(ROOT, "data", "outputs", "run.json")))["run_id"], "pilots": {}}
    pa = t[t.kind == "protected_area"]
    story["national"] = {
        "n_pa": int(len(pa)), "types": pa.pressure_type.value_counts().to_dict(),
        "tmax_trend_median": round(float(pa.tmax_trend_c_decade.median()), 2),
        "tmax_trend_clear_share": round(float((pa.tmax_trend_c_p < 0.05).mean()), 2),
        "warming_2050_median": round(float(pa.warming_2050_c.median()), 1),
        "warming_2050_ssp585_median": round(float(pa.warming_2050_c_ssp585.median()), 1),
        "drier_all_models": int((pa.drier_models_ssp245 == 10).sum()),
        "built_growth_median": round(float(pa.built_growth_ring_pct.median())),
        "pop_growth_median": round(float(pa.pop_growth_ring_pct.median())),
        "small": int(pa.small.sum()),
    }
    for slug, site in cfg["pilots"]["sites"].items():
        if not os.path.isdir(os.path.join(ROOT, "data", "inputs", "pilots", slug)):
            print(slug, "skipped: no inputs yet")
            continue
        res, rasters = P.analyse(slug, site, units, rings, cfg, ROOT)
        row = t.loc[res["uid"]]
        res["national"] = {k: (None if pd.isna(row[k]) else (float(row[k]) if not isinstance(row[k], str) else row[k]))
                           for k in ["people_inside_2025", "people_ring_2025", "pop_growth_ring_pct", "built_growth_ring_pct",
                                     "tmax_trend_c_decade", "def_trend_mm_decade", "warming_2050_c", "warming_2050_c_ssp585",
                                     "ppt_change_2050_pct_ssp245", "drier_models_ssp245", "score_dependence", "score_human",
                                     "score_climate", "pressure_type"]}
        layers = {}
        if "green_trend" in rasters:
            a, _, prof = rasters["green_trend"]
            m, corners = to_mercator(a, prof, Resampling.average)
            save_png(GREEN_TREND(m), os.path.join(OUT, "pilots", f"{slug}_green.png"))
            layers["green"] = corners
        if "bare_trend" in rasters:
            a, _, prof = rasters["bare_trend"]
            m, corners = to_mercator(a, prof, Resampling.average)
            save_png(BARE_TREND(m), os.path.join(OUT, "pilots", f"{slug}_bare.png"))
            layers["bare"] = corners
        if "water" in rasters:
            late, early, prof = rasters["water"]
            m, corners = to_mercator(late, prof, Resampling.average)
            save_png(WATER(m), os.path.join(OUT, "pilots", f"{slug}_water.png"))
            layers["water"] = corners
        cls, _, prof = rasters["built_class"]
        m, corners = to_mercator(cls.astype("float32"), prof, Resampling.nearest)
        rgba = np.zeros(m.shape + (4,), "uint8")
        for k, c in BUILT.items():
            rgba[m == k] = c
        save_png(rgba, os.path.join(OUT, "pilots", f"{slug}_built.png"))
        layers["built"] = corners
        res["layers"] = layers
        b = gpd.GeoSeries([units[units.uid == res["uid"]].geometry.iloc[0]], crs=units.crs).to_crs(4326)
        res["bounds"] = [round(v, 4) for v in b.total_bounds]
        story["pilots"][slug] = res
        print(slug, "ok")
    with open(os.path.join(OUT, "story.json"), "w", encoding="utf-8") as f:
        json.dump(story, f, separators=(",", ":"))


if __name__ == "__main__":
    main()
