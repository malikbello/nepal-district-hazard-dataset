"""Checks run on the release tables. Exits non-zero on the first failed check."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

D = Path(sys.argv[1]) / "data"
fails = []


def check(name: str, ok: bool, detail: str = ""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        fails.append(name)


clim = pd.read_parquet(D / "climate_hazard_daily.parquet")
clim_csv = pd.read_csv(D / "climate_hazard_daily.csv.gz")
ev = pd.read_csv(D / "hazard_incidents.csv")
hist = pd.read_csv(D / "district_hazard_history.csv")
expo = pd.read_csv(D / "district_exposure.csv")
infra = pd.read_csv(D / "district_infrastructure.csv")
gj = json.loads((D / "nepal_districts.geojson").read_text(encoding="utf-8"))

ids = set(expo.district_id)
check("77 unique districts in exposure", len(expo) == 77 and len(ids) == 77)
check("same district ids in every district table",
      ids == set(infra.district_id) == set(hist.district_id) == set(clim.district_id)
      == {f["properties"]["district_id"] for f in gj["features"]})
check("climate parquet and csv.gz agree", len(clim) == len(clim_csv) and
      np.allclose(clim.rainfall_mm, clim_csv.rainfall_mm))
check("climate: 77 x 13391 daily rows", len(clim) == 77 * 13391, str(len(clim)))
check("climate: no duplicate district-date", not clim.duplicated(["district_id", "date"]).any())
check("climate: date range", clim.date.min() == "1990-01-01" and clim.date.max() == "2026-08-30",
      f"{clim.date.min()}..{clim.date.max()}")
check("climate: rainfall non-negative and < 1000 mm", clim.rainfall_mm.between(0, 1000).all(),
      f"max {clim.rainfall_mm.max()}")
check("climate: temperature ordering min<=mean<=max",
      ((clim.temperature_min_c <= clim.temperature_mean_c) & (clim.temperature_mean_c <= clim.temperature_max_c)).all())
check("climate: humidity 0-100", clim.relative_humidity_pct.between(0, 100).all())
sub = clim[clim.district_id == "NP11"].reset_index(drop=True)
chk3 = sub.rainfall_mm.rolling(3).sum().round(2)
check("climate: 3-day total equals trailing sum", np.allclose(chk3[2:], sub.rainfall_3day_mm[2:], atol=0.02))
mon = pd.to_datetime(clim.date).dt.month
check("climate: normal is seasonal (monsoon normal > 4x dry-season normal)",
      clim[mon.isin([7, 8])].rainfall_normal_mm.mean() > 4 * clim[mon.isin([12, 1])].rainfall_normal_mm.mean())
check("climate: anomaly pct is blank where normal < 0.5 mm",
      clim.loc[clim.rainfall_normal_mm < 0.5, "rainfall_anomaly_pct"].isna().all())
yr = pd.to_datetime(clim.date).dt.year
base = clim[(yr >= 1991) & (yr <= 2020)]
bias = base.rainfall_anomaly_mm.mean() / base.rainfall_mm.mean()
check("climate: normal is unbiased over 1991-2020 (mean anomaly within 2% of mean rainfall)", abs(bias) < 0.02,
      f"bias {100 * bias:.2f}%")
mons = clim[mon.isin([7, 8]) & clim.rainfall_anomaly_pct.notna()]
check("climate: monsoon anomaly varies (share of exact -100% below 35%)",
      (mons.rainfall_anomaly_pct == -100).mean() < 0.35, f"{100 * (mons.rainfall_anomaly_pct == -100).mean():.1f}%")
check("climate: anomaly positive when rain exceeds normal",
      (clim.loc[clim.rainfall_anomaly_mm > 0, "rainfall_anomaly_pct"].dropna() > 0).all())
check("climate: extreme flag rate near 1% of wet days",
      0.0005 < clim.extreme_rain_flag.mean() < 0.01, f"{clim.extreme_rain_flag.mean():.4f}")
n_series = clim.groupby("district_id").rainfall_series_id.first().nunique()
check("climate: shared-series labels", n_series == 45, str(n_series))

check("slope no longer saturated", expo.slope_mean_deg.between(0, 45).all() and expo.slope_mean_deg.max() < 35,
      f"range {expo.slope_mean_deg.min():.1f}-{expo.slope_mean_deg.max():.1f}")
check("terai flatter than high himalaya",
      expo.set_index("district_name").slope_mean_deg["SARLAHI"] < expo.set_index("district_name").slope_mean_deg["MUSTANG"],
      f"SARLAHI {expo.set_index('district_name').slope_mean_deg['SARLAHI']:.1f} vs MUSTANG {expo.set_index('district_name').slope_mean_deg['MUSTANG']:.1f}")
check("elevation max in Nepal range", expo.elevation_max_m.max() < 8900 and expo.elevation_min_m.min() > -50,
      f"{expo.elevation_min_m.min()}..{expo.elevation_max_m.max()}")
check("population total near 29.2 million (2021 census)", 28.5e6 < expo.population.sum() < 30e6,
      f"{expo.population.sum():,}")
check("no missing values in exposure/infrastructure",
      not expo.drop(columns=[]).isna().any().any() and not infra.isna().any().any())

check("incidents: ids unique", ev.incident_id.is_unique)
check("incidents: every row has district", ev.district_id.notna().all() and set(ev.district_id) <= ids)
check("incidents: no people_affected or title column", "people_affected" not in ev and "title" not in ev)
check("incidents: dates parse and in range", pd.to_datetime(ev.incident_date).between("2011-01-01", "2026-12-31").all(),
      f"{ev.incident_date.min()}..{ev.incident_date.max()}")
check("incidents: counts non-negative", (ev[["deaths", "missing", "injured"]].dropna() >= 0).all().all())
check("incidents: district summary matches table", hist.incident_count.sum() == len(ev))
check("incidents: deaths summary matches table", hist.deaths.sum() == ev.deaths.sum())
check("incidents: coordinates rounded to 3 decimals",
      (ev.latitude.round(3) == ev.latitude).all() and (ev.longitude.round(3) == ev.longitude).all())

print()
print("climate rows:", len(clim), "| incidents:", len(ev), "| total deaths in incidents:", int(ev.deaths.sum()))
print("incidents by hazard:", ev.hazard.value_counts().to_dict())
print("snapped to nearest district:", int(ev.point_snapped_to_nearest_district.sum()))
if fails:
    print("\nFAILED:", fails)
    sys.exit(1)
print("\nALL CHECKS PASSED")
