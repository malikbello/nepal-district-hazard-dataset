from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from pyproj import Transformer
from shapely.geometry import LineString, shape
from shapely.ops import transform as shapely_transform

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

OSM_ROADS_FILE = RAW / "osm_roads_nepal.json"
OUTPUT_FILE = RAW / "district_roads_bridges.csv"

NEPAL_BBOX = (26.3, 80.0, 30.5, 88.3)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Vehicle-accessible road classes only. Footways, tracks, paths, and
# steps are excluded - for a disaster-access story we care about
# routes a vehicle or aid convoy could use, not every mapped trail.
# This is a deliberate scope choice, not a data gap - document it in
# the methodology.
HIGHWAY_CLASSES = (
    "motorway|trunk|primary|secondary|tertiary|unclassified|residential"
)

OVERPASS_QUERY = f"""
[out:json][timeout:180];
way["highway"~"^({HIGHWAY_CLASSES})$"]
   ({NEPAL_BBOX[0]},{NEPAL_BBOX[1]},{NEPAL_BBOX[2]},{NEPAL_BBOX[3]});
out geom;
"""

# Custom Transverse Mercator centered on Nepal, used instead of a
# single UTM zone because Nepal straddles UTM 44N/45N - a country-
# centered projection avoids distortion issues near the zone
# boundary and gives accurate length/area in meters everywhere.
NEPAL_TM_PROJ = (
    "+proj=tmerc +lat_0=28 +lon_0=84 +k=0.9999 "
    "+x_0=500000 +y_0=0 +ellps=WGS84 +units=m +no_defs"
)


# ============================================================
# LOAD BOUNDARIES (projected to meters)
# ============================================================

def load_boundaries_projected():

    if not BOUNDARY_FILE.exists():
        raise FileNotFoundError(f"Missing:\n{BOUNDARY_FILE}")

    payload = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    features = payload.get("features", [])

    if not features:
        raise RuntimeError("Boundary GeoJSON contains no features.")

    transformer = Transformer.from_crs(
        "EPSG:4326", NEPAL_TM_PROJ, always_xy=True
    )

    def project(geom):
        return shapely_transform(
            lambda x, y: transformer.transform(x, y), geom
        )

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

        geom_wgs84 = shape(geometry)
        geom_projected = project(geom_wgs84)

        boundaries.append(
            {
                "district_name": str(name).strip(),
                "geometry": geom_projected,
                "bounds": geom_projected.bounds,
                "area_km2_true": geom_projected.area / 1_000_000,
            }
        )

    if len(boundaries) != 77:
        raise RuntimeError(
            f"Expected 77 districts but found {len(boundaries)}."
        )

    return boundaries, transformer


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


def bounds_overlap(b1, b2) -> bool:
    """Fast reject: do two (minx,miny,maxx,maxy) boxes overlap at all?"""
    return not (
        b1[2] < b2[0] or b2[2] < b1[0] or b1[3] < b2[1] or b2[3] < b1[1]
    )


# ============================================================
# DOWNLOAD OSM ROAD NETWORK
# ============================================================

def download_osm_roads() -> dict:

    if OSM_ROADS_FILE.exists() and OSM_ROADS_FILE.stat().st_size > 1_000:
        print(f"Using cached file: {OSM_ROADS_FILE}")
        return json.loads(OSM_ROADS_FILE.read_text(encoding="utf-8"))

    print("Querying Overpass API for Nepal's road network...")
    print("(Vehicle-accessible classes only - this may take 1-3 minutes.)")

    response = requests.post(
        OVERPASS_URL,
        data={"data": OVERPASS_QUERY},
        timeout=300,
        headers={"User-Agent": "NepalClimateCapstone/1.0"},
    )
    response.raise_for_status()

    payload = response.json()

    OSM_ROADS_FILE.write_text(json.dumps(payload), encoding="utf-8")

    print(f"Saved to: {OSM_ROADS_FILE}\n")

    return payload


# ============================================================
# BUILD ROADS + BRIDGES TABLE
# ============================================================

def build_roads_bridges():

    print("Starting roads/bridges enrichment (Step 6)...\n")

    boundaries, transformer = load_boundaries_projected()

    payload = download_osm_roads()
    elements = payload.get("elements", [])

    print(f"Total OSM way elements returned: {len(elements)}\n")

    # Initialize per-district accumulators.
    road_length_m = {d["district_name"]: 0.0 for d in boundaries}
    bridge_length_m = {d["district_name"]: 0.0 for d in boundaries}
    bridge_count = {d["district_name"]: 0 for d in boundaries}

    processed = 0
    skipped_no_geometry = 0

    for element in elements:

        geometry_points = element.get("geometry")

        if not geometry_points:
            skipped_no_geometry += 1
            continue

        coords = [(pt["lon"], pt["lat"]) for pt in geometry_points]

        if len(coords) < 2:
            continue

        line_wgs84 = LineString(coords)
        line_projected = shapely_transform(
            lambda x, y: transformer.transform(x, y), line_wgs84
        )

        line_bounds = line_projected.bounds
        tags = element.get("tags", {}) or {}
        is_bridge = tags.get("bridge") == "yes"

        for district in boundaries:

            if not bounds_overlap(line_bounds, district["bounds"]):
                continue

            clipped = line_projected.intersection(district["geometry"])

            if clipped.is_empty:
                continue

            length_m = clipped.length

            if length_m <= 0:
                continue

            road_length_m[district["district_name"]] += length_m

            if is_bridge:
                bridge_length_m[district["district_name"]] += length_m
                bridge_count[district["district_name"]] += 1

        processed += 1

        if processed % 1000 == 0:
            print(f"  processed {processed}/{len(elements)} ways...")

    print(f"\nDone processing ways. Skipped (no geometry): {skipped_no_geometry}")

    # ---- Assemble output table ----
    records = []
    for district in boundaries:
        name = district["district_name"]
        records.append(
            {
                "district_name": name,
                "area_km2_true": round(district["area_km2_true"], 1),
                "road_length_km": round(road_length_m[name] / 1000, 2),
                "bridge_count": bridge_count[name],
                "bridge_length_km": round(bridge_length_m[name] / 1000, 2),
            }
        )

    roads_df = pd.DataFrame(records)

    roads_df["road_density_km_per_km2"] = (
        roads_df["road_length_km"] / roads_df["area_km2_true"]
    ).round(4)

    # ---- Attach district_id ----
    crosswalk = pd.read_csv(CROSSWALK_FILE)
    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(normalize_name)
    roads_df["boundary_norm"] = roads_df["district_name"].map(normalize_name)

    roads_df = roads_df.merge(
        crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]],
        on="boundary_norm",
        how="left",
    )

    if roads_df["district_id"].isna().any():
        print("\nWARNING: unmatched districts:")
        print(
            roads_df.loc[roads_df["district_id"].isna(), "district_name"]
            .to_string(index=False)
        )
        raise RuntimeError("Roads-to-crosswalk matching failed.")

    columns = [
        "district_id",
        "district_name",
        "area_km2_true",
        "road_length_km",
        "road_density_km_per_km2",
        "bridge_count",
        "bridge_length_km",
    ]

    roads_df = roads_df[columns].sort_values("district_id")

    roads_df.to_csv(OUTPUT_FILE, index=False)

    print("\nCreated:")
    print(OUTPUT_FILE)
    print("\nShape:", roads_df.shape)
    print("\nMissing values:")
    print(roads_df.isna().sum().sort_values(ascending=False).to_string())
    print("\nTotals (sanity check):")
    print("  Total road length (km):", round(roads_df["road_length_km"].sum(), 1))
    print("  Total bridge segments:", roads_df["bridge_count"].sum())
    print("  Total bridge length (km):", round(roads_df["bridge_length_km"].sum(), 1))
    print("\nTop 10 districts by road length:")
    print(
        roads_df.sort_values("road_length_km", ascending=False)
        .head(10)[["district_name", "road_length_km", "road_density_km_per_km2", "bridge_count"]]
        .to_string(index=False)
    )
    print("\nBottom 10 districts by road density (potential access-risk areas):")
    print(
        roads_df.sort_values("road_density_km_per_km2")
        .head(10)[["district_name", "road_length_km", "road_density_km_per_km2"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    build_roads_bridges()
