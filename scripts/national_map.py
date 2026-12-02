"""National map of pressure types (docs/national_pressure_types.png)."""
import os
import sys

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALBERS = "+proj=aea +lat_0=0 +lon_0=25 +lat_1=-24 +lat_2=-33 +datum=WGS84 +units=m +no_defs"
COL = {"People and climate": "#8E3B5A", "Mainly people": "#C26A2E",
       "Mainly climate": "#2F6F9A", "Lower pressure": "#B9BFAE"}
INK, PAPER = "#23312F", "#F6F7F0"


def main(out=os.path.join(ROOT, "docs", "national_pressure_types.png")):
    g = gpd.read_file(os.path.join(ROOT, "data", "outputs", "park_pulse_za.gpkg"), layer="units").to_crs(ALBERS)
    prov = gpd.read_file(os.path.join(ROOT, "data", "inputs", "boundaries", "provinces_za.gpkg"))
    prov = prov.clip((16.0, -35.2, 33.2, -21.8)).to_crs(ALBERS)  # drops the sub-Antarctic islands
    nb = gpd.read_file(os.path.join(ROOT, "data", "inputs", "boundaries", "neighbours.gpkg")).to_crs(ALBERS)
    pa = g[g.kind == "protected_area"].sort_values("area_km2", ascending=False)
    br = g[g.kind == "biosphere_reserve"]
    fig = plt.figure(figsize=(13, 8.6), dpi=150)
    ax = fig.add_axes([0.02, 0.07, 0.74, 0.82])
    fig.patch.set_facecolor(PAPER)
    ax.set_facecolor(PAPER)
    nb.plot(ax=ax, color="#ECEEE4", edgecolor="#D6DACB", linewidth=0.4)
    prov.plot(ax=ax, color="white", edgecolor="#C9CEBB", linewidth=0.6)
    for t, c in COL.items():
        sub = pa[pa.pressure_type == t]
        # small reserves get a visible outline so they do not vanish at national scale
        sub.plot(ax=ax, color=c, edgecolor=c, linewidth=0.8 if t != "Lower pressure" else 0.3)
    br.boundary.plot(ax=ax, color=INK, linewidth=0.9, linestyle=(0, (3, 2)))
    xmin, ymin, xmax, ymax = prov.total_bounds
    ax.set_xlim(xmin - 40e3, xmax + 40e3)
    ax.set_ylim(ymin - 40e3, ymax + 40e3)
    ax.set_axis_off()
    counts = pa.pressure_type.value_counts()
    handles = [Patch(facecolor=c, edgecolor=c, label=f"{t} ({counts.get(t, 0):,})") for t, c in COL.items()]
    handles.append(plt.Line2D([], [], color=INK, linestyle=(0, (3, 2)), label="Biosphere reserve"))
    # legend sits in its own column to the right of the map, clear of every layer
    leg = fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.77, 0.12), frameon=False,
                     fontsize=10, title="Main source of pressure", title_fontsize=10.5)
    leg._legend_box.align = "left"
    fig.text(0.04, 0.95, "Where South Africa's protected areas are under pressure, and from what",
             fontsize=16, color=INK, family="serif")
    fig.text(0.04, 0.915, f"{len(pa):,} protected areas, each with the land 10 km around it. "
             "Human: built-up and population growth 2000–2025. Climate: warming and drying 1991–2025 and to the 2050s.",
             fontsize=9.5, color="#4E5C58")
    fig.text(0.04, 0.03, "PARK-PULSE ZA, Seabilwe Tilodi. Pressure is relative: \"high\" means the top third nationally. "
             "Data: DFFE SAPAD/SACAD 2026 Q2, GHSL R2023A, TerraClimate, WorldClim CMIP6, Natural Earth.",
             fontsize=7.5, color="#4E5C58")
    fig.savefig(out, facecolor=PAPER, bbox_inches="tight")
    return out


if __name__ == "__main__":
    print(main(*sys.argv[1:]))
