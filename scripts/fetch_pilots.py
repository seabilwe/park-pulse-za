"""Download Landsat-based time series and built-up layers for the pilot
biosphere reserves (plus the 10 km around them).

Digital Earth Africa (no login): fractional cover annual summaries (median
green cover pv_pc_50 and bare ground bs_pc_50, %) and Water Observations
from Space annual frequency, 1990-2024, read from Cloud-Optimised GeoTIFFs
at the pilot's resolution in EPSG:6933.
GHSL GHS-BUILT-S R2023A 100 m tiles for 1990-2030 (2030 is JRC's projection).

Needs GDAL only: python-qgis-ltr scripts/fetch_pilots.py
"""

import json
import os
import sys
import time
import urllib.request
import zipfile

import yaml
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
for k, v in {"GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "3",
             "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "AWS_NO_SIGN_REQUEST": "YES",
             "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.zip"}.items():
    gdal.SetConfigOption(k, v)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAC = "https://explorer.digitalearth.africa/stac/search"
S3 = "https://deafrica-services.s3.af-south-1.amazonaws.com/"
GHSL = ("https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_BUILT_S_GLOBE_R2023A/"
        "GHS_BUILT_S_E{e}_GLOBE_R2023A_54009_100/V1-0/tiles/GHS_BUILT_S_E{e}_GLOBE_R2023A_54009_100_V1_0_R{r}_C{c}.zip")
PRODUCTS = {  # file prefix: (collection, asset)
    "green": ("fc_ls_summary_annual", "pv_pc_50"),
    "bare": ("fc_ls_summary_annual", "bs_pc_50"),
    "water": ("wofs_ls_summary_annual", "frequency"),
}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/geo+json",
                                          "User-Agent": "park-pulse-za/0.1"})
    for i in range(4):
        try:
            return json.load(urllib.request.urlopen(req, timeout=120))
        except Exception as e:
            log("  retry search", i + 1, e)
            time.sleep(5 * (i + 1))
    raise RuntimeError("STAC search failed")


def extent(cfg, name, srs_out, buffer_m):
    ds = ogr.Open(os.path.join(ROOT, cfg["units"]["sacad"]))
    lyr = ds.GetLayer()
    src = lyr.GetSpatialRef()
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    srs_out.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ct = osr.CoordinateTransformation(src, srs_out)
    for f in lyr:
        if f.GetField("CUR_NME") == name:
            g = f.GetGeometryRef().Clone()
            g.Transform(ct)
            x0, x1, y0, y1 = g.GetEnvelope()
            return x0 - buffer_m, y0 - buffer_m, x1 + buffer_m, y1 + buffer_m
    raise KeyError(name)


def bbox_wgs84(b, srs):
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ct = osr.CoordinateTransformation(srs, wgs)
    xs, ys = [], []
    for x in (b[0], b[2]):
        for y in (b[1], b[3]):
            px, py, _ = ct.TransformPoint(x, y)
            xs.append(px)
            ys.append(py)
    return [min(xs), min(ys), max(xs), max(ys)]


def dea(cfg, slug, site, out):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(6933)
    b = extent(cfg, site["name"], srs, cfg["units"]["ring_km"] * 1000 + 2000)
    bb = bbox_wgs84(b, srs)
    y0, y1 = cfg["pilots"]["years"]
    for year in range(y0, y1 + 1):
        need = {k: os.path.join(out, f"{k}_{year}.tif") for k in PRODUCTS}
        if all(os.path.exists(p) for p in need.values()):
            continue
        hrefs = {}
        for col in {c for c, _ in PRODUCTS.values()}:
            r = post(STAC, {"collections": [col], "bbox": bb, "limit": 100,
                            "datetime": f"{year}-01-01/{year}-12-31"})
            hrefs[col] = r["features"]
        for key, (col, asset) in PRODUCTS.items():
            if os.path.exists(need[key]):
                continue
            urls = ["/vsicurl/" + f["assets"][asset]["href"].replace("s3://deafrica-services/", S3)
                    for f in hrefs[col] if asset in f["assets"]]
            if not urls:
                log("  no data", slug, key, year)
                continue
            if key == "water":
                # frequency is Float32 0-1 with NaN for no clear observation: keep it as percent in a byte
                vrt = gdal.Warp("/vsimem/w.tif", urls, dstSRS="EPSG:6933", outputBounds=b, xRes=site["res_m"],
                                yRes=site["res_m"], resampleAlg="average", srcNodata="nan", dstNodata="nan",
                                outputType=gdal.GDT_Float32, multithread=True)
                gdal.Translate(need[key], vrt, outputType=gdal.GDT_Byte, scaleParams=[[0, 1, 0, 100]],
                               noData=255, creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
                vrt = None
                gdal.Unlink("/vsimem/w.tif")
                continue
            gdal.Warp(need[key], urls, dstSRS="EPSG:6933", outputBounds=b, xRes=site["res_m"], yRes=site["res_m"],
                      resampleAlg="average", srcNodata=255, dstNodata=255, outputType=gdal.GDT_Byte,
                      creationOptions=["COMPRESS=DEFLATE", "TILED=YES"], multithread=True)
        log(" ", slug, year, "done")


def ghsl(cfg, slug, site, out):
    srs = osr.SpatialReference()
    srs.ImportFromProj4("+proj=moll +lon_0=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs")
    b = extent(cfg, site["name"], srs, cfg["units"]["ring_km"] * 1000 + 2000)
    tiles = sorted({(int((9_000_000 - y) // 1e6) + 1, int((x + 18_041_000) // 1e6) + 1)
                    for x in (b[0], b[2]) for y in (b[1], b[3])})
    tmp = os.path.join(ROOT, "data", "tmp")
    os.makedirs(tmp, exist_ok=True)
    for e in cfg["pilots"]["built_epochs"]:
        dst = os.path.join(out, f"built_{e}.tif")
        if os.path.exists(dst):
            continue
        srcs = []
        for r, c in tiles:
            z = os.path.join(tmp, f"built_{e}_R{r}_C{c}.zip")
            if not os.path.exists(z):
                urllib.request.urlretrieve(GHSL.format(e=e, r=r, c=c), z)
            tif = [n for n in zipfile.ZipFile(z).namelist() if n.endswith(".tif")][0]
            srcs.append(f"/vsizip/{z}/{tif}")
        gdal.Warp(dst, srcs, outputBounds=b, xRes=100, yRes=100,
                  creationOptions=["COMPRESS=DEFLATE", "TILED=YES"])
        log(" ", slug, "built", e)


if __name__ == "__main__":
    cfg = yaml.safe_load(open(os.path.join(ROOT, "config", "park_pulse_za.yaml"), encoding="utf-8"))
    only = sys.argv[1:]
    for slug, site in cfg["pilots"]["sites"].items():
        if only and slug not in only:
            continue
        out = os.path.join(ROOT, "data", "inputs", "pilots", slug)
        os.makedirs(out, exist_ok=True)
        log("==", site["name"])
        ghsl(cfg, slug, site, out)
        dea(cfg, slug, site, out)
    log("done")
