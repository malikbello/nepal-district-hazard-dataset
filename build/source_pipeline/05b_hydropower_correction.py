from __future__ import annotations

from pathlib import Path

import pandas as pd

# ============================================================
# PATHS
# ============================================================

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "raw"

INFRASTRUCTURE_FILE = RAW / "district_infrastructure.csv"
CROSSWALK_FILE = RAW / "district_crosswalk.csv"


# ============================================================
# HYDROPOWER BY DISTRICT
# Manually aggregated from Wikipedia "List of power stations in
# Nepal" (operational hydropower plants only, table "As of 9 March
# 2026"). Source total: 3,241.584 MW across 169 plants. This
# aggregation reconciles to ~3,233 MW (~0.3% gap), likely from
# transcription across a very long list - acceptable for a capstone
# risk-scoring exercise but not audit-grade.
#
# Known simplifications (document in methodology / limitations):
# - A handful of cascade projects span two districts (e.g. the
#   Likhu-1/2/4 projects across Ramechhap/Okhaldhunga/Solukhumbu).
#   Full capacity was assigned to the first-listed district rather
#   than split, slightly overstating that district.
# - "Nawalparasi" (Gandak, 15 MW) and "Rukum" (Rukum Gad, 5 MW) did
#   not specify East/West in the source. Assigned here to
#   Nawalparasi West and Rukum West based on general geographic
#   knowledge (Gandak barrage sits near Susta/Triveni in the west;
#   Rukum Gad's listed villages are consistent with western Rukum),
#   but this is a judgment call, not a confirmed fact.
# ============================================================

HYDRO_CAPACITY_BY_DISTRICT = {
    "Dolakha": (586.92, 10),
    "Syangja": (153.4, 2),
    "Rasuwa": (269.6, 7),
    "Solukhumbu": (201.8, 6),
    "Ramechhap": (153.83, 5),
    "Taplejung": (116.9, 6),
    "Myagdi": (172.0, 6),
    "Lamjung": (300.3, 15),
    "Tanahu": (69.0, 1),
    "Makwanpur": (128.0, 4),
    "Sindhupalchok": (149.62, 14),
    "Kaski": (145.2, 13),
    "Darchula": (96.5, 5),
    "Bajhang": (75.54, 4),
    "Panchthar": (93.54, 5),
    "Sankhuwasabha": (49.18, 7),
    "Parbat": (66.3, 5),
    "Nawalparasi West": (15.0, 1),
    "Nuwakot": (48.09, 4),
    "Ilam": (110.77, 14),
    "Pyuthan": (12.5, 1),
    "Mustang": (11.2, 1),
    "Bhojpur": (17.7, 3),
    "Khotang": (10.15, 2),
    "Dhading": (8.65, 2),
    "Gorkha": (42.23, 7),
    "Okhaldhunga": (87.5, 3),
    "Dailekh": (8.55, 2),
    "Rukum West": (5.0, 1),
    "Gulmi": (5.0, 1),
    "Lalitpur": (6.36, 2),
    "Doti": (3.33, 1),
    "Sunsari": (3.2, 1),
    "Kavrepalanchok": (2.4, 1),
    "Palpa": (2.4, 1),
    "Baglung": (4.0, 2),
    "Rupandehi": (1.024, 1),
    "Kathmandu": (0.64, 1),
}


# ============================================================
# NAME NORMALIZATION
# Extended with additional spelling variants encountered in the
# Wikipedia source (Terhathum/Tehrathum, Illam/Ilam, Dolkha/Dolakha,
# Makawanpur/Makwanpur, Kavre/Kavrepalanchok, Sindhupalchowk/-chok).
# ============================================================

def normalize_name(name: str) -> str:

    value = str(name).strip().lower()

    replacements = {
        "dhanusa": "dhanusha",
        "kavrepalanchowk": "kavrepalanchok",
        "kavre": "kavrepalanchok",
        "kapilbastu": "kapilvastu",
        "eastern rukum": "rukum east",
        "rukum (east)": "rukum east",
        "western rukum": "rukum west",
        "rukum (west)": "rukum west",
        "nawalpur": "nawalparasi east",
        "nawalparasi (east)": "nawalparasi east",
        "parasi": "nawalparasi west",
        "nawalparasi (west)": "nawalparasi west",
        "terhathum": "tehrathum",
        "illam": "ilam",
        "dolkha": "dolakha",
        "makawanpur": "makwanpur",
        "sindhupalchowk": "sindhupalchok",
    }

    return replacements.get(value, value)


# ============================================================
# APPLY CORRECTION
# ============================================================

def correct_hydropower():

    print("Applying hydropower correction (Wikipedia-sourced)...\n")

    infrastructure = pd.read_csv(INFRASTRUCTURE_FILE)
    crosswalk = pd.read_csv(CROSSWALK_FILE)

    crosswalk["boundary_norm"] = crosswalk["geoboundaries_name"].map(normalize_name)

    hydro_rows = []
    for district_name, (capacity_mw, plant_count) in HYDRO_CAPACITY_BY_DISTRICT.items():
        hydro_rows.append(
            {
                "boundary_norm": normalize_name(district_name),
                "hydropower_capacity_mw_corrected": capacity_mw,
                "hydropower_plant_count_corrected": plant_count,
            }
        )

    hydro_df = pd.DataFrame(hydro_rows)

    hydro_with_id = hydro_df.merge(
        crosswalk[["district_id", "geoboundaries_name", "boundary_norm"]],
        on="boundary_norm",
        how="left",
    )

    unmatched = hydro_with_id[hydro_with_id["district_id"].isna()]
    if len(unmatched) > 0:
        print("WARNING: could not match these hydropower district names:")
        print(unmatched[["boundary_norm"]].to_string(index=False))
        print()

    # Merge onto the full infrastructure table, replacing the old
    # GPPD-based columns.
    merged = infrastructure.drop(
        columns=["hydropower_capacity_mw", "hydropower_plant_count"]
    ).merge(
        hydro_with_id[
            [
                "district_id",
                "hydropower_capacity_mw_corrected",
                "hydropower_plant_count_corrected",
            ]
        ],
        on="district_id",
        how="left",
    )

    merged["hydropower_capacity_mw_corrected"] = merged[
        "hydropower_capacity_mw_corrected"
    ].fillna(0)
    merged["hydropower_plant_count_corrected"] = merged[
        "hydropower_plant_count_corrected"
    ].fillna(0).astype(int)

    merged = merged.rename(
        columns={
            "hydropower_capacity_mw_corrected": "hydropower_capacity_mw",
            "hydropower_plant_count_corrected": "hydropower_plant_count",
        }
    )

    merged = merged.sort_values("district_id")

    merged.to_csv(INFRASTRUCTURE_FILE, index=False)

    print("Updated:", INFRASTRUCTURE_FILE)
    print("\nNew total hydropower capacity (MW):", round(merged["hydropower_capacity_mw"].sum(), 1))
    print("New total hydropower plants:", merged["hydropower_plant_count"].sum())
    print(
        "\n(Reference: Wikipedia's source table states 3,241.584 MW "
        "across 169 operational plants as of 9 March 2026 - this "
        "aggregation should land within ~1% of that.)"
    )
    print("\nTop 10 districts by corrected hydropower capacity:")
    print(
        merged.sort_values("hydropower_capacity_mw", ascending=False)
        .head(10)[["district_name", "hydropower_capacity_mw", "hydropower_plant_count"]]
        .to_string(index=False)
    )


if __name__ == "__main__":
    correct_hydropower()
