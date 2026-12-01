from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.mask import mask
from scipy.ndimage import distance_transform_edt
from shapely.geometry import shape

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

ACC_ZIP = RAW / "hydrosheds_asia_acc_15s.zip"
ACC_DIR = RAW / "hydrosheds_acc"

OUTPUT_FILE = RAW / "district_hydrology.csv"

# Flow accumulation threshold (in upstream cells) used to
# classify a pixel as "river channel". At 15 arc-second
# resolution, values in the low thousands are a reasonable
# starting point for a country the size of Nepal.
RIVER_THRESHOLD_CELLS = 1000

# Approximate pixel size in km at Nepal's latitude (~27-30N).
# This is a simplification (not geodesically exact) but is
# fine for comparing relative distances across districts.
PIXEL_SIZE_KM = 0.463

# Buffer (in degrees) applied to a district polygon on the
# fallback pass, for districts where no river channel pixel
# was found within the raw boundary. ~0.05 degrees is roughly
# 5-6 km at this latitude.
FALLBACK_BUFFER_DEG = 0.05


# ============================================================
# HYDROSHEDS FLOW ACCUMULATION
# ============================================================

ACC_URL = (
    "https://data.hydrosheds.org/file/"
    "hydrosheds-v1-acc/"
    "hyd_as_acc_15s.zip"
)


# ============================================================
# HTTP DOWNLOAD
# ============================================================

def download_file(url: str, target: Path) -> None:

    if target.exists() and target.stat().st_size > 10_000:
        print(f"Using cached file: {target}")
        return

    print("Downloading HydroSHEDS Asia 15s flow accumulation...")

    with requests.get(
        url,
        stream=True,
        timeout=300,
        headers={"User-Agent": "NepalClimateCapstone/1.0"},
    ) as response:

        response.raise_for_status()
        total = int(response.headers.get("content-length", 0))
        downloaded = 0

        with open(target, "wb") as file:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                file.write(chunk)
                downloaded += len(chunk)
                if total:
                    pct = downloaded / total * 100
                    print(f"\r{pct:6.2f}%", end="")

    print("\nDownload complete.")


def extract_acc() -> Path:

    ACC_DIR.mkdir(parents=True, exist_ok=True)

    existing = list(ACC_DIR.rglob("*.tif"))
    if existing:
        print("Using cached flow accumulation raster:")
        for path in existing:
            print(f"  {path}")
        return existing[0]

    print("Extracting HydroSHEDS flow accumulation...")

    with zipfile.ZipFile(ACC_ZIP, "r") as archive:
        archive.extractall(ACC_DIR)

    tif_files = list(ACC_DIR.rglob("*.tif"))
    if not tif_files:
        raise RuntimeError(
            "HydroSHEDS ZIP contains no GeoTIFF files."
        )

    print(f"Found {len(tif_files)} raster tile(s).")
    return tif_files[0]


# ============================================================
# LOAD BOUNDARIES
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
        "eastern rukum": "rukum east",
        "western rukum": "rukum west",
        "nawalpur": "nawalparasi east",
        "parasi": "nawalparasi west",
    }

    return replacements.get(value, value)


# ============================================================
# HYDROLOGY CALCULATIONS
# ============================================================

def summarize_district(district_name: str, geometry, dataset) -> dict:

    try:
        clipped, clipped_transform = mask(
            dataset,
            [geometry],
            crop=True,
            filled=False,
        )
    except ValueError:
        return {
            "district_name": district_name,
            "flow_acc_mean": np.nan,
            "flow_acc_max": np.nan,
            "river_cell_count": 0,
            "dist_to_river_mean_km": np.nan,
            "dist_to_river_max_km": np.nan,
            "has_major_river": np.nan,
        }

    flow_acc = clipped[0].astype("float64")

    if np.ma.isMaskedArray(flow_acc):
        mask_array = np.ma.getmaskarray(flow_acc)
        values = flow_acc.filled(np.nan)
    else:
        mask_array = ~np.isfinite(flow_acc)
        values = flow_acc

    valid = ~mask_array & np.isfinite(values)

    if valid.sum() == 0:
        return {
            "district_name": district_name,
            "flow_acc_mean": np.nan,
            "flow_acc_max": np.nan,
            "river_cell_count": 0,
            "dist_to_river_mean_km": np.nan,
            "dist_to_river_max_km": np.nan,
            "has_major_river": np.nan,
        }

    # River channel mask: cells above the accumulation threshold.
    river_mask = np.where(
        valid & (values >= RIVER_THRESHOLD_CELLS),
        1,
        0,
    )

    river_cell_count = int(river_mask.sum())

    if river_cell_count == 0:
        # No river channel pixel inside this clip. Distance is left
        # as NaN here; the caller may retry with a buffered geometry.
        dist_mean = np.nan
        dist_max = np.nan
    else:
        not_river = river_mask == 0
        distance_pixels = distance_transform_edt(not_river)
        distance_km = distance_pixels * PIXEL_SIZE_KM

        district_distances = distance_km[valid]

        dist_mean = float(np.mean(district_distances))
        dist_max = float(np.max(district_distances))

    return {
        "district_name": district_name,
        "flow_acc_mean": float(np.mean(values[valid])),
        "flow_acc_max": float(np.max(values[valid])),
        "river_cell_count": river_cell_count,
        "dist_to_river_mean_km": dist_mean,
        "dist_to_river_max_km": dist_max,
        "has_major_river": int(
            np.max(values[valid]) >= RIVER_THRESHOLD_CELLS * 10
        ),
    }


# ============================================================
# BUILD HYDROLOGY TABLE
# ============================================================

def build_hydrology():

    print("Starting hydrology enrichment...")

    download_file(ACC_URL, ACC_ZIP)
    acc_file = extract_acc()
    boundaries = load_boundaries()

    results = []

    print(f"\nProcessing {len(boundaries)} districts...")

    with rasterio.open(acc_file) as dataset:

        print("Raster CRS:", dataset.crs)
        print("Raster resolution:", dataset.res)

        for i, district in enumerate(boundaries, start=1):
            print(f"{i:02d}/77 {district['district_name']}")

            result = summarize_district(
                district["district_name"],
                district["geometry"],
                dataset,
            )
            results.append(result)

        # --------------------------------------------------------
        # Fallback pass: any district with no river channel pixel
        # found in its raw boundary gets a second attempt using a
        # small buffer, since a real channel may run just outside
        # the strict polygon edge (common for small or
        # high-altitude districts, e.g. Manang, Bhaktapur).
        # --------------------------------------------------------
        for i, result in enumerate(results):

            if result["river_cell_count"] != 0:
                continue

            print(
                f"\nRetrying {result['district_name']} "
                f"with a buffered boundary (+{FALLBACK_BUFFER_DEG} deg)..."
            )

            buffered_geometry = boundaries[i]["geometry"].buffer(
                FALLBACK_BUFFER_DEG
            )

            retry = summarize_district(
                result["district_name"],
                buffered_geometry,
                dataset,
            )

            retry["district_name"] = result["district_name"]
            results[i] = retry

            if retry["river_cell_count"] == 0:
                print(
                    f"  Still no river channel found for "
                    f"{result['district_name']} after buffering. "
                    "Leaving as NaN - likely a genuinely remote area."
                )
            else:
                print(
                    f"  Resolved: found {retry['river_cell_count']} "
                    "river cell(s) after buffering."
                )

    hydrology = pd.DataFrame(results)

    crosswalk = pd.read_csv(CROSSWALK_FILE)
    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(
        normalize_name
    )

    hydrology["boundary_norm"] = hydrology["district_name"].map(
        normalize_name
    )

    hydrology = hydrology.merge(
        crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]],
        on="boundary_norm",
        how="left",
    )

    if hydrology["district_id"].isna().any():
        print("\nWARNING: Some districts could not be matched:")
        print(
            hydrology.loc[
                hydrology["district_id"].isna(), "district_name"
            ].to_string(index=False)
        )
        raise RuntimeError("Hydrology-to-crosswalk matching failed.")

    columns = [
        "district_id",
        "district_name",
        "flow_acc_mean",
        "flow_acc_max",
        "river_cell_count",
        "dist_to_river_mean_km",
        "dist_to_river_max_km",
        "has_major_river",
    ]

    hydrology = hydrology[columns].sort_values("district_id")

    hydrology.to_csv(OUTPUT_FILE, index=False)

    print("\nCreated:")
    print(OUTPUT_FILE)

    print("\nShape:", hydrology.shape)

    print("\nMissing values:")
    print(hydrology.isna().sum().sort_values(ascending=False).to_string())

    print("\nDistance-to-river summary (km):")
    print(
        hydrology[["dist_to_river_mean_km", "dist_to_river_max_km"]]
        .describe()
        .round(2)
        .to_string()
    )

    print("\nDistricts with a major river:")
    print(int(hydrology["has_major_river"].sum()), "of 77")

    remaining_nan = hydrology[hydrology["dist_to_river_mean_km"].isna()]
    if len(remaining_nan) > 0:
        print("\nDistricts still missing distance-to-river after fallback:")
        print(
            remaining_nan[["district_id", "district_name"]].to_string(
                index=False
            )
        )


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    build_hydrology()
