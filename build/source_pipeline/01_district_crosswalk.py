from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"
RAW.mkdir(exist_ok=True)

BOUNDARY_FILE = RAW / "nepal_adm2.geojson"
POPULATION_FILE = RAW / "district_population_2021.csv"
OUTPUT_FILE = RAW / "district_crosswalk.csv"

# Acesmndr states that this generated GeoJSON contains all 77
# Nepal districts.
BOUNDARY_URL = (
    "https://raw.githubusercontent.com/Acesmndr/"
    "nepal-geojson/master/generated-geojson/"
    "nepal-with-districts-acesmndr.geojson"
)


def norm_name(value: str) -> str:
    s = str(value).strip().lower()

    s = s.replace("’", "'")
    s = s.replace("–", "-")
    s = s.replace("—", "-")

    s = re.sub(r"\bdistrict\b", "", s)
    s = re.sub(r"\s+", " ", s)

    return s.strip()


ALIASES = {
    # -----------------------------
    # Common spelling differences
    # -----------------------------
    "dhanusa": "dhanusha",
    "dhanusha": "dhanusha",

    "kavrepalanchowk": "kavrepalanchok",
    "kavrepalanchok": "kavrepalanchok",

    "kapilbastu": "kapilvastu",
    "kapilvastu": "kapilvastu",

    # -----------------------------
    # Sindhupalchok
    # -----------------------------
    "sindhupalchowk": "sindhupalchok",
    "sindhupalchok": "sindhupalchok",

    # -----------------------------
    # Rukum East / West
    # -----------------------------
    "eastern rukum": "rukum east",
    "rukum east": "rukum east",
    "rukum (east)": "rukum east",
    "eastern rukum district": "rukum east",

    "western rukum": "rukum west",
    "rukum west": "rukum west",
    "rukum (west)": "rukum west",
    "western rukum district": "rukum west",

    # -----------------------------
    # Nawalparasi split
    # -----------------------------
    "nawalpur": "nawalparasi east",
    "nawalparasi east": "nawalparasi east",
    "nawalparasi (east)": "nawalparasi east",
    "nawalparasi bardghat susta east":
        "nawalparasi east",
    "nawalparasi (bardghat susta east)":
        "nawalparasi east",

    "parasi": "nawalparasi west",
    "nawalparasi west": "nawalparasi west",
    "nawalparasi (west)": "nawalparasi west",
    "nawalparasi bardghat susta west":
        "nawalparasi west",
    "nawalparasi (bardghat susta west)":
        "nawalparasi west",
}

EXPLICIT_DISTRICT_MAP = {
    "KAPILVASTU": "Kapilvastu",
    "EASTERN RUKUM": "Rukum East",
    "WESTERN RUKUM": "Rukum West",
}

def canonical(value: str) -> str:
    name = norm_name(value)
    return ALIASES.get(name, name)


def download_boundary() -> None:
    if (
        BOUNDARY_FILE.exists()
        and BOUNDARY_FILE.stat().st_size > 1000
    ):
        print(
            "Using cached boundary file:",
            BOUNDARY_FILE,
        )
        return

    print(
        "Downloading 77-district Nepal GeoJSON..."
    )

    response = requests.get(
        BOUNDARY_URL,
        timeout=120,
        headers={
            "User-Agent": (
                "NepalClimateCapstone/1.0"
            )
        },
    )

    response.raise_for_status()

    BOUNDARY_FILE.write_bytes(
        response.content
    )

    print(
        f"Saved boundary file: {BOUNDARY_FILE}"
    )


def find_property(
    properties: dict,
    candidates: list[str],
):
    for key in candidates:
        if key in properties:
            value = properties[key]

            if value not in (
                None,
                "",
                "null",
            ):
                return value

    return None


def load_boundary_names() -> pd.DataFrame:
    download_boundary()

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
            "Boundary GeoJSON contains no features."
        )

    rows = []

    for feature in features:
        properties = (
            feature.get(
                "properties",
                {},
            )
            or {}
        )

        name = find_property(
            properties,
            [
                "district_name",
                "DISTRICT",
                "District",
                "name",
                "NAME",
                "shapeName",
                "NAME_2",
            ],
        )

        original_name = str(name).strip()
        if original_name.upper() in EXPLICIT_DISTRICT_MAP:
            name = EXPLICIT_DISTRICT_MAP[
        original_name.upper()
    ]

        province = find_property(
            properties,
            [
                "province_name_en",
                "province",
                "Province",
            ],
        )

        if not name:
            continue

        rows.append(
            {
                "geoboundaries_name": str(
                    name
                ).strip(),
                "boundary_province": (
                    str(province).strip()
                    if province
                    else None
                ),
            }
        )

    df = pd.DataFrame(rows)

    df["boundary_norm"] = (
        df["geoboundaries_name"]
        .map(canonical)
    )

    df = df.drop_duplicates(
        "boundary_norm"
    )

    return df


def load_population() -> pd.DataFrame:
    if not POPULATION_FILE.exists():
        raise FileNotFoundError(
            f"Missing population file: "
            f"{POPULATION_FILE}"
        )

    df = pd.read_csv(
        POPULATION_FILE
    )

    required = {
        "district_name",
        "population",
    }

    missing = (
        required
        - set(df.columns)
    )

    if missing:
        raise ValueError(
            "Population file is missing: "
            f"{sorted(missing)}"
        )

    df["census_name"] = (
        df["district_name"]
        .astype(str)
        .str.strip()
    )

    df["census_norm"] = (
        df["census_name"]
        .map(canonical)
    )

    keep = [
        "census_name",
        "census_norm",
    ]

    optional = [
        "province",
        "population",
        "sex_ratio_m_per_100_f",
        "population_density_per_km2",
        "annual_growth_rate_pct",
    ]

    for column in optional:
        if column in df.columns:
            keep.append(column)

    return df[keep].drop_duplicates(
        "census_norm"
    )


def create_crosswalk() -> pd.DataFrame:
    boundary = load_boundary_names()
    population = load_population()

    print(
        f"Boundary districts found: {len(boundary)}"
    )

    print(
        f"Census districts found: "
        f"{len(population)}"
    )

    if len(boundary) != 77:
        print(
            "\nWARNING:"
            f" boundary source returned "
            f"{len(boundary)} unique districts."
        )

        print(
            "\nBoundary district names:"
        )

        print(
            boundary[
                "geoboundaries_name"
            ]
            .sort_values()
            .to_string(index=False)
        )

        raise RuntimeError(
            "Boundary source is not a complete "
            "77-district Nepal boundary dataset."
        )

    if len(population) != 77:
        raise RuntimeError(
            "Population reference should contain "
            f"77 districts, found {len(population)}."
        )

    crosswalk = boundary.merge(
        population,
        left_on="boundary_norm",
        right_on="census_norm",
        how="left",
    )

    crosswalk["match_status"] = (
        crosswalk["census_name"]
        .notna()
        .map(
            {
                True: "matched",
                False: "boundary_only",
            }
        )
    )

    unmatched = crosswalk[
        crosswalk["match_status"]
        != "matched"
    ]

    # Stable IDs.
    names = sorted(
        crosswalk[
            "boundary_norm"
        ].unique()
    )

    id_map = {
        name: f"NP{i:02d}"
        for i, name in enumerate(
            names,
            start=1,
        )
    }

    crosswalk["district_id"] = (
        crosswalk["boundary_norm"]
        .map(id_map)
    )

    columns = [
        "district_id",
        "geoboundaries_name",
        "census_name",
        "boundary_province",
        "province",
        "population",
        "sex_ratio_m_per_100_f",
        "population_density_per_km2",
        "annual_growth_rate_pct",
        "boundary_norm",
        "census_norm",
        "match_status",
    ]

    columns = [
        c
        for c in columns
        if c in crosswalk.columns
    ]

    crosswalk = (
        crosswalk[
            columns
        ]
        .sort_values(
            "district_id"
        )
        .reset_index(drop=True)
    )

    crosswalk.to_csv(
        OUTPUT_FILE,
        index=False,
    )

    print(
        "\nCreated:",
        OUTPUT_FILE,
    )

    print(
        f"Rows: {len(crosswalk)}"
    )

    print(
        "Matched:",
        (
            crosswalk[
                "match_status"
            ]
            == "matched"
        ).sum(),
    )

    print(
        "Unmatched:",
        (
            crosswalk[
                "match_status"
            ]
            != "matched"
        ).sum(),
    )

    if not unmatched.empty:
        print(
            "\nUnmatched boundary districts:"
        )

        print(
            unmatched[
                [
                    "geoboundaries_name",
                    "boundary_norm",
                ]
            ].to_string(index=False)
        )

    print(
        "\nFirst 15 rows:"
    )

    print(
        crosswalk.head(15)
        .to_string(index=False)
    )

    return crosswalk


def main() -> None:
    create_crosswalk()


if __name__ == "__main__":
    main()
