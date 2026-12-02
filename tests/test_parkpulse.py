"""Offline tests with small synthetic data."""
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from parkpulse import stats as S  # noqa: E402
from parkpulse import units as U  # noqa: E402

ALBERS = "+proj=aea +lat_0=0 +lon_0=25 +lat_1=-24 +lat_2=-33 +datum=WGS84 +units=m +no_defs"
LABELS = {"both": "People and climate", "human": "Mainly people", "climate": "Mainly climate", "lower": "Lower pressure"}


def test_trend_recovers_slope_and_flags_noise():
    yrs = np.arange(1991, 2026)
    s, p = S.trend(yrs, 20 + 0.03 * (yrs - 1991))
    assert s == pytest.approx(0.03) and p < 0.001
    rng = np.random.default_rng(1)
    s, p = S.trend(yrs, rng.normal(0, 1, yrs.size))
    assert abs(s) < 0.05 and p > 0.05


def test_trend_needs_eight_years():
    assert np.isnan(S.trend([2000, 2001, 2002], [1, 2, 3])[0])
    vals = np.r_[np.full(30, np.nan), np.arange(5)]
    assert np.isnan(S.trend(np.arange(35), vals)[0])


def test_pct_rank_bounds_ties_and_nan():
    r = S.pct_rank([10, 20, 20, 40, np.nan])
    assert r.iloc[0] == 0 and r.iloc[3] == 1 and r.iloc[1] == r.iloc[2] and np.isnan(r.iloc[4])
    assert S.pct_rank([5]).iloc[0] == 0.5


def test_group_score_averages_ranks_and_skips_missing():
    df = pd.DataFrame({"a": [1, 2, 3], "b": [3, 2, np.nan]})
    sc = S.group_score(df, ["a", "b"])
    assert sc.iloc[0] == pytest.approx(0.5)      # a=0, b=1
    assert sc.iloc[2] == pytest.approx(1.0)      # only a counts


def test_pressure_types():
    t = S.pressure_type([0.9, 0.9, 0.1, 0.1, np.nan], [0.9, 0.1, 0.9, 0.1, 0.5], 0.67, LABELS)
    assert list(t) == ["People and climate", "Mainly people", "Mainly climate", "Lower pressure", "Not scored"]


def test_rings_exclude_the_unit_and_have_the_right_area():
    u = gpd.GeoDataFrame({"uid": ["A"]}, geometry=[box(0, 0, 10_000, 10_000)], crs=ALBERS)
    r = U.rings(u, 10)
    assert not r.geometry.iloc[0].intersects(box(1, 1, 9_999, 9_999))
    # 10 km buffer of a 10x10 km square minus the square: 4*10*10 + pi*10^2 km2
    assert r.area.iloc[0] / 1e6 == pytest.approx(400 + np.pi * 100, rel=0.01)


def test_zonal_sum_uses_cell_coverage(tmp_path):
    # 1-degree cells of 100 people each; a polygon covering 1.5 cells gets 150
    path = tmp_path / "pop.tif"
    with rasterio.open(path, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32",
                       crs="EPSG:4326", transform=from_origin(20, -20, 1, 1)) as dst:
        dst.write(np.full((1, 4, 4), 100, "float32"))
    poly = gpd.GeoDataFrame({"uid": ["X"]}, geometry=[box(20, -21, 21.5, -20)], crs="EPSG:4326")
    assert S.zonal(str(path), poly, "sum")["X"] == pytest.approx(150, rel=1e-6)


def test_load_units_cleans_and_flags(tmp_path):
    sap = gpd.GeoDataFrame({
        "WDPAID": [1, 2, 3], "CUR_NME": ["Big", "Tiny", "Sea"],
        "SITE_TYPE": ["Nature Reserve", "Nature Reserve", "Marine Protected Area"],
        "PROVINCE": ["X", "X", "X"], "D_DCLAR": ["1990-01-01", None, "2000-01-01"]},
        geometry=[box(25, -30, 25.5, -29.5), box(26, -30, 26.01, -29.99), box(30, -34, 31, -33)], crs="EPSG:4326")
    sac = gpd.GeoDataFrame({
        "WDPAID": [9, 10], "CUR_NME": ["A Biosphere Reserve", "A Ramsar"], "SITE_TYPE": ["Biosphere Reserve", "Ramsar Site"],
        "D_DCLAR": ["2001-01-01", "1990-01-01"]},
        geometry=[box(25, -31, 26, -30), box(27, -31, 27.1, -30.9)], crs="EPSG:4326")
    (tmp_path / "s").mkdir()
    sap.to_file(tmp_path / "s" / "sap.shp")
    sac.to_file(tmp_path / "s" / "sac.shp")
    cfg = {"crs_equal_area": ALBERS, "units": {"sapad": "s/sap.shp", "sacad": "s/sac.shp",
           "exclude_site_types": ["Marine Protected Area"], "ring_km": 10, "small_km2": 10}}
    u = U.load_units(cfg, root=tmp_path)
    assert list(u.uid) == ["PA-1", "PA-2", "BR-9"]
    assert list(u.small) == [False, True, False]
    assert u.declared.iloc[0] == 1990


def test_score_reranks_groups_to_top_third():
    from parkpulse import indicators as I
    rng = np.random.default_rng(3)
    n = 300
    t = pd.DataFrame({"a": rng.random(n), "b": rng.random(n), "c": rng.random(n), "d": rng.random(n)})
    cfg = {"scores": {"dependence": ["a"], "human": ["a", "b"], "climate": ["c", "d"], "high": 0.67}, "types": LABELS}
    out = I.score(t, cfg)
    for g in ("human", "climate"):
        assert out[f"score_{g}"].min() == 0 and out[f"score_{g}"].max() == 1
        assert (out[f"score_{g}"] >= 0.67).mean() == pytest.approx(0.33, abs=0.01)
    assert set(out.pressure_type) <= set(LABELS.values())


def test_pixel_trend_matches_ols_and_skips_short_records():
    from parkpulse import pilots as P
    years = np.arange(1990, 2025)
    stack = np.zeros((years.size, 2, 2), "float32")
    stack[:, 0, 0] = 10 + 0.5 * (years - 1990)          # +5 per decade
    stack[:, 0, 1] = 40 - 0.2 * (years - 1990)
    stack[:, 1, 0] = np.nan                              # never observed
    stack[:20, 1, 1] = np.nan                            # 15 valid years, flat
    slope, n = P.pixel_trend(years, stack)
    assert slope[0, 0] == pytest.approx(0.5) and slope[0, 1] == pytest.approx(-0.2)
    assert np.isnan(slope[1, 0]) and n[1, 1] == 15 and slope[1, 1] == pytest.approx(0)


def test_series_drops_years_with_poor_coverage():
    from parkpulse import pilots as P
    years = np.array([2000, 2001])
    stack = np.full((2, 2, 2), 50, "float32")
    stack[1, :, :1] = np.nan        # half the pixels missing in 2001
    inside = np.ones((2, 2), bool)
    ring = np.zeros((2, 2), bool)
    s = P.series(years, stack, inside, ring, min_cover=0.6)
    assert s[0]["inside"] == 50 and s[1]["inside"] is None and s[1]["inside_cover"] == 0.5
