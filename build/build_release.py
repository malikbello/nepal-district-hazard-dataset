"""Build the release tables of the Nepal district hazard dataset.

Inputs (--src) are the cached source files produced by the original pipeline:
  data/climate_hazard.csv, raw/bipad_incident_cache/, raw/bipad_loss_cache/,
  raw/hydrosheds_dem/hyd_as_dem_15s.tif, raw/nepal_adm2.geojson,
  raw/district_crosswalk.csv, data/exposure_vulnerability.csv
Outputs (--out) are written to <out>/data.

Fixes relative to the first internal build:
  * slope computed in metres (the first build divided by degrees, giving ~90 degrees everywhere)
  * seasonal rainfall anomaly against a 1991-2020 day-of-year normal (the first build used one flat mean)
  * incident dates kept in Nepal local time (the first build converted to UTC and moved dates back one day)
  * duplicate BIPAD incident ids removed, the always-empty people_affected field dropped
  * free-text incident titles dropped, incident coordinates rounded to 3 decimals
  * identical NASA POWER rainfall series are labelled so users can see which districts share a grid cell
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.mask import mask
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

BASE_START, BASE_END = 1991, 2020  # climatological normal
DOY_HALF_WINDOW = 7  # days either side


def load_crosswalk(src: Path) -> pd.DataFrame:
    cw = pd.read_csv(src / "raw" / "district_crosswalk.csv")
    cw = cw[["district_id", "geoboundaries_name", "province"]].rename(
        columns={"geoboundaries_name": "district_name"}
    )
    # one canonical spelling: upper case, the names used by the boundary file and the climate table
    cw["district_name"] = cw.district_name.str.strip().str.upper().replace(
        {"RUKUM EAST": "EASTERN RUKUM", "RUKUM WEST": "WESTERN RUKUM"}
    )
    return cw


def load_boundaries(src: Path, cw: pd.DataFrame):
    gj = json.loads((src / "raw" / "nepal_adm2.geojson").read_text(encoding="utf-8"))
    aliases = {  # source names that differ from the crosswalk names
        "DHANUSA": "DHANUSHA",
        "KAPILBASTU": "KAPILVASTU",
        "KAVREPALANCHOWK": "KAVREPALANCHOK",
        "NAWALPUR": "NAWALPARASI EAST",
        "PARASI": "NAWALPARASI WEST",
    }
    names = set(cw.district_name)
    out = []
    for f in gj["features"]:
        raw_name = f["properties"]["DISTRICT"].strip().upper()
        name = raw_name if raw_name in names else aliases.get(raw_name, raw_name)
        if name not in names:
            raise RuntimeError(f"district not in crosswalk: {raw_name}")
        out.append({"district_name": name, "geometry": shape(f["geometry"]), "feature": f})
    if len(out) != 77 or len({d["district_name"] for d in out}) != 77:
        raise RuntimeError("expected 77 unique districts in the boundary file")
    return out


# ------------------------------------------------------------------ terrain
def slope_deg_metric(elev: np.ndarray, transform) -> np.ndarray:
    """Slope in degrees with cell size converted from degrees to metres."""
    res_x, res_y = abs(transform.a), abs(transform.e)
    rows = np.arange(elev.shape[0])
    lat = transform.f + transform.e * (rows + 0.5)
    dx_m = res_x * 111_320.0 * np.cos(np.radians(lat))
    dy_m = res_y * 110_574.0
    dz_dy = np.gradient(elev, dy_m, axis=0)
    dz_dx = np.gradient(elev, axis=1) / dx_m[:, None]
    return np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))


def terrain_table(src: Path, bounds) -> pd.DataFrame:
    dem_path = src / "raw" / "hydrosheds_dem" / "hyd_as_dem_15s.tif"
    rows = []
    with rasterio.open(dem_path) as ds:
        for d in bounds:
            clipped, tr = mask(ds, [d["geometry"]], crop=True, filled=False)
            arr = clipped[0]
            valid = ~np.ma.getmaskarray(arr)
            filled = np.where(valid, np.ma.getdata(arr).astype("float64"), np.nan)
            vals = filled[valid]
            slope = slope_deg_metric(filled, tr)
            sv = slope[valid & np.isfinite(slope)]
            rows.append({
                "district_name": d["district_name"],
                "elevation_mean_m": vals.mean(), "elevation_min_m": vals.min(),
                "elevation_max_m": vals.max(), "elevation_std_m": vals.std(),
                "slope_mean_deg": sv.mean(), "slope_p90_deg": np.percentile(sv, 90),
                "slope_max_deg": np.percentile(sv, 99), "slope_std_deg": sv.std(),
                "share_area_slope_gt_30deg_pct": 100.0 * (sv > 30).mean(),
                "dem_cell_count": int(valid.sum()),
            })
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ climate
def doy365(dates: pd.Series) -> np.ndarray:
    d = pd.to_datetime(dates)
    doy = d.dt.dayofyear.to_numpy().copy()
    leap = d.dt.is_leap_year.to_numpy()
    doy = np.where(leap & (doy > 59), doy - 1, doy)  # 29 Feb shares 28 Feb
    return doy - 1  # 0..364


def climate_table(src: Path, cw: pd.DataFrame, elev: pd.DataFrame) -> pd.DataFrame:
    c = pd.read_csv(src / "data" / "climate_hazard.csv", parse_dates=["date"])
    c = c.merge(cw[["district_id", "district_name"]], on="district_name", how="left", validate="m:1")
    if c.district_id.isna().any():
        raise RuntimeError("climate rows without district_id")
    c = c.sort_values(["district_id", "date"]).reset_index(drop=True)

    # identify identical rainfall series (shared NASA POWER grid cell)
    sig = c.groupby("district_id").rainfall_mm.apply(
        lambda s: hashlib.md5(s.round(3).to_numpy().tobytes()).hexdigest()
    )
    order = {h: i + 1 for i, h in enumerate(pd.unique(sig))}
    series_id = sig.map(lambda h: f"R{order[h]:02d}")
    share = sig.map(sig.value_counts())
    c["rainfall_series_id"] = c.district_id.map(series_id)
    c["rainfall_series_n_districts"] = c.district_id.map(share).astype("int16")

    c["doy"] = doy365(c.date)
    c["year"] = c.date.dt.year
    clim = np.empty(len(c))
    p99 = np.empty(len(c))
    for did, g in c.groupby("district_id", sort=False):
        idx = g.index.to_numpy()
        base = g[(g.year >= BASE_START) & (g.year <= BASE_END)]
        mat = np.full((BASE_END - BASE_START + 1, 365), np.nan)
        mat[base.year.to_numpy() - BASE_START, base.doy.to_numpy()] = base.rainfall_mm.to_numpy()
        daily_mean = np.nanmean(mat, axis=0)
        ext = np.concatenate([daily_mean[-DOY_HALF_WINDOW:], daily_mean, daily_mean[:DOY_HALF_WINDOW]])
        k = 2 * DOY_HALF_WINDOW + 1
        smooth = np.convolve(ext, np.ones(k) / k, mode="valid")  # length 365
        clim[idx] = smooth[g.doy.to_numpy()]
        wet = base.rainfall_mm[base.rainfall_mm >= 1.0]
        p99[idx] = np.percentile(wet, 99)
    c["rainfall_normal_mm"] = clim
    c["rainfall_anomaly_mm"] = c.rainfall_mm - c.rainfall_normal_mm
    c["rainfall_anomaly_pct"] = np.where(
        c.rainfall_normal_mm >= 0.5, 100.0 * c.rainfall_anomaly_mm / c.rainfall_normal_mm, np.nan
    )
    c["extreme_rain_flag"] = (c.rainfall_mm >= p99).astype("int8")

    # trailing totals (recomputed so they are consistent with rainfall_mm)
    r = c.groupby("district_id").rainfall_mm
    c["rainfall_3day_mm"] = r.transform(lambda s: s.rolling(3, min_periods=3).sum())
    c["rainfall_7day_mm"] = r.transform(lambda s: s.rolling(7, min_periods=7).sum())

    c = c.merge(
        elev[["district_name", "elevation_mean_m"]].rename(columns={"elevation_mean_m": "elevation_district_mean_m"}),
        on="district_name", how="left",
    )
    cols = [
        "date", "district_id", "district_name", "latitude", "longitude", "elevation_district_mean_m",
        "rainfall_mm", "rainfall_3day_mm", "rainfall_7day_mm", "rainfall_normal_mm",
        "rainfall_anomaly_mm", "rainfall_anomaly_pct", "extreme_rain_flag",
        "temperature_mean_c", "temperature_max_c", "temperature_min_c",
        "relative_humidity_pct", "wind_speed_ms", "rainfall_series_id", "rainfall_series_n_districts",
    ]
    c = c[cols].copy()
    for col, nd in [("latitude", 4), ("longitude", 4), ("elevation_district_mean_m", 0),
                    ("rainfall_mm", 2), ("rainfall_3day_mm", 2), ("rainfall_7day_mm", 2),
                    ("rainfall_normal_mm", 2), ("rainfall_anomaly_mm", 2), ("rainfall_anomaly_pct", 1),
                    ("temperature_mean_c", 2), ("temperature_max_c", 2), ("temperature_min_c", 2),
                    ("relative_humidity_pct", 2), ("wind_speed_ms", 2)]:
        c[col] = c[col].round(nd)
    c["date"] = c.date.dt.strftime("%Y-%m-%d")
    return c


# ------------------------------------------------------------------ events
LOSS_MAP = {
    "peopleDeathCount": "deaths", "peopleMissingCount": "missing", "peopleInjuredCount": "injured",
    "familyAffectedCount": "families_affected", "familyRelocatedCount": "families_relocated",
    "familyEvacuatedCount": "families_evacuated", "livestockDestroyedCount": "livestock_destroyed",
    "infrastructureDestroyedHouseCount": "houses_destroyed", "infrastructureAffectedHouseCount": "houses_affected",
    "infrastructureDestroyedRoadCount": "roads_destroyed", "infrastructureAffectedRoadCount": "roads_affected",
    "infrastructureDestroyedBridgeCount": "bridges_destroyed", "infrastructureAffectedBridgeCount": "bridges_affected",
    "estimatedLoss": "estimated_loss_npr",
}
HAZARDS = {11: "Flood", 17: "Landslide", 26: "Glacial lake outburst", 28: "Inundation",
           14: "Heavy Rainfall", 19: "Rainfall", 3: "Avalanche", 29: "Soil Erosion"}


def events_table(src: Path, bounds, cw: pd.DataFrame) -> pd.DataFrame:
    geoms = [d["geometry"] for d in bounds]
    tree = STRtree(geoms)
    names = [d["district_name"] for d in bounds]

    def district_of(lon, lat):
        p = Point(lon, lat)
        hit = [i for i in tree.query(p) if geoms[i].contains(p)]
        if hit:
            return names[hit[0]], 0
        return names[int(tree.nearest(p))], 1  # nearest district for points on a simplified border

    losses = {}
    for f in glob.glob(str(src / "raw" / "bipad_loss_cache" / "*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        losses[d["id"]] = d

    rows = []
    for hid, hname in HAZARDS.items():
        fpath = src / "raw" / "bipad_incident_cache" / f"hazard_{hid}.json"
        if not fpath.exists():
            continue
        for inc in json.loads(fpath.read_text(encoding="utf-8")):
            pt = (inc.get("point") or {}).get("coordinates")
            if not pt or len(pt) != 2:
                continue
            dname, snapped = district_of(pt[0], pt[1])
            loss = losses.get(inc.get("loss"))
            row = {
                "incident_id": inc["id"],
                "incident_date": (inc.get("incidentOn") or "")[:10],  # Nepal local date
                "reported_date": (inc.get("reportedOn") or "")[:10] or None,
                "hazard": hname, "hazard_code": hid, "district_name": dname,
                "latitude": round(pt[1], 3), "longitude": round(pt[0], 3),
                "point_snapped_to_nearest_district": snapped,
                "verified": bool(inc.get("verified")), "approved": bool(inc.get("approved")),
                "report_source": inc.get("source"),
                "loss_record_present": loss is not None,
            }
            for k, v in LOSS_MAP.items():
                row[v] = None if loss is None else loss.get(k)
            rows.append(row)
    e = pd.DataFrame(rows)
    n0 = len(e)
    e = e.drop_duplicates("incident_id", keep="first")
    e = e.merge(cw[["district_id", "district_name", "province"]], on="district_name", how="left", validate="m:1")
    e = e.sort_values(["incident_date", "incident_id"]).reset_index(drop=True)
    e.attrs["duplicates_removed"] = n0 - len(e)
    first = ["incident_id", "incident_date", "reported_date", "hazard", "hazard_code",
             "district_id", "district_name", "province"]
    e = e[first + [c for c in e.columns if c not in first]]
    e["year"] = e.incident_date.str[:4].astype(int)
    return e


def history_table(events: pd.DataFrame, cw: pd.DataFrame) -> pd.DataFrame:
    g = events.groupby("district_id")
    h = pd.DataFrame({
        "incident_count": g.size(),
        "flood_count": g.hazard.apply(lambda s: (s == "Flood").sum()),
        "landslide_count": g.hazard.apply(lambda s: (s == "Landslide").sum()),
        "heavy_rainfall_count": g.hazard.apply(lambda s: (s == "Heavy Rainfall").sum()),
        "deaths": g.deaths.sum(), "missing": g.missing.sum(), "injured": g.injured.sum(),
        "houses_destroyed": g.houses_destroyed.sum(), "houses_affected": g.houses_affected.sum(),
        "estimated_loss_npr_reported": g.estimated_loss_npr.sum(),
        "first_incident_date": g.incident_date.min(), "last_incident_date": g.incident_date.max(),
    }).reset_index()
    h = cw[["district_id", "district_name"]].merge(h, on="district_id", how="left")
    num = [c for c in h.columns if c not in ("district_id", "district_name", "first_incident_date", "last_incident_date")]
    h[num] = h[num].fillna(0)
    for c in num:
        h[c] = h[c].astype("int64")
    return h


# ------------------------------------------------------------------ district tables
def exposure_table(src: Path, terrain: pd.DataFrame, cw: pd.DataFrame) -> pd.DataFrame:
    old = pd.read_csv(src / "data" / "exposure_vulnerability.csv")
    keep = ["district_id", "population", "sex_ratio_m_per_100_f", "population_density_per_km2",
            "annual_growth_rate_pct", "household_size_used", "households_estimated", "area_km2_true",
            "flow_acc_mean", "flow_acc_max", "river_cell_count", "dist_to_river_mean_km",
            "dist_to_river_max_km", "has_major_river"]
    x = cw.merge(old[keep], on="district_id", how="left", validate="1:1")
    x = x.merge(terrain, on="district_name", how="left", validate="1:1")
    x = x.rename(columns={"annual_growth_rate_pct": "population_growth_rate_pct",
                          "household_size_used": "household_size_assumed",
                          "area_km2_true": "area_km2"})
    x.insert(4, "population_year", 2021)
    for c in x.select_dtypes("float").columns:
        x[c] = x[c].round(3 if c.startswith(("slope", "elevation", "share")) else 4)
    return x


def infrastructure_table(src: Path, cw: pd.DataFrame) -> pd.DataFrame:
    old = pd.read_csv(src / "data" / "exposure_vulnerability.csv")
    keep = ["district_id", "hospital_count", "school_count", "road_length_km", "road_density_km_per_km2",
            "bridge_count", "bridge_length_km", "hydropower_capacity_mw", "hydropower_plant_count"]
    return cw[["district_id", "district_name"]].merge(old[keep], on="district_id", how="left", validate="1:1")


def boundaries_geojson(bounds, cw: pd.DataFrame, out: Path):
    info = cw.set_index("district_name")
    feats = []
    for d in bounds:
        r = info.loc[d["district_name"]]
        feats.append({"type": "Feature",
                      "properties": {"district_id": r["district_id"],
                                     "district_name": d["district_name"], "province": r["province"]},
                      "geometry": d["feature"]["geometry"]})
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")),
                   encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    data = a.out / "data"
    data.mkdir(parents=True, exist_ok=True)

    cw = load_crosswalk(a.src)
    bounds = load_boundaries(a.src, cw)
    print("terrain...")
    terrain = terrain_table(a.src, bounds)
    print(terrain[["slope_mean_deg", "slope_p90_deg", "share_area_slope_gt_30deg_pct"]].describe().round(2))
    print("climate...")
    clim = climate_table(a.src, cw, terrain)
    print("events...")
    ev = events_table(a.src, bounds, cw)
    print("duplicates removed:", ev.attrs.get("duplicates_removed"))
    hist = history_table(ev, cw)
    expo = exposure_table(a.src, terrain, cw)
    infra = infrastructure_table(a.src, cw)

    clim.to_parquet(data / "climate_hazard_daily.parquet", index=False)
    clim.to_csv(data / "climate_hazard_daily.csv.gz", index=False, compression="gzip")
    ev.to_csv(data / "hazard_incidents.csv", index=False)
    hist.to_csv(data / "district_hazard_history.csv", index=False)
    expo.to_csv(data / "district_exposure.csv", index=False)
    infra.to_csv(data / "district_infrastructure.csv", index=False)
    boundaries_geojson(bounds, cw, data / "nepal_districts.geojson")
    print("done")


if __name__ == "__main__":
    main()
