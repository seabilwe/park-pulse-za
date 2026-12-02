"""Detailed look at the pilot biosphere reserves from Landsat time series
(Digital Earth Africa) and GHSL built-up layers."""
from __future__ import annotations

import glob
import json
import os
import re
import warnings

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import rasterize

NODATA = 255


def _stack(folder, prefix):
    files = {}
    for f in glob.glob(os.path.join(folder, f"{prefix}_*.tif")):
        m = re.search(rf"{prefix}_(\d{{4}})\.tif$", f)
        if m:
            files[int(m.group(1))] = f
    years = sorted(files)
    arrs, prof = [], None
    for y in years:
        with rasterio.open(files[y]) as src:
            a = src.read(1).astype("float32")
            a[a == NODATA] = np.nan
            arrs.append(a)
            prof = src.profile
    return np.array(years), (np.stack(arrs) if arrs else None), prof


def pixel_trend(years, stack, min_years=15):
    """OLS slope per pixel (units per year) over the valid years, and the
    number of valid years. Vectorised; pixels with too few years get NaN."""
    t = years.astype("float64")[:, None, None] - years.mean()
    ok = np.isfinite(stack)
    n = ok.sum(0)
    y = np.where(ok, stack, 0.0)
    tt = np.where(ok, t, 0.0)
    st, sy = tt.sum(0), y.sum(0)
    stt, sty = (tt * tt).sum(0), (tt * y).sum(0)
    den = n * stt - st * st
    with np.errstate(invalid="ignore", divide="ignore"):
        slope = (n * sty - st * sy) / den
    slope[(n < min_years) | (den == 0)] = np.nan
    return slope, n


def masks(site_geom, ring_geom, prof):
    shape = (prof["height"], prof["width"])
    tr = prof["transform"]
    inside = rasterize([(site_geom, 1)], out_shape=shape, transform=tr, fill=0).astype(bool)
    ring = rasterize([(ring_geom, 1)], out_shape=shape, transform=tr, fill=0).astype(bool)
    return inside, ring & ~inside


def series(years, stack, inside, ring, min_cover=0.6):
    """Mean per year inside and in the ring; years where under min_cover of
    the area has a clear observation are left out (Landsat 7 stripes, cloud)."""
    out = []
    for i, y in enumerate(years):
        a = stack[i]
        row = {"year": int(y)}
        for k, m in (("inside", inside), ("ring", ring)):
            v = a[m]
            cov = np.isfinite(v).mean() if v.size else 0
            row[k] = float(np.nanmean(v)) if cov >= min_cover else None
            row[f"{k}_cover"] = round(float(cov), 3)
        out.append(row)
    return out


def water_area(years, stack, inside, ring, cell_km2, wet=50, min_cover=0.6):
    """Area that was water at least `wet` % of the clear observations in a year."""
    out = []
    for i, y in enumerate(years):
        a = stack[i]
        row = {"year": int(y)}
        for k, m in (("inside", inside), ("ring", ring)):
            v = a[m]
            cov = np.isfinite(v).mean() if v.size else 0
            row[k] = float((v >= wet).sum() * cell_km2) if cov >= min_cover else None
        out.append(row)
    return out


def built(folder, epochs, site_geom, ring_geom, share=0.2):
    """Built-up km2 per epoch (GHSL, m2 per 100 m cell) inside and in the ring,
    and a class raster: 1 built by the first epoch, 2 added up to 2020,
    3 projected 2020-2030. A cell counts as built from `share` of its area."""
    res = {}
    first = None
    cls = None
    prof = None
    for e in epochs:
        with rasterio.open(os.path.join(folder, f"built_{e}.tif")) as src:
            a = src.read(1).astype("float64")
            prof = src.profile
            crs = src.crs
        if cls is None:
            inside, ring = masks(gpd.GeoSeries([site_geom], crs="EPSG:4326").to_crs(crs).iloc[0],
                                 gpd.GeoSeries([ring_geom], crs="EPSG:4326").to_crs(crs).iloc[0], prof)
            cls = np.zeros(a.shape, "uint8")
        b = a >= share * 10_000
        if first is None:
            first = e
            cls[b] = 1
        elif e <= 2020:
            cls[b & (cls == 0)] = 2
        else:
            cls[b & (cls == 0)] = 3
        res[int(e)] = {"inside_km2": float(a[inside].sum() / 1e6), "ring_km2": float(a[ring].sum() / 1e6)}
    return res, cls, prof


def analyse(slug, site, units, rings, cfg, root=".", out_dir="data/outputs/pilots"):
    folder = os.path.join(root, "data", "inputs", "pilots", slug)
    u = units[units.name == site["name"]].iloc[0]
    r = rings[rings.uid == u.uid].iloc[0]
    site_wgs = gpd.GeoSeries([u.geometry], crs=units.crs).to_crs("EPSG:4326").iloc[0]
    ring_wgs = gpd.GeoSeries([r.geometry], crs=units.crs).to_crs("EPSG:4326").iloc[0]
    result = {"slug": slug, "name": site["name"], "uid": u.uid, "area_km2": float(u.area_km2)}
    rasters = {}
    wet = None

    for key in ("water", "green", "bare"):
        years, stack, prof = _stack(folder, key)
        if stack is None:
            continue
        g6933 = gpd.GeoSeries([site_wgs], crs="EPSG:4326").to_crs(prof["crs"]).iloc[0]
        r6933 = gpd.GeoSeries([ring_wgs], crs="EPSG:4326").to_crs(prof["crs"]).iloc[0]
        inside, ring = masks(g6933, r6933, prof)
        cell_km2 = abs(prof["transform"].a * prof["transform"].e) / 1e6
        if key == "water":
            result["water_km2"] = water_area(years, stack, inside, ring, cell_km2)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                early = np.nanmean(stack[(years >= 1990) & (years <= 1999)], axis=0)
                late = np.nanmean(stack[years >= 2015], axis=0)
            rasters["water"] = (np.where(np.isfinite(late), late, np.nan), np.where(np.isfinite(early), early, np.nan), prof)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                wet = np.nanmean(stack, axis=0) >= 50   # dams and pans: vegetation cover is not meaningful
            result["water_masked_km2"] = float(wet.sum() * cell_km2)
            continue
        if wet is not None and wet.shape == stack.shape[1:]:
            stack = np.where(wet[None], np.nan, stack)
            # dams, pans and sea are not land, so they do not count against cloud cover
            inside, ring = inside & ~wet, ring & ~wet
        result[f"{key}_series"] = series(years, stack, inside, ring)
        slope, n = pixel_trend(years, stack)
        dec = slope * 10
        rasters[f"{key}_trend"] = (dec, None, prof)
        for k, m in (("inside", inside), ("ring", ring)):
            v = dec[m]
            v = v[np.isfinite(v)]
            result[f"{key}_trend_{k}"] = {
                "median_pct_per_decade": float(np.median(v)) if v.size else None,
                "share_up": float((v > 2).mean()) if v.size else None,
                "share_down": float((v < -2).mean()) if v.size else None,
            }
        result["years"] = [int(years.min()), int(years.max())]

    b, cls, bprof = built(folder, cfg["pilots"]["built_epochs"], site_wgs, ring_wgs)
    result["built_km2"] = b
    rasters["built_class"] = (cls, None, bprof)

    os.makedirs(os.path.join(root, out_dir), exist_ok=True)
    with open(os.path.join(root, out_dir, f"{slug}.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    return result, rasters
