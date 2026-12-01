# Changelog

## 1.0.0 (December 2026)

First public release. Changes against the first internal build used in teaching:

- Slope recomputed in metres. The first build gave about 90 degrees for almost every district.
- Rainfall anomaly recomputed against a seasonal 1991-2020 normal. The first build compared each day with one all-year mean, so dry-season days read about -100%. Added `rainfall_normal_mm`, `rainfall_anomaly_mm` and `extreme_rain_flag`.
- Incident dates kept in Nepal local time. The first build converted to UTC and moved each date back one day.
- Six duplicate incident ids removed. The empty `people_affected` field and free-text titles dropped.
- Added `district_id` to every table, `rainfall_series_id` to show shared NASA POWER grid cells, and the hazard history and boundary files.
- Added `slope_p90_deg` and `share_area_slope_gt_30deg_pct`.
- The blank `elevation_m` climate column is replaced by `elevation_district_mean_m`.
- OpenStreetMap and hydropower columns moved to their own file because of their licences.
