"""Zonal statistics, trends and scores."""
from __future__ import annotations

import numpy as np
import pandas as pd
from exactextract import exact_extract
from scipy import stats as st


def zonal(raster, polys, op, crs_raster="EPSG:4326"):
    """op over each polygon, weighting cells by the share they cover.
    Returns a Series indexed by uid. Polygons narrower than a cell still get
    a value from the cells they touch."""
    v = polys.to_crs(crs_raster)
    df = exact_extract(raster, v, [op], include_cols=["uid"], output="pandas")
    return df.set_index("uid")[op]


def trend(years, values):
    """Theil-Sen slope per year and Mann-Kendall p-value (via Kendall's tau).
    NaN-safe; returns (nan, nan) with fewer than 8 valid years."""
    y = np.asarray(values, float)
    x = np.asarray(years, float)
    ok = np.isfinite(y)
    if ok.sum() < 8:
        return np.nan, np.nan
    slope = st.theilslopes(y[ok], x[ok])[0]
    p = st.kendalltau(x[ok], y[ok]).pvalue
    return float(slope), float(p)


def pct_rank(s):
    """Percentile rank in [0, 1]; ties share the average rank; NaN stays NaN."""
    s = pd.Series(s, dtype=float)
    n = s.notna().sum()
    if n <= 1:
        return s.where(s.isna(), 0.5)
    return (s.rank(method="average") - 1) / (n - 1)


def group_score(df, cols):
    """Mean percentile rank of the columns; units missing every column get NaN."""
    ranks = pd.concat([pct_rank(df[c]) for c in cols], axis=1)
    return ranks.mean(axis=1, skipna=True)


def pressure_type(human, climate, high, labels):
    h = np.asarray(human, float) >= high
    c = np.asarray(climate, float) >= high
    out = np.where(h & c, labels["both"], np.where(h, labels["human"],
                   np.where(c, labels["climate"], labels["lower"])))
    missing = np.isnan(np.asarray(human, float)) | np.isnan(np.asarray(climate, float))
    return np.where(missing, "Not scored", out)
