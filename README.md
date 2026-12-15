# Nepal District Hazard Dataset

Daily climate, recorded disaster incidents and exposure indicators for all 77 districts of Nepal, 1990 to 30 August 2026. Built for analysts who want to study where flood and landslide risk concentrates, and for teaching: every table joins on one district key, and the build is reproducible from public sources.

Version 1.0.0, December 2026. Author: Malik Pelumi Bello (ORCID 0009-0004-0906-2731).

## What is in it

| File | Rows | What it holds |
|---|---|---|
| `climate_hazard_daily.parquet` (also `.csv.gz`) | 1,031,107 | Daily rainfall, temperature, humidity and wind for each district, 1 Jan 1990 to 30 Aug 2026, with a 1991-2020 seasonal rainfall normal, anomaly and extreme-rain flag |
| `hazard_incidents.csv` | 12,512 | Landslide, flood, heavy-rainfall and avalanche incidents recorded in BIPAD, 10 May 2011 to 6 Sep 2026, with deaths, missing, injured, houses, roads and bridges |
| `district_hazard_history.csv` | 77 | Incident, death and loss totals per district from the incident table |
| `district_exposure.csv` | 77 | 2021 census population, area, elevation, slope, steep-terrain share and river measures |
| `district_infrastructure.csv` | 77 | Hospitals, schools, road length, bridges and hydropower capacity |
| `nepal_districts.geojson` | 77 | Simplified district boundaries |
| `data_dictionary.csv` | 101 | Every column: type, unit, description, source |

All tables share `district_id` (NP01 to NP77). Join on it, not on the name.

## Quick start

```python
import pandas as pd

climate = pd.read_parquet("data/climate_hazard_daily.parquet")
incidents = pd.read_csv("data/hazard_incidents.csv", parse_dates=["incident_date"])
districts = pd.read_csv("data/district_exposure.csv")

# monsoon rainfall in the week before each landslide, against that day's normal
slides = incidents[incidents.hazard == "Landslide"].copy()
slides["date"] = slides.incident_date.dt.strftime("%Y-%m-%d")
joined = slides.merge(climate, on=["district_id", "date"], how="left")
print(joined[["rainfall_7day_mm", "rainfall_normal_mm"]].describe())

# steepest districts and their landslide counts
hist = pd.read_csv("data/district_hazard_history.csv")
top = districts.merge(hist[["district_id", "landslide_count"]], on="district_id")
print(top.sort_values("share_area_slope_gt_30deg_pct", ascending=False)
         .head(10)[["district_name", "share_area_slope_gt_30deg_pct", "landslide_count"]])
```

## Sources

| Layer | Source |
|---|---|
| Weather | NASA POWER daily API (PRECTOTCORR, T2M, T2M_MAX, T2M_MIN, RH2M, WS2M) |
| Disaster incidents | BIPAD Portal, Government of Nepal, hazard codes 11, 17, 14, 3 (flood, landslide, heavy rainfall, avalanche) |
| Population | Nepal National Statistics Office, 2021 census, Total Population by Districts (Table 1a) |
| Elevation, slope, rivers | HydroSHEDS v1, 15 arc-second DEM and flow accumulation |
| Roads, bridges, hospitals, schools | OpenStreetMap via Overpass, extracted 5 to 6 Sep 2026 |
| Hydropower | Wikipedia, List of power stations in Nepal, operational plants as of 9 Mar 2026 |
| Boundaries | Acesmndr/nepal-geojson (MIT), 77-district lightweight version |

Licences and required attributions are in [LICENSES.md](LICENSES.md).

## Things to know before you use it

**Rainfall is shared between districts.** NASA POWER's grid is about 50 km wide, coarser than the distance between many district points. The 77 districts have 45 distinct rainfall series, so neighbouring districts often have identical rainfall. `rainfall_series_id` labels them. Treat districts with the same label as one weather observation, for example when you cluster errors or cross-validate.

**The seasonal normal is computed, and it is a normal for the grid cell.** `rainfall_normal_mm` is the 1991-2020 mean for that day of the year over a 15-day window. `rainfall_anomaly_pct` is blank on days where the normal is below 0.5 mm, because a percentage of near zero is not meaningful.

**The 26 August 2026 Bhote Koshi flash flood is in the weather record and absent from the incident table.** The incident table was extracted on 5 to 6 Sep 2026. It holds five flood incidents in Dhading on 26 Aug, each with zero recorded deaths. Its largest single incident is 39 deaths (a landslide in Taplejung, 2015). Event-level casualty totals changed from day to day after the flood; take them from the latest official situation report, not from this table. In Rasuwa, NASA POWER shows 19 mm of rain on 26 Aug and a 132 mm seven-day total.

**BIPAD coverage starts in 2011, and recent years are denser.** Incidents rise from 163 in 2014 to 1,975 in 2024. Part of that is more reporting, so do not read the trend as a change in hazard. Remote districts with few roads probably under-report landslides.

**Loss fields are incomplete.** Estimated loss is non-zero for 22% of incidents. BIPAD's people-affected field is zero for every incident and is left out. Use `families_affected` instead.

**Slope comes from a coarse DEM.** At 15 arc-seconds (about 450 m) the DEM smooths steep ground, so mean slopes of 0.4 to 24 degrees understate local steepness. Use them to rank districts, not for site-level work.

**Some indicators are estimates.** Households are population divided by a national average household size of 4.37. Hospital and school counts from OpenStreetMap understate rural facilities. Bridge counts can overcount, because a long bridge mapped as several ways counts more than once. Hydropower was transcribed by hand from Wikipedia and sums to 3,233 MW against 3,241.6 MW in the source; plants spanning several districts are assigned to the first-listed district, and two plants with no East or West in the source were placed in Nawalparasi West and Rukum West.

**The dataset has no poverty, age or urban-rural indicators.** The 2021 district tables for these were not available from the statistics office portal when the data was built. Join your own if you need them.

**Privacy.** Free-text incident titles, which can name places and households, are not included. Incident coordinates are rounded to about 110 m.

## Rebuild it

The scripts in [`build/`](build/) rebuild every table from the cached source downloads. The original download scripts, including the NASA POWER and BIPAD API clients, are in [`build/source_pipeline/`](build/source_pipeline/).

```bash
uv run --with pandas --with numpy --with rasterio --with shapely --with pyarrow \
    python build/build_release.py --src <source-cache-folder> --out .
uv run --with pandas --with numpy --with pyarrow python build/validate_release.py .
uv run --with pandas --with pyarrow python build/make_dictionary.py .
```

`validate_release.py` runs 30 checks: key integrity, ranges, rolling totals, an unbiased seasonal normal, and totals that match across tables.

## Cite

Bello, M. P. (2026). *Nepal District Hazard Dataset: daily climate, disaster incidents and exposure for 77 districts, 1990 to 2026* (Version 1.0.0) [Data set]. Zenodo. https://doi.org/10.5281/zenodo.24729735

Cite the underlying sources as well: NASA POWER, BIPAD (Government of Nepal), HydroSHEDS (Lehner, Verdin and Jarvis, 2008), OpenStreetMap contributors, and Nepal National Statistics Office.
