# PARK-PULSE ZA

Which of South Africa's protected areas and biosphere reserves are under the most pressure, from what, and who depends on them?

PARK-PULSE ZA measures every declared terrestrial protected area in the country (1,704 from DFFE's SAPAD, 2026 Q2) and the ten UNESCO biosphere reserves (SACAD). Each one is measured together with the land within 10 km of its edge, where people and land use meet the reserve. The result is a pressure type for each reserve, not a single "doom score":

| Pressure type | Protected areas | Meaning |
|---|---|---|
| People and climate | 106 | top third nationally for both human and climate pressure |
| Mainly people | 454 | top third for human pressure only |
| Mainly climate | 457 | top third for climate pressure only |
| Lower pressure | 687 | in neither top third |

![Pressure types of South Africa's protected areas](docs/national_pressure_types.png)

## What it measures

| Group | Indicators | Source |
|---|---|---|
| Who depends on it | people living inside, people within 10 km, people within 10 km per km² of reserve | GHSL GHS-POP R2023A, 2025 |
| Human pressure | built-up share of the 10 km ring (2025), growth of built-up land in the ring 2000–2025, population growth in the ring 2000–2025, built-up share inside the reserve | GHSL GHS-BUILT-S and GHS-POP R2023A |
| Climate pressure | observed trend in maximum temperature and in climatic water deficit, 1991–2025 (Theil–Sen slope, Mann–Kendall test); projected warming and rainfall change by 2041–2060 under SSP2-4.5 (median of 10 CMIP6 models) | TerraClimate; WorldClim 2.1 CMIP6 |

Each indicator is ranked among all units. The ranks in a group are averaged, and that average is ranked again, so a group score of 0.67 or more means the reserve is in the top third nationally. SSP5-8.5 results and the number of models that agree on drying are reported alongside. Every threshold lives in `config/park_pulse_za.yaml`.

## First results (run `2026-12-02_za-parks-v01_f27a0ff5`)

* **Warming is almost everywhere.** The median protected area warmed by 0.31 °C per decade in maximum temperature since 1991, and the trend is statistically clear for 76% of them. By 2041–2060 the median reserve is about 1.9 °C warmer than 1970–2000 under SSP2-4.5, and about 2.5 °C under SSP5-8.5.
* **Drying is regional.** All ten climate models agree on less rainfall for 179 protected areas, almost all in the Western Cape's winter-rainfall region.
* **Human pressure follows the cities and the coast.** Built-up land in the median reserve's 10 km ring grew by 65% between 2000 and 2025, and population by 26%. The highest pressure is around Gauteng and Tshwane, the KwaZulu-Natal coast, and the Cape Town region.
* **Climate pressure dominates the interior.** The Kalahari, the Karoo, the Free State and North West rank highest, with the fastest warming and the fastest-rising water deficit.
* **The three pilot biosphere reserves differ:** Magaliesberg is *people and climate*, Kogelberg *mainly people* (its climate pressure comes as drying, not heat), and Kruger to Canyons *lower pressure*, though over 1.3 million people live inside it.

These are national screening results at 1 km (people, built-up) and 4–18 km (climate). The next phase looks at the three pilot biosphere reserves in detail with Landsat and Sentinel-2 time series from Digital Earth Africa and a land-change projection.

## Run it

```bash
pip install -r requirements.txt
# 1. SAPAD and SACAD from https://egis.environment.gov.za (free login), unzipped to data/raw/sapad and data/raw/sacad
# 2. Open inputs, clipped to South Africa (needs GDAL; about 1.3 GB downloaded, 30 MB kept):
python scripts/fetch_inputs.py
# 3. The model and the national map:
python scripts/run_model.py
python scripts/national_map.py
python -m pytest -q
```

Outputs go to `data/outputs/`: a GeoPackage of units with every indicator, the indicator table as CSV, yearly climate series per unit, and `run.json` with the run ID, input checksums and results summary.

## Limits

* **Relative, not absolute.** "High" means high compared with other South African reserves, not proof of damage.
* **Coarse grids.** Small reserves (768 are under 10 km²) take their climate values from the region around them.
* **People are not the problem.** Population near a reserve measures dependence and pressure together. A community relying on a reserve's water or grazing is a reason to plan with it, not against it.
* **No sensitive species data**, and no names of individuals or communities.
* **Built-up land and population are modelled.** GHSL estimates them from satellite imagery and census data.

## How to cite

> Tilodi, S.P.L. (2026). *PARK-PULSE ZA: pressure on South Africa's protected areas and biosphere reserves* (Version 0.1.0) [Computer software]. https://github.com/seabilwe/park-pulse-za

## Data and credits

DFFE South African Protected Areas Database and Conservation Areas Database (2026 Q2); European Commission JRC Global Human Settlement Layer (GHS-POP and GHS-BUILT-S, R2023A); TerraClimate (Abatzoglou et al. 2018, Climatology Lab); WorldClim 2.1 and CMIP6 downscaled projections (Fick & Hijmans 2017); Natural Earth. DFFE data are not redistributed here: download them from DFFE.

Built by Seabilwe Tilodi as a personal project with open data, not affiliated with or endorsed by any organisation whose data are used. Licence: MIT.
