from __future__ import annotations

import math
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.mask import mask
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

DEM_ZIP = RAW / "hydrosheds_asia_dem_15s.zip"
DEM_DIR = RAW / "hydrosheds_dem"

OUTPUT_FILE = (
    RAW / "district_terrain_hydrology.csv"
)


# ============================================================
# HYDROSHEDS
# ============================================================

DEM_URL = (
    "https://data.hydrosheds.org/file/"
    "hydrosheds-v1-dem/"
    "hyd_as_dem_15s.zip"
)


# ============================================================
# HTTP DOWNLOAD
# ============================================================

def download_file(
    url: str,
    target: Path,
) -> None:

    if (
        target.exists()
        and target.stat().st_size > 10_000
    ):
        print(
            f"Using cached file: {target}"
        )
        return

    print(
        "Downloading HydroSHEDS Asia 15s DEM..."
    )

    with requests.get(
        url,
        stream=True,
        timeout=300,
        headers={
            "User-Agent":
                "NepalClimateCapstone/1.0"
        },
    ) as response:

        response.raise_for_status()

        total = int(
            response.headers.get(
                "content-length",
                0,
            )
        )

        downloaded = 0

        with open(target, "wb") as file:

            for chunk in response.iter_content(
                chunk_size=1024 * 1024
            ):

                if not chunk:
                    continue

                file.write(chunk)

                downloaded += len(chunk)

                if total:
                    pct = (
                        downloaded
                        / total
                        * 100
                    )

                    print(
                        f"\r{pct:6.2f}%",
                        end="",
                    )

    print("\nDownload complete.")


# ============================================================
# EXTRACT DEM
# ============================================================

def extract_dem() -> Path:

    DEM_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    existing = list(
        DEM_DIR.rglob(
            "*.tif"
        )
    )

    if existing:

        print(
            "Using cached DEM:"
        )

        for path in existing:
            print(
                f"  {path}"
            )

        return existing[0]

    print(
        "Extracting HydroSHEDS DEM..."
    )

    with zipfile.ZipFile(
        DEM_ZIP,
        "r",
    ) as archive:

        archive.extractall(
            DEM_DIR
        )

    tif_files = list(
        DEM_DIR.rglob("*.tif")
    )

    if not tif_files:
        raise RuntimeError(
            "HydroSHEDS ZIP contains "
            "no GeoTIFF files."
        )

    print(
        f"Found {len(tif_files)} DEM "
        "tile(s)."
    )

    # For the Asia continental file this is
    # normally a single mosaic. If there are
    # multiple tiles we will merge them later.
    return tif_files[0]


# ============================================================
# LOAD GEOJSON
# ============================================================

def load_boundaries():

    if not BOUNDARY_FILE.exists():
        raise FileNotFoundError(
            f"Missing:\n{BOUNDARY_FILE}"
        )

    import json

    payload = json.loads(
        BOUNDARY_FILE.read_text(
            encoding="utf-8"
        )
    )

    features = payload.get(
        "features",
        [],
    )

    if not features:
        raise RuntimeError(
            "Boundary GeoJSON contains "
            "no features."
        )

    boundaries = []

    for feature in features:

        props = (
            feature.get(
                "properties",
                {},
            )
            or {}
        )

        name = (
            props.get("district_name")
            or props.get("DISTRICT")
            or props.get("District")
            or props.get("name")
            or props.get("NAME")
            or props.get("shapeName")
        )

        geometry = feature.get(
            "geometry"
        )

        if not name or not geometry:
            continue

        boundaries.append(
            {
                "district_name":
                    str(name).strip(),
                "geometry":
                    shape(geometry),
            }
        )

    if len(boundaries) != 77:

        raise RuntimeError(
            "Expected 77 districts but "
            f"found {len(boundaries)}."
        )

    return boundaries


# ============================================================
# DISTRICT NAME NORMALIZATION
# ============================================================

def normalize_name(
    name: str,
) -> str:

    value = (
        str(name)
        .strip()
        .lower()
    )

    replacements = {
        "dhanusa":
            "dhanusha",

        "kavrepalanchowk":
            "kavrepalanchok",

        "eastern rukum":
            "rukum east",

        "western rukum":
            "rukum west",

        "nawalpur":
            "nawalparasi east",

        "parasi":
            "nawalparasi west",
    }

    return replacements.get(
        value,
        value,
    )


# ============================================================
# TERRAIN CALCULATIONS
# ============================================================

def calculate_slope(
    elevation: np.ndarray,
    transform,
) -> np.ndarray:
    """
    Approximate terrain slope in degrees.

    Uses numpy gradient on the raster.
    """

    elevation = elevation.astype(
        "float64"
    )

    x_resolution = abs(
        transform.a
    )

    y_resolution = abs(
        transform.e
    )

    dz_dy, dz_dx = np.gradient(
        elevation,
        y_resolution,
        x_resolution,
    )

    slope_radians = np.arctan(
        np.sqrt(
            dz_dx ** 2
            +
            dz_dy ** 2
        )
    )

    return np.degrees(
        slope_radians
    )


def summarize_district(
    district_name: str,
    geometry,
    dataset,
) -> dict:
    """
    Calculate district-level elevation and slope statistics.

    The DEM is explicitly converted to float64 so that
    masked cells can safely be represented with NaN.
    """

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
            "elevation_mean_m": np.nan,
            "elevation_min_m": np.nan,
            "elevation_max_m": np.nan,
            "elevation_std_m": np.nan,
            "slope_mean_deg": np.nan,
            "slope_max_deg": np.nan,
            "slope_std_deg": np.nan,
        }

    # DEM comes back as masked int16.
    # Convert to float BEFORE filling with NaN.
    elevation = clipped[0].astype(
        "float64"
    )

    if np.ma.isMaskedArray(elevation):

        values = elevation.compressed()

        filled = elevation.filled(
            np.nan
        )

    else:

        values = elevation[
            np.isfinite(elevation)
        ]

        filled = elevation

    if len(values) == 0:
        return {
            "district_name": district_name,
            "elevation_mean_m": np.nan,
            "elevation_min_m": np.nan,
            "elevation_max_m": np.nan,
            "elevation_std_m": np.nan,
            "slope_mean_deg": np.nan,
            "slope_max_deg": np.nan,
            "slope_std_deg": np.nan,
        }

    # Calculate terrain slope.
    slope = calculate_slope(
        filled,
        clipped_transform,
    )

    slope_values = slope[
        np.isfinite(slope)
    ]

    return {
        "district_name": district_name,

        "elevation_mean_m": float(
            np.mean(values)
        ),

        "elevation_min_m": float(
            np.min(values)
        ),

        "elevation_max_m": float(
            np.max(values)
        ),

        "elevation_std_m": float(
            np.std(values)
        ),

        "slope_mean_deg": (
            float(
                np.mean(slope_values)
            )
            if len(slope_values)
            else np.nan
        ),

        "slope_max_deg": (
            float(
                np.percentile(
                    slope_values,
                    99,
                )
            )
            if len(slope_values)
            else np.nan
        ),

        "slope_std_deg": (
            float(
                np.std(slope_values)
            )
            if len(slope_values)
            else np.nan
        ),
    }


# ============================================================
# BUILD TERRAIN TABLE
# ============================================================

def build_terrain():

    print(
        "Starting terrain enrichment..."
    )

    download_file(
        DEM_URL,
        DEM_ZIP,
    )

    dem_file = extract_dem()

    boundaries = load_boundaries()

    results = []

    print(
        f"\nProcessing {len(boundaries)} "
        "districts..."
    )

    with rasterio.open(
        dem_file
    ) as dataset:

        print(
            "DEM CRS:",
            dataset.crs,
        )

        print(
            "DEM resolution:",
            dataset.res,
        )

        for i, district in enumerate(
            boundaries,
            start=1,
        ):

            print(
                f"{i:02d}/77 "
                f"{district['district_name']}"
            )

            result = summarize_district(
                district[
                    "district_name"
                ],
                district[
                    "geometry"
                ],
                dataset,
            )

            results.append(
                result
            )

    terrain = pd.DataFrame(
        results
    )

    # Attach district_id from crosswalk.
    crosswalk = pd.read_csv(
        CROSSWALK_FILE
    )

    crosswalk[
        "boundary_norm"
    ] = (
        crosswalk[
            "geoboundaries_name"
        ]
        .map(normalize_name)
    )

    terrain[
        "boundary_norm"
    ] = (
        terrain[
            "district_name"
        ]
        .map(normalize_name)
    )

    terrain = terrain.merge(
        crosswalk[
            [
                "district_id",
                "geoboundaries_name",
                "boundary_norm",
            ]
        ],
        on="boundary_norm",
        how="left",
    )

    # Validation.
    if terrain[
        "district_id"
    ].isna().any():

        print(
            "\nWARNING: Some districts "
            "could not be matched:"
        )

        print(
            terrain.loc[
                terrain[
                    "district_id"
                ].isna(),
                "district_name",
            ].to_string(
                index=False
            )
        )

        raise RuntimeError(
            "Terrain-to-crosswalk "
            "matching failed."
        )

    # Keep clean order.
    columns = [
        "district_id",
        "district_name",
        "elevation_mean_m",
        "elevation_min_m",
        "elevation_max_m",
        "elevation_std_m",
        "slope_mean_deg",
        "slope_max_deg",
        "slope_std_deg",
    ]

    terrain = terrain[
        columns
    ].sort_values(
        "district_id"
    )

    terrain.to_csv(
        OUTPUT_FILE,
        index=False,
    )

    print(
        "\nCreated:"
    )

    print(
        OUTPUT_FILE
    )

    print(
        "\nShape:",
        terrain.shape,
    )

    print(
        "\nMissing values:"
    )

    print(
        terrain.isna()
        .sum()
        .sort_values(
            ascending=False
        )
        .to_string()
    )

    print(
        "\nElevation summary:"
    )

    print(
        terrain[
            [
                "elevation_mean_m",
                "elevation_min_m",
                "elevation_max_m",
            ]
        ]
        .describe()
        .round(2)
        .to_string()
    )


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    build_terrain()
