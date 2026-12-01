from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from shapely.geometry import shape

# ============================================================
# PATHS
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

RAW = ROOT / "raw"
DATA = ROOT / "data"
NASA_CACHE_DIR = RAW / "nasa_power_cache"

RAW.mkdir(parents=True, exist_ok=True)
NASA_CACHE_DIR.mkdir(parents=True, exist_ok=True)

BOUNDARY_FILE = RAW / "nepal_adm2.geojson"
CROSSWALK_FILE = RAW / "district_crosswalk.csv"
TERRAIN_FILE = RAW / "district_terrain_hydrology.csv"

EXISTING_CLIMATE_FILE = DATA / "climate_hazard.csv"
OUTPUT_FILE = DATA / "climate_hazard.csv"  # overwritten with full 77-district version

POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
POWER_PARAMETERS = "PRECTOTCORR,T2M,T2M_MAX,T2M_MIN,RH2M,WS2M"
POWER_COMMUNITY = "AG"

START_DATE = "19900101"
# Match the existing file's actual max date exactly, so the new
# districts line up day-for-day with the 8 already completed.
END_DATE = "20260829"

# Baseline period used for the day-of-year climatological normal
# behind rainfall_anomaly_pct. Using pre-2020 data as "normal" so
# recent extreme years don't contaminate their own baseline.
BASELINE_START_YEAR = 1990
BASELINE_END_YEAR = 2019

# Window (+/- days) around each calendar day-of-year used to build
# a smoothed climatological baseline, rather than a single exact
# calendar date (which would be noisy with only ~30 baseline years).
DOY_WINDOW = 3


# ============================================================
# LOAD DISTRICT POINTS (all 77)
# ============================================================

def load_district_points():

    payload = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    features = payload.get("features", [])

    districts = []
    for feature in features:
        props = feature.get("properties", {}) or {}
        name = (
            props.get("district_name")
            or props.get("DISTRICT")
            or props.get("District")
            or props.get("name")
            or props.get("NAME")
            or props.get("shapeName")
        )
        geometry = feature.get("geometry")
        if not name or not geometry:
            continue

        geom = shape(geometry)
        point = geom.representative_point()

        districts.append(
            {
                "district_name": str(name).strip(),
                "longitude": point.x,
                "latitude": point.y,
            }
        )

    if len(districts) != 77:
        raise RuntimeError(f"Expected 77 districts, found {len(districts)}.")

    return pd.DataFrame(districts)


def normalize_name(name: str) -> str:
    value = str(name).strip().lower()
    replacements = {
        "dhanusa": "dhanusha",
        "kavrepalanchowk": "kavrepalanchok",
        "kapilbastu": "kapilvastu",
        "eastern rukum": "rukum east",
        "western rukum": "rukum west",
        "nawalpur": "nawalparasi east",
        "parasi": "nawalparasi west",
    }
    return replacements.get(value, value)


# ============================================================
# FETCH NASA POWER (per missing district, cached)
# ============================================================

def fetch_power_data(key: str, lon: float, lat: float) -> dict:

    cache_file = NASA_CACHE_DIR / f"{key}.json"

    if cache_file.exists() and cache_file.stat().st_size > 1_000:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    params = {
        "parameters": POWER_PARAMETERS,
        "community": POWER_COMMUNITY,
        "longitude": round(lon, 4),
        "latitude": round(lat, 4),
        "start": START_DATE,
        "end": END_DATE,
        "format": "JSON",
    }

    for attempt in range(3):
        try:
            response = requests.get(
                POWER_URL, params=params, timeout=120,
                headers={"User-Agent": "NepalClimateCapstone/1.0"},
            )
            response.raise_for_status()
            payload = response.json()
            cache_file.write_text(json.dumps(payload), encoding="utf-8")
            return payload
        except Exception as error:
            print(f"  attempt {attempt + 1}/3 failed for {key}: {error}")
            time.sleep(3)

    raise RuntimeError(f"Could not fetch NASA POWER data for {key}.")


def parse_power_payload(payload: dict, district_name: str, lat: float, lon: float) -> pd.DataFrame:

    p = payload["properties"]["parameter"]
    precip = p.get("PRECTOTCORR", {})
    tmean = p.get("T2M", {})
    tmax = p.get("T2M_MAX", {})
    tmin = p.get("T2M_MIN", {})
    rh = p.get("RH2M", {})
    ws = p.get("WS2M", {})

    dates = sorted(precip.keys())

    def clean(v):
        return np.nan if v == -999 else v

    records = []
    for d in dates:
        records.append({
            "date": pd.to_datetime(d, format="%Y%m%d"),
            "district_name": district_name,
            "latitude": lat,
            "longitude": lon,
            "rainfall_mm": clean(precip.get(d)),
            "temperature_mean_c": clean(tmean.get(d)),
            "temperature_max_c": clean(tmax.get(d)),
            "temperature_min_c": clean(tmin.get(d)),
            "relative_humidity_pct": clean(rh.get(d)),
            "wind_speed_ms": clean(ws.get(d)),
        })

    return pd.DataFrame(records)


# ============================================================
# DERIVED COLUMNS (rolling sums + day-of-year anomaly)
# ============================================================

def add_derived_columns(df: pd.DataFrame) -> pd.DataFrame:

    df = df.sort_values(["district_name", "date"]).reset_index(drop=True)

    df["rainfall_3day_mm"] = (
        df.groupby("district_name")["rainfall_mm"]
        .transform(lambda s: s.rolling(3, min_periods=1).sum())
    )
    df["rainfall_7day_mm"] = (
        df.groupby("district_name")["rainfall_mm"]
        .transform(lambda s: s.rolling(7, min_periods=1).sum())
    )

    df["year"] = df["date"].dt.year
    df["doy"] = df["date"].dt.dayofyear

    baseline_mask = (df["year"] >= BASELINE_START_YEAR) & (df["year"] <= BASELINE_END_YEAR)

    anomaly_values = np.full(len(df), np.nan)

    for district, group in df.groupby("district_name"):
        baseline_group = group[baseline_mask.loc[group.index]]

        # Day-of-year climatological mean using a +/- DOY_WINDOW day
        # smoothing window across all baseline years, wrapping
        # around year-end (day 1 and day 365/366 are neighbors).
        doy_baseline = {}
        for doy in range(1, 367):
            window_days = [
                ((doy - 1 + offset) % 366) + 1
                for offset in range(-DOY_WINDOW, DOY_WINDOW + 1)
            ]
            window_vals = baseline_group.loc[
                baseline_group["doy"].isin(window_days), "rainfall_mm"
            ]
            doy_baseline[doy] = window_vals.mean() if len(window_vals) else np.nan

        for idx in group.index:
            doy = df.at[idx, "doy"]
            rainfall = df.at[idx, "rainfall_mm"]
            baseline = doy_baseline.get(doy, np.nan)

            if pd.isna(rainfall) or pd.isna(baseline):
                continue
            if baseline <= 0:
                # No meaningful baseline to compare against; leave NaN
                # rather than dividing by zero or a near-zero value.
                continue

            anomaly_values[idx] = (rainfall - baseline) / baseline * 100

    df["rainfall_anomaly_pct"] = anomaly_values

    return df.drop(columns=["year", "doy"])


# ============================================================
# MAIN
# ============================================================

def build_climate_layer():

    print("Loading existing climate_hazard.csv...")
    existing = pd.read_csv(EXISTING_CLIMATE_FILE, parse_dates=["date"])
    existing_districts = set(existing["district_name"].unique())
    print(f"Existing districts ({len(existing_districts)}): {sorted(existing_districts)}\n")

    all_points = load_district_points()
    missing_points = all_points[~all_points["district_name"].isin(existing_districts)]

    print(f"Districts still needed: {len(missing_points)}\n")

    new_frames = []
    for i, row in enumerate(missing_points.itertuples(), start=1):
        key = normalize_name(row.district_name).replace(" ", "_")
        print(f"{i:02d}/{len(missing_points)} {row.district_name} ({row.latitude:.3f}, {row.longitude:.3f})")

        payload = fetch_power_data(key, row.longitude, row.latitude)
        df = parse_power_payload(payload, row.district_name, row.latitude, row.longitude)
        new_frames.append(df)
        time.sleep(0.5)

    if new_frames:
        new_data = pd.concat(new_frames, ignore_index=True)
        print("\nComputing rolling sums and anomaly for new districts...")
        new_data = add_derived_columns(new_data)
    else:
        new_data = pd.DataFrame()

    # Re-derive anomaly/rolling columns for the EXISTING districts too,
    # using this script's own formula, so the whole file is internally
    # consistent rather than mixing two different original methods.
    # (Their current values were already validated as very close to
    # this same logic, so this should change little to nothing.)
    print("Re-validating existing districts' rolling/anomaly columns...")
    existing_recomputed = add_derived_columns(
        existing.drop(columns=["rainfall_3day_mm", "rainfall_7day_mm", "rainfall_anomaly_pct", "elevation_m"], errors="ignore")
    )

    combined = pd.concat([existing_recomputed, new_data], ignore_index=True)

    # ---- Fill elevation_m from Step 2 terrain data ----
    terrain = pd.read_csv(TERRAIN_FILE)
    crosswalk = pd.read_csv(CROSSWALK_FILE)

    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(normalize_name)
    terrain["boundary_norm"] = terrain["district_name"].map(normalize_name)
    terrain_with_id = terrain.merge(
        crosswalk[["district_id", "boundary_norm"]], on="boundary_norm", how="left"
    )

    combined["boundary_norm"] = combined["district_name"].map(normalize_name)
    combined = combined.merge(
        terrain_with_id[["boundary_norm", "elevation_mean_m"]],
        on="boundary_norm", how="left",
    ).rename(columns={"elevation_mean_m": "elevation_m"}).drop(columns=["boundary_norm"])

    columns = [
        "date", "district_name", "latitude", "longitude", "rainfall_mm",
        "temperature_mean_c", "temperature_max_c", "temperature_min_c",
        "relative_humidity_pct", "wind_speed_ms", "rainfall_3day_mm",
        "rainfall_7day_mm", "rainfall_anomaly_pct", "elevation_m",
    ]
    combined = combined[columns].sort_values(["district_name", "date"])

    combined.to_csv(OUTPUT_FILE, index=False)

    print("\nSaved:", OUTPUT_FILE)
    print("Shape:", combined.shape)
    print("Districts covered:", combined["district_name"].nunique(), "of 77")
    print("\nMissing values:")
    print(combined.isna().sum().sort_values(ascending=False).to_string())
    print("\nRows per district (checking for gaps):")
    print(combined.groupby("district_name")["date"].agg(["count", "min", "max"]).describe().to_string())


if __name__ == "__main__":
    build_climate_layer()
