from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from shapely.geometry import Point, shape

# ============================================================
# PATHS
# ============================================================

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"
DATA = ROOT / "data"

INCIDENT_CACHE_DIR = RAW / "bipad_incident_cache"
LOSS_CACHE_DIR = RAW / "bipad_loss_cache"

RAW.mkdir(parents=True, exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)
INCIDENT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOSS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

BOUNDARY_FILE = RAW / "nepal_adm2.geojson"
CROSSWALK_FILE = RAW / "district_crosswalk.csv"

OUTPUT_EVENTS_FILE = DATA / "disaster_events.csv"
OUTPUT_DISTRICT_SUMMARY_FILE = RAW / "district_disaster_history.csv"

BASE_URL = "https://bipadportal.gov.np/api/v1"

# Hazard codes relevant to a climate/flood risk story. Excludes
# fire, road accidents, epidemics, etc.
TARGET_HAZARDS = {
    11: "Flood",
    17: "Landslide",
    26: "Glacial lake outburst",
    28: "Inundation",
    14: "Heavy Rainfall",
    19: "Rainfall",
    3: "Avalanche",
    29: "Soil Erosion",
}

PAGE_LIMIT = 500


# ============================================================
# FETCH ALL INCIDENTS FOR ONE HAZARD (PAGINATED, CACHED)
# ============================================================

def fetch_incidents_for_hazard(hazard_id: int, hazard_name: str) -> list:

    cache_file = INCIDENT_CACHE_DIR / f"hazard_{hazard_id}.json"

    if cache_file.exists() and cache_file.stat().st_size > 50:
        print(f"  Using cached incidents for {hazard_name} (id={hazard_id})")
        return json.loads(cache_file.read_text(encoding="utf-8"))

    print(f"  Fetching incidents for {hazard_name} (id={hazard_id})...")

    all_results = []
    url = f"{BASE_URL}/incident/"
    params = {"hazard": hazard_id, "limit": PAGE_LIMIT, "offset": 0}

    page = 0
    while url:
        page += 1
        for attempt in range(3):
            try:
                response = requests.get(
                    url, params=params if page == 1 else None,
                    timeout=60,
                    headers={"User-Agent": "NepalClimateCapstone/1.0"},
                )
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as error:
                print(f"    page {page} attempt {attempt+1}/3 failed: {error}")
                time.sleep(3)
        else:
            print(f"    giving up on page {page} for {hazard_name}")
            break

        results = payload.get("results", [])

        # Stop as soon as a page comes back empty, regardless of what
        # the API's 'next' field claims. Some BIPAD endpoints keep
        # returning a (broken/looping) next link forever past the
        # last real page, which previously caused an infinite loop.
        if not results:
            print(f"    page {page}: +0 -> no more results, stopping")
            break

        all_results.extend(results)

        print(f"    page {page}: +{len(results)} (total so far: {len(all_results)})")

        url = payload.get("next")
        params = None  # 'next' already contains all query params

        # Hard safety cap so a pathological API response can never
        # spin this loop forever again.
        if page >= 200:
            print("    hit 200-page safety cap, stopping")
            break

        time.sleep(0.3)

    cache_file.write_text(json.dumps(all_results), encoding="utf-8")
    return all_results


# ============================================================
# FETCH LOSS DETAIL FOR ONE INCIDENT (CACHED)
# ============================================================

def fetch_loss_detail(loss_id: int) -> dict | None:

    if loss_id is None:
        return None

    cache_file = LOSS_CACHE_DIR / f"{loss_id}.json"

    if cache_file.exists() and cache_file.stat().st_size > 20:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    for attempt in range(3):
        try:
            response = requests.get(
                f"{BASE_URL}/loss/{loss_id}/",
                timeout=30,
                headers={"User-Agent": "NepalClimateCapstone/1.0"},
            )
            if response.status_code == 404:
                return None
            response.raise_for_status()
            payload = response.json()
            cache_file.write_text(json.dumps(payload), encoding="utf-8")
            return payload
        except Exception as error:
            time.sleep(2)

    return None


# ============================================================
# BOUNDARIES + POINT-IN-DISTRICT (same pattern as earlier steps)
# ============================================================

def load_boundaries():
    payload = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    boundaries = []
    for feature in payload.get("features", []):
        props = feature.get("properties", {}) or {}
        name = (
            props.get("district_name") or props.get("DISTRICT")
            or props.get("District") or props.get("name")
            or props.get("NAME") or props.get("shapeName")
        )
        geometry = feature.get("geometry")
        if not name or not geometry:
            continue
        boundaries.append({"district_name": str(name).strip(), "geometry": shape(geometry)})
    return boundaries


def normalize_name(name: str) -> str:
    value = str(name).strip().lower()
    replacements = {
        "dhanusa": "dhanusha", "kavrepalanchowk": "kavrepalanchok",
        "kapilbastu": "kapilvastu", "eastern rukum": "rukum east",
        "western rukum": "rukum west", "nawalpur": "nawalparasi east",
        "parasi": "nawalparasi west",
    }
    return replacements.get(value, value)


def assign_district(point: Point, boundaries: list) -> str | None:
    for d in boundaries:
        if d["geometry"].contains(point):
            return d["district_name"]
    return None


# ============================================================
# MAIN
# ============================================================

def build_disaster_events():

    print("Starting disaster events enrichment (Step 8)...\n")

    boundaries = load_boundaries()

    all_incidents = []
    for hazard_id, hazard_name in TARGET_HAZARDS.items():
        incidents = fetch_incidents_for_hazard(hazard_id, hazard_name)
        for inc in incidents:
            inc["hazard_name"] = hazard_name
        all_incidents.extend(incidents)
        print()

    print(f"Total incidents across all target hazards: {len(all_incidents)}\n")

    print("Fetching loss detail for each incident (cached, resumable)...")
    records = []

    for i, inc in enumerate(all_incidents, start=1):

        if i % 200 == 0:
            print(f"  {i}/{len(all_incidents)} loss records fetched...")

        loss_id = inc.get("loss")
        loss = fetch_loss_detail(loss_id) if loss_id else None

        point_data = inc.get("point") or {}
        coords = point_data.get("coordinates")
        district_name = None
        if coords and len(coords) == 2:
            point = Point(coords[0], coords[1])
            district_name = assign_district(point, boundaries)

        records.append({
            "incident_id": inc.get("id"),
            "title": inc.get("title"),
            "hazard": inc.get("hazard_name"),
            "district_name": district_name,
            "incident_date": inc.get("incidentOn"),
            "verified": inc.get("verified"),
            "source": inc.get("source"),
            "deaths": (loss or {}).get("peopleDeathCount"),
            "missing": (loss or {}).get("peopleMissingCount"),
            "injured": (loss or {}).get("peopleInjuredCount"),
            "people_affected": (loss or {}).get("peopleAffectedCount"),
            "families_affected": (loss or {}).get("familyAffectedCount"),
            "families_relocated": (loss or {}).get("familyRelocatedCount"),
            "houses_destroyed": (loss or {}).get("infrastructureDestroyedHouseCount"),
            "houses_affected": (loss or {}).get("infrastructureAffectedHouseCount"),
            "roads_destroyed": (loss or {}).get("infrastructureDestroyedRoadCount"),
            "bridges_destroyed": (loss or {}).get("infrastructureDestroyedBridgeCount"),
            "estimated_loss_npr": (loss or {}).get("estimatedLoss"),
        })

        time.sleep(0.1)

    events_df = pd.DataFrame(records)
    events_df["incident_date"] = pd.to_datetime(events_df["incident_date"], errors="coerce", utc=True).dt.tz_localize(None)
    events_df["year"] = events_df["incident_date"].dt.year

    events_df.to_csv(OUTPUT_EVENTS_FILE, index=False)

    print("\nSaved:", OUTPUT_EVENTS_FILE)
    print("Shape:", events_df.shape)
    print("\nDate range:", events_df["incident_date"].min(), "to", events_df["incident_date"].max())
    print("\nEvents by hazard type:")
    print(events_df["hazard"].value_counts().to_string())
    print("\nEvents by year:")
    print(events_df["year"].value_counts().sort_index().to_string())
    print("\nUnmatched district (fell outside all polygons):", events_df["district_name"].isna().sum())
    print("\nTotal deaths across all events:", events_df["deaths"].sum())
    print("Total people affected:", events_df["people_affected"].sum())

    # ---- District-level historical summary ----
    crosswalk = pd.read_csv(CROSSWALK_FILE)
    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(normalize_name)

    valid = events_df.dropna(subset=["district_name"]).copy()
    valid["boundary_norm"] = valid["district_name"].map(normalize_name)

    summary = valid.groupby("boundary_norm").agg(
        historical_event_count=("incident_id", "count"),
        historical_flood_count=("hazard", lambda s: (s == "Flood").sum()),
        historical_landslide_count=("hazard", lambda s: (s == "Landslide").sum()),
        historical_deaths=("deaths", "sum"),
        historical_people_affected=("people_affected", "sum"),
        historical_houses_destroyed=("houses_destroyed", "sum"),
        earliest_event=("incident_date", "min"),
        latest_event=("incident_date", "max"),
    ).reset_index()

    summary = summary.merge(
        crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]],
        on="boundary_norm", how="left",
    )

    all_districts = crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]].copy()
    summary = all_districts.merge(
        summary.drop(columns=["geoboundaries_name"]), on=["district_id", "boundary_norm"], how="left"
    )

    for col in ["historical_event_count", "historical_flood_count", "historical_landslide_count",
                "historical_deaths", "historical_people_affected", "historical_houses_destroyed"]:
        summary[col] = summary[col].fillna(0)

    summary = summary.drop(columns=["boundary_norm"]).sort_values("district_id")
    summary.to_csv(OUTPUT_DISTRICT_SUMMARY_FILE, index=False)

    print("\nSaved:", OUTPUT_DISTRICT_SUMMARY_FILE)
    print("\nTop 15 districts by historical event count:")
    print(
        summary.sort_values("historical_event_count", ascending=False)
        .head(15)[["geoboundaries_name", "historical_event_count", "historical_deaths", "historical_people_affected"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    build_disaster_events()
