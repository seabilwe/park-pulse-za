"""Download the open inputs for PARK-PULSE ZA, clipped to South Africa.

Needs only GDAL and NumPy, so it runs in the QGIS Python (OSGeo4W Shell:
`python-qgis-ltr scripts/fetch_inputs.py`) or any Python with GDAL.
Each step is skipped if its output already exists, so a stopped run can
simply be started again. Global downloads are deleted once clipped.

Outputs (data/inputs/):
  ghsl/pop_2000.tif, pop_2025.tif            GHSL GHS-POP R2023A, 30 arc-second (~1 km), people
  ghsl/built_2000.tif, built_2025.tif        GHSL GHS-BUILT-S R2023A, 30 arc-second, built-up m2 per cell
  terraclimate/{tmax,ppt,def}_{year}.tif     TerraClimate annual tmax mean (deg C), ppt and def sums (mm), 1991-2025
  worldclim/base_bio.tif                     WorldClim 2.1 1970-2000 bio1 (deg C) and bio12 (mm), 10 arc-minute
  worldclim/{gcm}_{ssp}_2041-2060.tif        WorldClim CMIP6 downscaled bio1 and bio12, 2041-2060
"""

import os
import sys
import time
import urllib.request
import zipfile

import numpy as np
from osgeo import gdal

gdal.UseExceptions()
gdal.SetConfigOption("GDAL_HTTP_MAX_RETRY", "4")
gdal.SetConfigOption("GDAL_HTTP_RETRY_DELAY", "3")
gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "inputs")
TMP = os.path.join(ROOT, "data", "tmp")
# West, north, east, south (GDAL projWin order), with a margin around South Africa
WIN = [16.0, -21.8, 33.2, -35.2]
UA = {"User-Agent": "park-pulse-za/0.1 (+https://github.com/seabilwe/park-pulse-za)"}

GHSL = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/"
GHSL_FILES = {
    "pop_2000": GHSL + "GHS_POP_GLOBE_R2023A/GHS_POP_E2000_GLOBE_R2023A_4326_30ss/V1-0/GHS_POP_E2000_GLOBE_R2023A_4326_30ss_V1_0.zip",
    "pop_2025": GHSL + "GHS_POP_GLOBE_R2023A/GHS_POP_E2025_GLOBE_R2023A_4326_30ss/V1-0/GHS_POP_E2025_GLOBE_R2023A_4326_30ss_V1_0.zip",
    "built_2000": GHSL + "GHS_BUILT_S_GLOBE_R2023A/GHS_BUILT_S_E2000_GLOBE_R2023A_4326_30ss/V1-0/GHS_BUILT_S_E2000_GLOBE_R2023A_4326_30ss_V1_0.zip",
    "built_2025": GHSL + "GHS_BUILT_S_GLOBE_R2023A/GHS_BUILT_S_E2025_GLOBE_R2023A_4326_30ss/V1-0/GHS_BUILT_S_E2025_GLOBE_R2023A_4326_30ss_V1_0.zip",
}
TC = ("https://thredds.northwestknowledge.net/thredds/ncss/TERRACLIMATE_ALL/data/"
      "TerraClimate_{v}_{y}.nc?var={v}&north=-21.8&south=-35.2&west=16.0&east=33.2"
      "&horizStride=2&temporal=all&accept=netcdf")
TC_YEARS = range(1991, 2026)
TC_VARS = {"tmax": "mean", "ppt": "sum", "def": "sum"}
WC_BASE = "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_10m_bio.zip"
WC_FUT = "https://geodata.ucdavis.edu/cmip6/10m/{g}/{s}/wc2.1_10m_bioc_{g}_{s}_2041-2060.tif"
GCMS = ["ACCESS-CM2", "CMCC-ESM2", "EC-Earth3-Veg", "GISS-E2-1-G", "INM-CM5-0",
        "IPSL-CM6A-LR", "MIROC6", "MPI-ESM1-2-HR", "MRI-ESM2-0", "UKESM1-0-LL"]
SSPS = ["ssp245", "ssp585"]

CO = ["COMPRESS=DEFLATE", "PREDICTOR=2", "TILED=YES"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def download(url, path, tries=4):
    for i in range(tries):
        try:
            part = path + ".part"
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(part, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(part, path)
            return path
        except Exception as e:  # network hiccup: wait and retry
            log("  retry", i + 1, "for", url.split("/")[-1][:60], "-", e)
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"Could not download {url}")


def ghsl():
    os.makedirs(os.path.join(OUT, "ghsl"), exist_ok=True)
    for key, url in GHSL_FILES.items():
        dst = os.path.join(OUT, "ghsl", key + ".tif")
        if os.path.exists(dst):
            continue
        z = os.path.join(TMP, url.split("/")[-1])
        if not os.path.exists(z):
            log("downloading", key, "(global file, clipped afterwards)")
            download(url, z)
        tif = [n for n in zipfile.ZipFile(z).namelist() if n.lower().endswith(".tif")][0]
        gdal.Translate(dst, f"/vsizip/{z}/{tif}", projWin=WIN, creationOptions=CO)
        os.remove(z)
        log("  ->", dst)


def terraclimate():
    d = os.path.join(OUT, "terraclimate")
    os.makedirs(d, exist_ok=True)
    for v, how in TC_VARS.items():
        for y in TC_YEARS:
            dst = os.path.join(d, f"{v}_{y}.tif")
            if os.path.exists(dst):
                continue
            nc = os.path.join(TMP, f"tc_{v}_{y}.nc")
            try:
                download(TC.format(v=v, y=y), nc)
            except RuntimeError as e:
                log("  skip", v, y, e)
                continue
            ds = gdal.Open(f'NETCDF:"{nc}":{v}')
            arr = ds.ReadAsArray().astype("float64")  # (12, rows, cols)
            if arr.ndim == 2 or arr.shape[0] != 12:
                raise RuntimeError(f"expected 12 months in {nc}, got shape {arr.shape}")
            b = ds.GetRasterBand(1)
            scale, offset = b.GetScale() or 1.0, b.GetOffset() or 0.0
            nd = b.GetNoDataValue()
            if nd is not None:
                arr[arr == nd] = np.nan
            arr = arr * scale + offset
            out = np.nanmean(arr, axis=0) if how == "mean" else np.nansum(arr, axis=0)
            out[np.all(np.isnan(arr), axis=0)] = np.nan
            gt = list(ds.GetGeoTransform())
            if gt[5] > 0:  # NetCDF south-up: flip to north-up
                out = out[::-1]
                gt[3] = gt[3] + gt[5] * ds.RasterYSize
                gt[5] = -gt[5]
            drv = gdal.GetDriverByName("GTiff")
            o = drv.Create(dst, out.shape[1], out.shape[0], 1, gdal.GDT_Float32, options=CO)
            o.SetGeoTransform(gt)
            o.SetProjection('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]')
            ob = o.GetRasterBand(1)
            ob.SetNoDataValue(-9999)
            ob.WriteArray(np.where(np.isnan(out), -9999, out).astype("float32"))
            o = ds = None
            os.remove(nc)
            log("  terraclimate", v, y)


def worldclim():
    d = os.path.join(OUT, "worldclim")
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, "base_bio.tif")
    if not os.path.exists(base):
        z = os.path.join(TMP, "wc2.1_10m_bio.zip")
        if not os.path.exists(z):
            download(WC_BASE, z)
        b1 = gdal.Translate("/vsimem/b1.tif", f"/vsizip/{z}/wc2.1_10m_bio_1.tif", projWin=WIN)
        b12 = gdal.Translate("/vsimem/b12.tif", f"/vsizip/{z}/wc2.1_10m_bio_12.tif", projWin=WIN)
        vrt = gdal.BuildVRT("/vsimem/base.vrt", [b1, b12], separate=True)
        gdal.Translate(base, vrt, creationOptions=CO)
        b1 = b12 = vrt = None
        os.remove(z)
        log("  ->", base)
    for g in GCMS:
        for s in SSPS:
            dst = os.path.join(d, f"{g}_{s}_2041-2060.tif")
            if os.path.exists(dst):
                continue
            try:
                gdal.Translate(dst, "/vsicurl/" + WC_FUT.format(g=g, s=s), projWin=WIN,
                               bandList=[1, 12], creationOptions=CO)
                log("  worldclim", g, s)
            except Exception as e:
                log("  skip", g, s, str(e)[:100])
                if os.path.exists(dst):
                    os.remove(dst)


if __name__ == "__main__":
    os.makedirs(TMP, exist_ok=True)
    steps = sys.argv[1:] or ["worldclim", "terraclimate", "ghsl"]
    for step in steps:
        log("== step", step)
        globals()[step]()
    log("done")
