"""Study units: protected areas (SAPAD) and biosphere reserves (SACAD), each
with a ring: the land within ring_km of its edge, outside the unit itself."""
from __future__ import annotations

import geopandas as gpd
import pandas as pd
import shapely
from shapely import make_valid


def _areal(x):
    """Keep only the polygon parts of a geometry (make_valid can add lines)."""
    if x.geom_type in ("Polygon", "MultiPolygon"):
        return x
    parts = [p for p in shapely.get_parts(x) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else shapely.Polygon()


def _clean(g):
    g = g[g.geometry.notna() & ~g.geometry.is_empty].copy()
    g["geometry"] = [_areal(x if x.is_valid else make_valid(x)) for x in g.geometry]
    return g[~g.geometry.is_empty]


def load_units(cfg, root="."):
    u = cfg["units"]
    sap = gpd.read_file(f"{root}/{u['sapad']}")
    sap = sap[~sap.SITE_TYPE.isin(u["exclude_site_types"])]
    sap = sap.assign(kind="protected_area")
    sac = gpd.read_file(f"{root}/{u['sacad']}")
    sac = sac[sac.SITE_TYPE == "Biosphere Reserve"].assign(kind="biosphere_reserve")
    cols = ["WDPAID", "CUR_NME", "SITE_TYPE", "kind", "geometry"]
    extra = ["PROVINCE", "D_DCLAR"]
    g = pd.concat([sap[cols + [c for c in extra if c in sap]], sac[cols + ["D_DCLAR"]]], ignore_index=True)
    g = gpd.GeoDataFrame(g, geometry="geometry", crs=sap.crs)
    g = g.rename(columns={"WDPAID": "wdpa_id", "CUR_NME": "name", "SITE_TYPE": "site_type",
                          "PROVINCE": "province", "D_DCLAR": "declared"})
    g["uid"] = [("BR-" if k == "biosphere_reserve" else "PA-") + str(int(i)) for k, i in zip(g.kind, g.wdpa_id)]
    if g.uid.duplicated().any():
        raise ValueError("duplicate unit ids: " + ", ".join(g.uid[g.uid.duplicated()]))
    g["declared"] = pd.to_datetime(g["declared"], errors="coerce").dt.year
    if "bbox" in u:
        w, s_, e, n = u["bbox"]
        pt = g.geometry.representative_point()
        g = g[(pt.x >= w) & (pt.x <= e) & (pt.y >= s_) & (pt.y <= n)]
    g = _clean(g.to_crs(cfg["crs_equal_area"]))
    g["area_km2"] = g.area / 1e6
    g["small"] = g.area_km2 < cfg["units"]["small_km2"]
    return g.reset_index(drop=True)


def rings(units, ring_km):
    """Land within ring_km of each unit, excluding the unit itself."""
    r = units[["uid"]].copy()
    r["geometry"] = [geom.buffer(ring_km * 1000.0, 16).difference(geom) for geom in units.geometry]
    return gpd.GeoDataFrame(r, geometry="geometry", crs=units.crs)
