"""Indicators per unit: who depends on it, human pressure, climate pressure."""
from __future__ import annotations

import glob
import os
import re

import numpy as np
import pandas as pd
from exactextract import exact_extract

from .stats import group_score, pct_rank, pressure_type, trend, zonal


def people_and_built(units, rings, cfg, root="."):
    """Population and built-up surface inside each unit and in its ring."""
    inp = cfg["inputs"]
    out = pd.DataFrame(index=units.uid)
    for yr, path in inp["pop"].items():
        p = os.path.join(root, path)
        out[f"people_inside_{yr}"] = zonal(p, units, "sum")
        out[f"people_ring_{yr}"] = zonal(p, rings, "sum")
    for yr, path in inp["built"].items():
        p = os.path.join(root, path)
        out[f"built_m2_inside_{yr}"] = zonal(p, units, "sum")
        out[f"built_m2_ring_{yr}"] = zonal(p, rings, "sum")
    area = units.set_index("uid").area_km2
    ring_km2 = pd.Series(rings.area.values / 1e6, index=rings.uid)
    out["area_km2"] = area
    out["ring_km2"] = ring_km2
    out["people_per_km2_park"] = out["people_ring_2025"] / area
    out["pop_growth_ring_pct"] = 100 * (out["people_ring_2025"] - out["people_ring_2000"]) / out["people_ring_2000"].where(out["people_ring_2000"] > 0)
    out["built_share_ring_2025"] = 100 * out["built_m2_ring_2025"] / (ring_km2 * 1e6)
    out["built_share_inside_2025"] = 100 * out["built_m2_inside_2025"] / (area * 1e6)
    b0, b1 = out["built_m2_ring_2000"], out["built_m2_ring_2025"]
    # growth relative to 2000; rings with almost no built-up land in 2000 use
    # a floor of 1 ha so a few new buildings do not read as huge growth
    out["built_growth_ring_pct"] = 100 * (b1 - b0) / np.maximum(b0, 1e4)
    return out


def filled(path, root=".", cells=4):
    """Copy of a coarse climate raster with nodata cells along the coast
    filled from neighbours up to `cells` away, so small coastal reserves that
    fall between land cells still get a value. Cached in data/tmp."""
    import rasterio
    from rasterio.fill import fillnodata
    dst = os.path.join(root, "data", "tmp", "filled_" + os.path.basename(path))
    if os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(path):
        return dst
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with rasterio.open(path) as src:
        prof = src.profile
        bands = []
        for b in range(1, src.count + 1):
            a = src.read(b).astype("float32")
            nd = src.nodata
            ok = np.isfinite(a) & ((a != nd) if nd is not None else True) & (a > -1e30)
            a = fillnodata(np.where(ok, a, 0), mask=ok.astype("uint8"), max_search_distance=cells)
            ok2 = fillnodata(ok.astype("float32"), mask=ok.astype("uint8"), max_search_distance=cells) > 0
            bands.append(np.where(ok2, a, -9999).astype("float32"))
    prof.update(dtype="float32", nodata=-9999, driver="GTiff")
    with rasterio.open(dst, "w", **prof) as out:
        for i, a in enumerate(bands, 1):
            out.write(a, i)
    return dst


def _years(folder, var, y0, y1):
    files = {}
    for f in glob.glob(os.path.join(folder, f"{var}_*.tif")):
        m = re.search(rf"{var}_(\d{{4}})\.tif$", f)
        if m and y0 <= int(m.group(1)) <= y1:
            files[int(m.group(1))] = f
    return dict(sorted(files.items()))


def observed_climate(units, cfg, root="."):
    """Trends 1991-2025 from TerraClimate: zonal mean per year, then a
    Theil-Sen slope per decade with a Mann-Kendall p-value."""
    c = cfg["climate"]
    y0, y1 = c["observed_years"]
    folder = os.path.join(root, cfg["inputs"]["terraclimate_dir"])
    out = pd.DataFrame(index=units.uid)
    series = {}
    for var, label in (("tmax", "tmax_trend_c_decade"), ("ppt", "ppt_trend_mm_decade"),
                       ("def", "def_trend_mm_decade")):
        files = _years(folder, var, y0, y1)
        if not files:
            out[label] = np.nan
            continue
        table = pd.DataFrame({yr: zonal(filled(f, root), units, "mean") for yr, f in files.items()})
        series[var] = table
        res = [trend(table.columns, row.values) for _, row in table.iterrows()]
        out[label] = [10 * s for s, _ in res]
        out[label.replace("_decade", "_p")] = [p for _, p in res]
        if var == "ppt":
            base = table.loc[:, [y for y in table.columns if y <= y0 + 29]].mean(axis=1)
            out["ppt_mean_mm"] = base
    out.attrs["series"] = series
    return out


def projected_climate(units, cfg, root="."):
    """Change by 2041-2060 against 1970-2000 from WorldClim CMIP6: ensemble
    median of warming (deg C) and rainfall change (%), plus how many models
    agree that it gets drier."""
    import rasterio
    folder = os.path.join(root, cfg["inputs"]["worldclim_dir"])
    base = os.path.join(folder, "base_bio.tif")
    out = pd.DataFrame(index=units.uid)
    with rasterio.open(base) as src:
        prof = src.profile
        bb = src.read().astype("float64")
        nd = src.nodata
    if nd is not None:
        bb[bb == nd] = np.nan
    for ssp in cfg["climate"]["ssps"]:
        warm, wet, n = [], [], 0
        for f in sorted(glob.glob(os.path.join(folder, f"*_{ssp}_{cfg['climate']['projection_period']}.tif"))):
            with rasterio.open(f) as src:
                fut = src.read().astype("float64")
                fnd = src.nodata
            if fnd is not None:
                fut[fut == fnd] = np.nan
            dt = fut[0] - bb[0]
            dp = 100 * (fut[1] - bb[1]) / np.where(bb[1] > 0, bb[1], np.nan)
            p = prof.copy()
            p.update(count=2, dtype="float32", nodata=-9999, driver="GTiff")
            path = os.path.join(root, "data", "tmp", "delta_" + os.path.basename(f))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with rasterio.open(path, "w", **p) as dst:
                dst.write(np.where(np.isfinite(dt), dt, -9999).astype("float32"), 1)
                dst.write(np.where(np.isfinite(dp), dp, -9999).astype("float32"), 2)
            path = filled(path, root)
            df = exact_extract(path, units.to_crs("EPSG:4326"), ["mean"], include_cols=["uid"],
                               output="pandas").set_index("uid")
            cols = [c for c in df.columns if c != "uid"]
            warm.append(df[cols[0]])
            wet.append(df[cols[1]])
            n += 1
        if n == 0:
            continue
        W = pd.concat(warm, axis=1)
        P = pd.concat(wet, axis=1)
        out[f"warming_2050_c_{ssp}"] = W.median(axis=1)
        out[f"ppt_change_2050_pct_{ssp}"] = P.median(axis=1)
        out[f"drier_models_{ssp}"] = (P < 0).sum(axis=1)
        out[f"n_models_{ssp}"] = n
    h = cfg["climate"]["headline_ssp"]
    if f"warming_2050_c_{h}" in out:
        out["warming_2050_c"] = out[f"warming_2050_c_{h}"]
        out["drying_2050_pct"] = -out[f"ppt_change_2050_pct_{h}"]
    return out


def score(table, cfg):
    s = cfg["scores"]
    t = table.copy()
    for group in ("dependence", "human", "climate"):
        cols = [c for c in s[group] if c in t]
        # mean of the indicator ranks, ranked again so a score of 0.67 means
        # "more than two thirds of South Africa's protected areas score lower"
        t[f"score_{group}"] = pct_rank(group_score(t, cols)) if cols else np.nan
    t["pressure_type"] = pressure_type(t["score_human"], t["score_climate"], s["high"], cfg["types"])
    return t
