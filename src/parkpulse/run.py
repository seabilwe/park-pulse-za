"""One reproducible run: units, indicators, scores, outputs and a run record."""
from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os
import platform

import yaml

from . import __version__
from . import indicators as I
from . import units as U


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def input_files(cfg, root):
    files = [cfg["units"]["sapad"], cfg["units"]["sacad"]]
    files += list(cfg["inputs"]["pop"].values()) + list(cfg["inputs"]["built"].values())
    for d in (cfg["inputs"]["terraclimate_dir"], cfg["inputs"]["worldclim_dir"]):
        files += sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, d, "*.tif")))
    return files


def run(config="config/park_pulse_za.yaml", root=".", out="data/outputs", log=print):
    cfg = yaml.safe_load(open(os.path.join(root, config), encoding="utf-8"))
    files = input_files(cfg, root)
    sums = {f: sha256(os.path.join(root, f)) for f in files if os.path.exists(os.path.join(root, f))}
    h = hashlib.sha256(open(os.path.join(root, config), "rb").read())
    for f in sorted(sums):
        h.update(sums[f].encode())
    run_id = f"{dt.date.today().isoformat()}_{cfg['scenario_id']}_{h.hexdigest()[:8]}"
    log("run", run_id)

    units = U.load_units(cfg, root)
    rings = U.rings(units, cfg["units"]["ring_km"])
    log(f"{len(units)} units, rings of {cfg['units']['ring_km']} km")
    pb = I.people_and_built(units, rings, cfg, root)
    log("people and built-up done")
    oc = I.observed_climate(units, cfg, root)
    log("observed climate done")
    pc = I.projected_climate(units, cfg, root)
    log("projected climate done")
    t = units.set_index("uid")[["wdpa_id", "name", "site_type", "kind", "province", "declared", "small"]]
    t = t.join(pb).join(oc).join(pc)
    t = I.score(t, cfg)

    os.makedirs(os.path.join(root, out), exist_ok=True)
    g = units.set_index("uid")[["geometry"]].join(t).reset_index().to_crs("EPSG:4326")
    gpkg = os.path.join(root, out, "park_pulse_za.gpkg")
    if os.path.exists(gpkg):
        os.remove(gpkg)
    g.to_file(gpkg, layer="units", driver="GPKG")
    csv = os.path.join(root, out, "park_pulse_za_indicators.csv")
    t.reset_index().to_csv(csv, index=False, float_format="%.4g")
    series = oc.attrs.get("series", {})
    for var, tab in series.items():
        tab.to_csv(os.path.join(root, out, f"series_{var}.csv"), float_format="%.4g")

    rec = {
        "run_id": run_id, "model": cfg["model"], "version": __version__,
        "finished": dt.datetime.now().isoformat(timespec="seconds"),
        "python": platform.python_version(), "config": config,
        "inputs": sums, "units": len(units),
        "types": t["pressure_type"].value_counts().to_dict(),
        "outputs": [os.path.relpath(p, root) for p in (gpkg, csv)],
    }
    with open(os.path.join(root, out, "run.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2, default=str)
    log("types:", rec["types"])
    return t, g, rec
