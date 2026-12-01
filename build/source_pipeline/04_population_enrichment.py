from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

# ============================================================
# PATHS
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

RAW = ROOT / "raw"
DATA = ROOT / "data"

RAW.mkdir(parents=True, exist_ok=True)
DATA.mkdir(parents=True, exist_ok=True)

CROSSWALK_FILE = RAW / "district_crosswalk.csv"
POPULATION_FILE = RAW / "district_population_2021.csv"

OUTPUT_FILE = RAW / "district_population_enriched.csv"

# National average household size, NPHC 2021 (NSO official figure).
# True household size varies by district (NSO reports a range from
# about 4.33 in mountain districts up to 5.94 in Rautahat), but a
# clean per-district table was not accessible for this project due
# to a data-portal outage. This constant is used as a transparent,
# clearly-labeled approximation rather than an invented figure.
NATIONAL_AVG_HOUSEHOLD_SIZE = 4.37


# ============================================================
# BUILD ENRICHED POPULATION TABLE
# ============================================================

def build_population_enrichment():

    print("Starting population enrichment (Step 4)...\n")

    crosswalk = pd.read_csv(CROSSWALK_FILE)
    population = pd.read_csv(POPULATION_FILE)

    print("Crosswalk shape:", crosswalk.shape)
    print("Population shape:", population.shape)
    print()

    # The crosswalk already carries population, sex ratio, density,
    # and growth rate per district_id (built in Step 1). We use that
    # as the base table since it's already matched 77/77.
    enriched = crosswalk[
        [
            "district_id",
            "geoboundaries_name",
            "census_name",
            "province",
            "population",
            "sex_ratio_m_per_100_f",
            "population_density_per_km2",
            "annual_growth_rate_pct",
        ]
    ].copy()

    # ---- Derived exposure metrics ----

    # Approximate district area from population and density
    # (area = population / density). Useful later for normalizing
    # infrastructure counts (e.g. roads per km^2).
    enriched["area_km2_estimated"] = (
        enriched["population"]
        / enriched["population_density_per_km2"]
    ).round(1)

    # Household count, estimated using the national average household
    # size (see constant above). Flagged explicitly as an estimate.
    enriched["household_size_used"] = NATIONAL_AVG_HOUSEHOLD_SIZE

    enriched["households_estimated"] = (
        enriched["population"] / NATIONAL_AVG_HOUSEHOLD_SIZE
    ).round(0).astype(int)

    # ---- Simple exposure score ----
    # A transparent, unweighted composite: normalize population and
    # density to 0-100 and average them. This is intentionally basic
    # (not a hidden model) so students can see exactly how it's built
    # and adjust weights themselves later if they choose.
    def normalize_0_100(series: pd.Series) -> pd.Series:
        return (
            (series - series.min())
            / (series.max() - series.min())
            * 100
        )

    enriched["population_score_0_100"] = normalize_0_100(
        enriched["population"]
    ).round(1)

    enriched["density_score_0_100"] = normalize_0_100(
        enriched["population_density_per_km2"]
    ).round(1)

    enriched["exposure_score_0_100"] = (
        (
            enriched["population_score_0_100"]
            + enriched["density_score_0_100"]
        )
        / 2
    ).round(1)

    enriched = enriched.sort_values("district_id")

    enriched.to_csv(OUTPUT_FILE, index=False)

    print("Created:")
    print(OUTPUT_FILE)
    print()
    print("Shape:", enriched.shape)
    print()
    print("Missing values:")
    print(enriched.isna().sum().sort_values(ascending=False).to_string())
    print()
    print("Preview:")
    print(enriched.head(10).to_string(index=False))
    print()
    print("Exposure score summary:")
    print(
        enriched[
            [
                "population_score_0_100",
                "density_score_0_100",
                "exposure_score_0_100",
            ]
        ]
        .describe()
        .round(2)
        .to_string()
    )
    print()
    print("NOTE: households_estimated uses NSO's national average")
    print(
        f"household size ({NATIONAL_AVG_HOUSEHOLD_SIZE}), not true "
        "district-level household size, due to a data-portal outage "
        "during this project. Document this in the methodology / "
        "limitations section of the final report."
    )


if __name__ == "__main__":
    build_population_enrichment()
