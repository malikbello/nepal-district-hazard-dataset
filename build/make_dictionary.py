"""Write data/data_dictionary.csv and fail if any column of any table is undocumented."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import pandas as pd

D = Path(sys.argv[1]) / "data"

NASA = "NASA POWER daily API (power.larc.nasa.gov), CC BY 4.0"
BIPAD = "BIPAD Portal, Government of Nepal (bipadportal.gov.np)"
HYDRO = "HydroSHEDS v1, 15 arc-second (hydrosheds.org)"
OSM = "OpenStreetMap contributors via Overpass API, ODbL"
CENSUS = "Nepal National Statistics Office, 2021 census"

DOC: dict[str, dict[str, tuple[str, str, str, str]]] = {
    # column: (type, unit, description, source/notes)
    "climate_hazard_daily": {
        "date": ("date", "ISO date", "Calendar day, local standard time.", NASA),
        "district_id": ("string", "", "Stable district key (NP01 to NP77). Join on this, not on the name.", "Project crosswalk"),
        "district_name": ("string", "", "District name, upper case.", "Boundary file"),
        "latitude": ("float", "degrees", "Latitude of the point used to query NASA POWER (a point inside the district).", "Derived from boundary file"),
        "longitude": ("float", "degrees", "Longitude of that point.", "Derived from boundary file"),
        "elevation_district_mean_m": ("float", "m", "Mean elevation of the whole district.", HYDRO),
        "rainfall_mm": ("float", "mm/day", "Daily precipitation (PRECTOTCORR). Satellite and model product on a coarse grid, not a rain gauge. Districts that fall in the same grid cell have identical series: see rainfall_series_id.", NASA),
        "rainfall_3day_mm": ("float", "mm", "Rainfall summed over the day and the two before it. Blank for the first two days of the record.", "Derived"),
        "rainfall_7day_mm": ("float", "mm", "Rainfall summed over the day and the six before it. Blank for the first six days of the record.", "Derived"),
        "rainfall_normal_mm": ("float", "mm/day", "Mean daily rainfall for that day of the year over 1991-2020, smoothed with a 15-day window (7 days either side). 29 Feb is treated as 28 Feb.", "Derived"),
        "rainfall_anomaly_mm": ("float", "mm/day", "rainfall_mm minus rainfall_normal_mm.", "Derived"),
        "rainfall_anomaly_pct": ("float", "%", "rainfall_anomaly_mm as a percentage of rainfall_normal_mm. Blank where the normal is below 0.5 mm/day, where a percentage is not meaningful. A dry day on a day with a positive normal is -100.", "Derived"),
        "extreme_rain_flag": ("int", "0/1", "1 if rainfall_mm is at or above the 99th percentile of wet days (at least 1 mm) in 1991-2020 for that district's series.", "Derived"),
        "temperature_mean_c": ("float", "deg C", "Mean air temperature at 2 m.", NASA),
        "temperature_max_c": ("float", "deg C", "Maximum air temperature at 2 m.", NASA),
        "temperature_min_c": ("float", "deg C", "Minimum air temperature at 2 m.", NASA),
        "relative_humidity_pct": ("float", "%", "Relative humidity at 2 m.", NASA),
        "wind_speed_ms": ("float", "m/s", "Wind speed at 2 m.", NASA),
        "rainfall_series_id": ("string", "", "Label of the rainfall series. Districts with the same label have byte-identical rainfall because NASA POWER's grid (about 50 km) is coarser than the distance between their query points. 77 districts share 45 distinct series.", "Derived"),
        "rainfall_series_n_districts": ("int", "count", "How many districts share this district's rainfall series.", "Derived"),
    },
    "hazard_incidents": {
        "incident_id": ("int", "", "BIPAD incident identifier. Unique in this table.", BIPAD),
        "incident_date": ("date", "ISO date", "Date of the incident in Nepal local time.", BIPAD),
        "reported_date": ("date", "ISO date", "Date the incident was reported, where given. Can be years after the incident.", BIPAD),
        "hazard": ("string", "", "Hazard type: Landslide, Heavy Rainfall, Flood or Avalanche. BIPAD hazard types Glacial lake outburst, Inundation, Rainfall and Soil Erosion were requested and returned no incidents.", BIPAD),
        "hazard_code": ("int", "", "BIPAD hazard code (11 flood, 17 landslide, 14 heavy rainfall, 3 avalanche).", BIPAD),
        "district_id": ("string", "", "District key, assigned by locating the incident point in the district polygons.", "Derived"),
        "district_name": ("string", "", "District name, upper case.", "Derived"),
        "province": ("string", "", "Province name.", "Project crosswalk"),
        "latitude": ("float", "degrees", "Incident latitude, rounded to 3 decimals (about 110 m).", BIPAD),
        "longitude": ("float", "degrees", "Incident longitude, rounded to 3 decimals.", BIPAD),
        "point_snapped_to_nearest_district": ("int", "0/1", "1 if the point fell outside every simplified district polygon and was assigned to the nearest one. 0 for every row in this release.", "Derived"),
        "verified": ("bool", "", "BIPAD verification flag. True for every row in this release.", BIPAD),
        "approved": ("bool", "", "BIPAD approval flag.", BIPAD),
        "report_source": ("string", "", "Reporting channel recorded by BIPAD: nepal_police or other.", BIPAD),
        "loss_record_present": ("bool", "", "Whether a loss record was attached to the incident.", BIPAD),
        "deaths": ("int", "people", "People killed.", BIPAD),
        "missing": ("int", "people", "People missing.", BIPAD),
        "injured": ("int", "people", "People injured.", BIPAD),
        "families_affected": ("int", "families", "Families affected. BIPAD's people-affected field is zero for every incident and is not included.", BIPAD),
        "families_relocated": ("int", "families", "Families relocated.", BIPAD),
        "families_evacuated": ("int", "families", "Families evacuated.", BIPAD),
        "livestock_destroyed": ("int", "animals", "Livestock lost.", BIPAD),
        "houses_destroyed": ("int", "houses", "Houses destroyed.", BIPAD),
        "houses_affected": ("int", "houses", "Houses damaged or affected.", BIPAD),
        "roads_destroyed": ("int", "count", "Roads destroyed.", BIPAD),
        "roads_affected": ("int", "count", "Roads affected.", BIPAD),
        "bridges_destroyed": ("int", "count", "Bridges destroyed.", BIPAD),
        "bridges_affected": ("int", "count", "Bridges affected.", BIPAD),
        "estimated_loss_npr": ("float", "NPR", "Estimated economic loss. Zero or blank for most incidents: loss reporting is inconsistent, so sums understate real loss.", BIPAD),
        "year": ("int", "year", "Calendar year of incident_date.", "Derived"),
    },
    "district_hazard_history": {
        "district_id": ("string", "", "District key.", "Project crosswalk"),
        "district_name": ("string", "", "District name, upper case.", "Boundary file"),
        "incident_count": ("int", "count", "All incidents in hazard_incidents for the district.", "Derived from BIPAD"),
        "flood_count": ("int", "count", "Flood incidents.", "Derived from BIPAD"),
        "landslide_count": ("int", "count", "Landslide incidents.", "Derived from BIPAD"),
        "heavy_rainfall_count": ("int", "count", "Heavy rainfall incidents.", "Derived from BIPAD"),
        "deaths": ("int", "people", "Total deaths in the district's incidents.", "Derived from BIPAD"),
        "missing": ("int", "people", "Total missing.", "Derived from BIPAD"),
        "injured": ("int", "people", "Total injured.", "Derived from BIPAD"),
        "houses_destroyed": ("int", "houses", "Total houses destroyed.", "Derived from BIPAD"),
        "houses_affected": ("int", "houses", "Total houses affected.", "Derived from BIPAD"),
        "estimated_loss_npr_reported": ("int", "NPR", "Sum of reported estimated losses. A lower bound.", "Derived from BIPAD"),
        "first_incident_date": ("date", "ISO date", "Earliest incident date. Blank if the district has none.", "Derived from BIPAD"),
        "last_incident_date": ("date", "ISO date", "Latest incident date. Blank if the district has none.", "Derived from BIPAD"),
    },
    "district_exposure": {
        "district_id": ("string", "", "District key (NP01 to NP77).", "Project crosswalk"),
        "district_name": ("string", "", "District name, upper case.", "Boundary file"),
        "province": ("string", "", "Province name.", "Project crosswalk"),
        "population": ("int", "people", "Resident population.", CENSUS),
        "population_year": ("int", "year", "Census year of the population columns.", CENSUS),
        "sex_ratio_m_per_100_f": ("float", "males per 100 females", "Sex ratio.", CENSUS),
        "population_density_per_km2": ("int", "people/km2", "Population density as published by the census table.", CENSUS),
        "population_growth_rate_pct": ("float", "% per year", "Annual population growth rate.", CENSUS),
        "household_size_assumed": ("float", "people", "National average household size (4.37) used for every district. Not a district figure.", CENSUS),
        "households_estimated": ("int", "households", "population divided by household_size_assumed. An estimate, not a household count.", "Derived"),
        "area_km2": ("float", "km2", "District area computed from the boundary geometry in a Nepal-centred projection.", "Boundary file"),
        "flow_acc_mean": ("float", "cells", "Mean upstream cell count (flow accumulation) over the district. Higher means more river-like cells.", HYDRO),
        "flow_acc_max": ("float", "cells", "Largest flow accumulation in the district, a proxy for the size of the largest river crossing it.", HYDRO),
        "river_cell_count": ("int", "cells", "Number of cells with at least 1,000 upstream cells, classed as river channel.", HYDRO),
        "dist_to_river_mean_km": ("float", "km", "Mean distance from a district cell to the nearest river cell. Uses an approximate cell size of 0.463 km.", HYDRO),
        "dist_to_river_max_km": ("float", "km", "Largest such distance.", HYDRO),
        "has_major_river": ("int", "0/1", "1 if the largest flow accumulation in the district is at least 10,000 upstream cells (a major river).", HYDRO),
        "elevation_mean_m": ("float", "m", "Mean elevation.", HYDRO),
        "elevation_min_m": ("float", "m", "Lowest elevation.", HYDRO),
        "elevation_max_m": ("float", "m", "Highest elevation.", HYDRO),
        "elevation_std_m": ("float", "m", "Standard deviation of elevation.", HYDRO),
        "slope_mean_deg": ("float", "degrees", "Mean slope, computed with cell size in metres. At 15 arc-seconds (about 450 m) the DEM smooths steep terrain, so slopes understate local steepness. Use for ranking districts, not for site-level work.", HYDRO),
        "slope_p90_deg": ("float", "degrees", "90th percentile slope.", HYDRO),
        "slope_max_deg": ("float", "degrees", "99th percentile slope (the true maximum is dominated by single-cell artefacts).", HYDRO),
        "slope_std_deg": ("float", "degrees", "Standard deviation of slope.", HYDRO),
        "share_area_slope_gt_30deg_pct": ("float", "%", "Share of district cells steeper than 30 degrees.", HYDRO),
        "dem_cell_count": ("int", "cells", "Number of DEM cells inside the district.", HYDRO),
    },
    "district_infrastructure": {
        "district_id": ("string", "", "District key.", "Project crosswalk"),
        "district_name": ("string", "", "District name, upper case.", "Boundary file"),
        "hospital_count": ("int", "count", "OpenStreetMap features tagged as hospitals. Rural coverage is uneven, so counts understate real totals.", OSM + ", extracted 5 Sep 2026"),
        "school_count": ("int", "count", "OpenStreetMap features tagged as schools. Same coverage caveat.", OSM + ", extracted 5 Sep 2026"),
        "road_length_km": ("float", "km", "Length of vehicle-accessible roads in OpenStreetMap. Excludes footpaths and tracks by design.", OSM + ", extracted 6 Sep 2026"),
        "road_density_km_per_km2": ("float", "km/km2", "road_length_km divided by district area.", "Derived from OpenStreetMap"),
        "bridge_count": ("int", "count", "OpenStreetMap ways tagged bridge=yes. A long bridge split into several ways is counted more than once, so this can overcount.", OSM + ", extracted 6 Sep 2026"),
        "bridge_length_km": ("float", "km", "Combined length of those bridge ways.", OSM + ", extracted 6 Sep 2026"),
        "hydropower_capacity_mw": ("float", "MW", "Installed capacity of operational hydropower plants as of 9 Mar 2026, transcribed by hand from the Wikipedia list and aggregated to district. The sum is 3,233 MW against 3,241.6 MW in the source. Multi-district cascades are assigned to the first-listed district. Two plants whose source entry did not say East or West were assigned to Nawalparasi West and Rukum West.", "Wikipedia, List of power stations in Nepal, CC BY-SA 4.0"),
        "hydropower_plant_count": ("int", "count", "Number of those plants.", "Wikipedia, List of power stations in Nepal, CC BY-SA 4.0"),
    },
}

FILES = {
    "climate_hazard_daily": pd.read_parquet(D / "climate_hazard_daily.parquet"),
    "hazard_incidents": pd.read_csv(D / "hazard_incidents.csv"),
    "district_hazard_history": pd.read_csv(D / "district_hazard_history.csv"),
    "district_exposure": pd.read_csv(D / "district_exposure.csv"),
    "district_infrastructure": pd.read_csv(D / "district_infrastructure.csv"),
}
FILE_NAME = {
    "climate_hazard_daily": "climate_hazard_daily.csv.gz / .parquet",
    "hazard_incidents": "hazard_incidents.csv",
    "district_hazard_history": "district_hazard_history.csv",
    "district_exposure": "district_exposure.csv",
    "district_infrastructure": "district_infrastructure.csv",
}

rows, problems = [], []
for key, df in FILES.items():
    missing = [c for c in df.columns if c not in DOC[key]]
    extra = [c for c in DOC[key] if c not in df.columns]
    if missing or extra:
        problems.append((key, "undocumented", missing, "not in table", extra))
    for c in df.columns:
        if c in DOC[key]:
            t, u, desc, src = DOC[key][c]
            rows.append([FILE_NAME[key], c, t, u, desc, src])
if problems:
    print("DICTIONARY MISMATCH:", problems)
    sys.exit(1)
with open(D / "data_dictionary.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["file", "column", "type", "unit", "description", "source"])
    w.writerows(rows)
print("data_dictionary.csv:", len(rows), "columns documented")
