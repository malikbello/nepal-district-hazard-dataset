from __future__ import annotations

import json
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

RAW.mkdir(parents=True, exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)

BOUNDARY_FILE = RAW / "nepal_adm2.geojson"
CROSSWALK_FILE = RAW / "district_crosswalk.csv"

GPPD_FILE = RAW / "global_power_plant_database.csv"
OSM_FACILITIES_FILE = RAW / "osm_hospitals_schools_nepal.json"

OUTPUT_FILE = RAW / "district_infrastructure.csv"

GPPD_URL = (
    "https://raw.githubusercontent.com/wri/"
    "global-power-plant-database/master/"
    "output_database/global_power_plant_database.csv"
)

# Nepal bounding box (south, west, north, east) - generous margin.
NEPAL_BBOX = (26.3, 80.0, 30.5, 88.3)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

OVERPASS_QUERY = f"""
[out:json][timeout:180];
(
  node["amenity"="hospital"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
  way["amenity"="hospital"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
  relation["amenity"="hospital"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
  node["amenity"="school"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
  way["amenity"="school"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
  relation["amenity"="school"]({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
);
out center;
"""


# ============================================================
# LOAD BOUNDARIES (same convention as Steps 2-3)
# ============================================================

def load_boundaries():

    if not BOUNDARY_FILE.exists():
        raise FileNotFoundError(f"Missing:\n{BOUNDARY_FILE}")

    payload = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    features = payload.get("features", [])

    if not features:
        raise RuntimeError("Boundary GeoJSON contains no features.")

    boundaries = []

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

        boundaries.append(
            {
                "district_name": str(name).strip(),
                "geometry": shape(geometry),
            }
        )

    if len(boundaries) != 77:
        raise RuntimeError(
            f"Expected 77 districts but found {len(boundaries)}."
        )

    return boundaries


def normalize_name(name: str) -> str:

    value = str(name).strip().lower()

    replacements = {
        "dhanusa": "dhanusha",
        "kavrepalanchowk": "kavrepalanchok",
        "kapilbastu": "kapilvastu",
        "eastern rukum": "rukum east",
        "rukum (east)": "rukum east",
        "western rukum": "rukum west",
        "rukum (west)": "rukum west",
        "nawalpur": "nawalparasi east",
        "nawalparasi (east)": "nawalparasi east",
        "parasi": "nawalparasi west",
        "nawalparasi (west)": "nawalparasi west",
    }

    return replacements.get(value, value)


def assign_point_to_district(
    point: Point,
    boundaries: list,
) -> str | None:
    """
    Return the district_name whose polygon contains this point,
    or None if no district contains it (e.g. a point just outside
    Nepal's border in the OSM/GPPD data).
    """

    for district in boundaries:
        if district["geometry"].contains(point):
            return district["district_name"]

    return None


# ============================================================
# HYDROPOWER (Global Power Plant Database)
# ============================================================

def download_gppd() -> None:

    if GPPD_FILE.exists() and GPPD_FILE.stat().st_size > 10_000:
        print(f"Using cached file: {GPPD_FILE}")
        return

    print("Downloading Global Power Plant Database...")

    response = requests.get(
        GPPD_URL,
        timeout=180,
        headers={"User-Agent": "NepalClimateCapstone/1.0"},
    )
    response.raise_for_status()

    GPPD_FILE.write_bytes(response.content)

    print(f"Saved to: {GPPD_FILE}\n")


def build_hydropower_table(boundaries: list) -> pd.DataFrame:

    download_gppd()

    gppd = pd.read_csv(GPPD_FILE, low_memory=False)

    print("GPPD total rows (all countries, all fuels):", len(gppd))

    nepal = gppd[
        gppd["country_long"].str.strip().str.lower() == "nepal"
    ].copy()

    print("Nepal rows (all fuel types):", len(nepal))

    hydro = nepal[
        nepal["primary_fuel"].str.strip().str.lower() == "hydro"
    ].copy()

    print("Nepal hydro plants:", len(hydro))
    print(
        "Total Nepal hydro capacity (MW) in GPPD:",
        round(hydro["capacity_mw"].sum(), 1),
    )
    print()

    records = []

    for _, plant in hydro.iterrows():

        lat = plant.get("latitude")
        lon = plant.get("longitude")

        if pd.isna(lat) or pd.isna(lon):
            continue

        point = Point(float(lon), float(lat))

        district_name = assign_point_to_district(point, boundaries)

        records.append(
            {
                "plant_name": plant.get("name"),
                "capacity_mw": plant.get("capacity_mw"),
                "district_name": district_name,
            }
        )

    plants_df = pd.DataFrame(records)

    unmatched = plants_df[plants_df["district_name"].isna()]
    if len(unmatched) > 0:
        print(
            f"WARNING: {len(unmatched)} hydro plant(s) did not fall "
            "inside any district polygon (likely near a border or "
            "miscoded coordinates):"
        )
        print(unmatched[["plant_name", "capacity_mw"]].to_string(index=False))
        print()

    plants_df = plants_df.dropna(subset=["district_name"])

    hydro_by_district = (
        plants_df.groupby("district_name")
        .agg(
            hydropower_capacity_mw=("capacity_mw", "sum"),
            hydropower_plant_count=("capacity_mw", "count"),
        )
        .reset_index()
    )

    return hydro_by_district


# ============================================================
# HOSPITALS AND SCHOOLS (OpenStreetMap via Overpass API)
# ============================================================

def download_osm_facilities() -> dict:

    if OSM_FACILITIES_FILE.exists() and OSM_FACILITIES_FILE.stat().st_size > 1_000:
        print(f"Using cached file: {OSM_FACILITIES_FILE}")
        return json.loads(OSM_FACILITIES_FILE.read_text(encoding="utf-8"))

    print("Querying Overpass API for hospitals and schools...")
    print("(This can take 30-90 seconds - one nationwide query.)")

    response = requests.post(
        OVERPASS_URL,
        data={"data": OVERPASS_QUERY},
        timeout=240,
        headers={"User-Agent": "NepalClimateCapstone/1.0"},
    )
    response.raise_for_status()

    payload = response.json()

    OSM_FACILITIES_FILE.write_text(
        json.dumps(payload),
        encoding="utf-8",
    )

    print(f"Saved to: {OSM_FACILITIES_FILE}\n")

    return payload


def build_facilities_table(boundaries: list) -> pd.DataFrame:

    payload = download_osm_facilities()

    elements = payload.get("elements", [])

    print(f"Total OSM elements returned: {len(elements)}")

    records = []

    for element in elements:

        tags = element.get("tags", {}) or {}
        amenity = tags.get("amenity")

        if amenity not in ("hospital", "school"):
            continue

        if element["type"] == "node":
            lat = element.get("lat")
            lon = element.get("lon")
        else:
            center = element.get("center", {}) or {}
            lat = center.get("lat")
            lon = center.get("lon")

        if lat is None or lon is None:
            continue

        point = Point(float(lon), float(lat))
        district_name = assign_point_to_district(point, boundaries)

        records.append(
            {
                "amenity": amenity,
                "district_name": district_name,
            }
        )

    facilities_df = pd.DataFrame(records)

    print("Total hospital records:", (facilities_df["amenity"] == "hospital").sum())
    print("Total school records:", (facilities_df["amenity"] == "school").sum())

    unmatched = facilities_df[facilities_df["district_name"].isna()]
    if len(unmatched) > 0:
        print(
            f"\nNote: {len(unmatched)} facility record(s) fell outside "
            "all district polygons and were dropped (likely near the "
            "border or slightly outside Nepal in OSM data)."
        )

    facilities_df = facilities_df.dropna(subset=["district_name"])

    facilities_by_district = (
        facilities_df.groupby(["district_name", "amenity"])
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )

    facilities_by_district.columns.name = None

    for col in ("hospital", "school"):
        if col not in facilities_by_district.columns:
            facilities_by_district[col] = 0

    facilities_by_district = facilities_by_district.rename(
        columns={
            "hospital": "hospital_count",
            "school": "school_count",
        }
    )

    return facilities_by_district[
        ["district_name", "hospital_count", "school_count"]
    ]


# ============================================================
# BUILD FINAL INFRASTRUCTURE TABLE
# ============================================================

def build_infrastructure():

    print("Starting infrastructure enrichment (Step 5)...\n")

    boundaries = load_boundaries()

    print("---- Hydropower ----\n")
    hydro_table = build_hydropower_table(boundaries)

    print("\n---- Hospitals and schools ----\n")
    facilities_table = build_facilities_table(boundaries)

    # ---- Merge everything onto the full 77-district list ----
    all_districts = pd.DataFrame(
        {"district_name": [d["district_name"] for d in boundaries]}
    )

    merged = all_districts.merge(
        hydro_table, on="district_name", how="left"
    ).merge(
        facilities_table, on="district_name", how="left"
    )

    for col in (
        "hydropower_capacity_mw",
        "hydropower_plant_count",
        "hospital_count",
        "school_count",
    ):
        merged[col] = merged[col].fillna(0)

    merged["hydropower_plant_count"] = merged["hydropower_plant_count"].astype(int)
    merged["hospital_count"] = merged["hospital_count"].astype(int)
    merged["school_count"] = merged["school_count"].astype(int)

    # ---- Attach district_id via crosswalk ----
    crosswalk = pd.read_csv(CROSSWALK_FILE)
    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(normalize_name)
    merged["boundary_norm"] = merged["district_name"].map(normalize_name)

    merged = merged.merge(
        crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]],
        on="boundary_norm",
        how="left",
    )

    if merged["district_id"].isna().any():
        print("\nWARNING: unmatched districts:")
        print(
            merged.loc[merged["district_id"].isna(), "district_name"]
            .to_string(index=False)
        )
        raise RuntimeError("Infrastructure-to-crosswalk matching failed.")

    columns = [
        "district_id",
        "district_name",
        "hydropower_capacity_mw",
        "hydropower_plant_count",
        "hospital_count",
        "school_count",
    ]

    merged = merged[columns].sort_values("district_id")

    merged.to_csv(OUTPUT_FILE, index=False)

    print("\nCreated:")
    print(OUTPUT_FILE)
    print("\nShape:", merged.shape)
    print("\nMissing values:")
    print(merged.isna().sum().sort_values(ascending=False).to_string())
    print("\nTotals (sanity check):")
    print("  Total hydropower capacity (MW):", merged["hydropower_capacity_mw"].sum())
    print("  Total hydropower plants:", merged["hydropower_plant_count"].sum())
    print("  Total hospitals:", merged["hospital_count"].sum())
    print("  Total schools:", merged["school_count"].sum())
    print("\nTop 10 districts by hydropower capacity:")
    print(
        merged.sort_values("hydropower_capacity_mw", ascending=False)
        .head(10)[["district_name", "hydropower_capacity_mw", "hydropower_plant_count"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    build_infrastructure()
