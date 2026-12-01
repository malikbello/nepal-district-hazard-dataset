"""Runs the README quick start. Run from the repository root."""
import pandas as pd

climate = pd.read_parquet("data/climate_hazard_daily.parquet")
incidents = pd.read_csv("data/hazard_incidents.csv", parse_dates=["incident_date"])
districts = pd.read_csv("data/district_exposure.csv")

slides = incidents[incidents.hazard == "Landslide"].copy()
slides["date"] = slides.incident_date.dt.strftime("%Y-%m-%d")
joined = slides.merge(climate, on=["district_id", "date"], how="left")
print(joined[["rainfall_7day_mm", "rainfall_normal_mm"]].describe())

hist = pd.read_csv("data/district_hazard_history.csv")
top = districts.merge(hist[["district_id", "landslide_count"]], on="district_id")
print(top.sort_values("share_area_slope_gt_30deg_pct", ascending=False)
         .head(10)[["district_name", "share_area_slope_gt_30deg_pct", "landslide_count"]])
