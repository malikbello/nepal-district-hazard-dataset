# Source pipeline

These are the scripts that downloaded and prepared the source layers: district crosswalk (01), terrain (02), hydrology (03), population (04), infrastructure and hydropower (05, 05b), roads and bridges (06), NASA POWER climate (07) and BIPAD incidents (08). They write intermediate files into a `raw/` folder.

Three steps are superseded by `../build_release.py`:

- `02_terrain_enrichment.py` computes slope with the cell size in degrees, which saturates slope near 90 degrees. `build_release.py` recomputes slope in metres.
- `07_climate_rainfall_enrichment.py` and the original anomaly column used a single flat mean. `build_release.py` recomputes the anomaly against a seasonal 1991-2020 normal.
- `08_disaster_events_bipad.py` converts incident dates to UTC, which moves each date back one day, and keeps duplicate incident ids. `build_release.py` fixes both.

Run `build_release.py` on the output of these scripts to get the released tables.
