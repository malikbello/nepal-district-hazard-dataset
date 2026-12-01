# Licences and attributions

The code in this repository is MIT licensed (see `LICENSE`). The data files carry the licences below, because each layer comes from a different source.

| File | Licence | Required credit |
|---|---|---|
| `climate_hazard_daily.parquet`, `.csv.gz` | CC BY 4.0 | NASA POWER project. Derived columns (normal, anomaly, flags, rolling totals) are the author's, CC BY 4.0 |
| `district_exposure.csv` | CC BY 4.0, with the HydroSHEDS notice below | Nepal National Statistics Office (census); HydroSHEDS; the author's computed measures |
| `hazard_incidents.csv`, `district_hazard_history.csv` | CC BY 4.0 for the author's processing (district assignment, de-duplication, date correction, aggregation). The incident records come from BIPAD, which states no licence | BIPAD Portal, Government of Nepal, bipadportal.gov.np, accessed 5 to 6 Sep 2026 |
| `district_infrastructure.csv` | ODbL 1.0 (OpenStreetMap columns; share-alike) | Contains information from OpenStreetMap, made available under the Open Database License (ODbL). Hydropower columns derive from Wikipedia (CC BY-SA 4.0) |
| `nepal_districts.geojson` | MIT | Acesmndr/nepal-geojson, github.com/Acesmndr/nepal-geojson |
| `data_dictionary.csv`, documentation | CC BY 4.0 | Malik Pelumi Bello |

## NASA POWER

NASA POWER data are open and free to use. NASA asks for citation of the POWER project. Source: https://power.larc.nasa.gov/docs/referencing/

## BIPAD

The BIPAD Portal (https://bipadportal.gov.np) publishes disaster incident records through a public API. On 1 Dec 2026 neither the portal nor its API root stated a licence, terms of use or an attribution requirement. The records come from the Nepal Police reporting system and the National Emergency Operation Centre. This release credits BIPAD as the source, leaves out free-text incident titles and rounds coordinates to about 110 m. If the Government of Nepal or the National Disaster Risk Reduction and Management Authority asks for changes or removal, the author will act on the request. Contact details are on the Zenodo record and the GitHub repository.

## HydroSHEDS

`district_exposure.csv` contains values computed from HydroSHEDS v1 data (elevation, slope, flow accumulation). The HydroSHEDS rasters themselves are not distributed. The licence requires this notice with any derived product:

> This product (Nepal District Hazard Dataset) incorporates data from the HydroSHEDS version 1 database which is (c) World Wildlife Fund, Inc. (2006-2022) and has been used herein under license. WWF has not evaluated the data as altered and incorporated within the Nepal District Hazard Dataset, and therefore gives no warranty regarding its accuracy, completeness, currency or suitability for any particular purpose. Portions of the HydroSHEDS v1 database incorporate data which are the intellectual property rights of (c) USGS (2006-2008), NASA (2000-2005), ESRI (1992-1998), CIAT (2004-2006), UNEP-WCMC (1993), WWF (2004), Commonwealth of Australia (2007), and Her Royal Majesty and the British Crown and are used under license. The HydroSHEDS v1 database and more information are available at https://www.hydrosheds.org.

Citation: Lehner, B., Verdin, K., Jarvis, A. (2008). New global hydrography derived from spaceborne elevation data. Eos, Transactions, AGU, 89(10), 93-94.

Anyone who receives this dataset receives it as an end user. Do not extract and redistribute the HydroSHEDS source data from it.

## OpenStreetMap

`district_infrastructure.csv` contains information from OpenStreetMap, (c) OpenStreetMap contributors, available under the Open Database License: https://www.openstreetmap.org/copyright. If you adapt this file, you may distribute the result only under the same licence.

## Wikipedia

Hydropower capacity and plant counts were transcribed from the Wikipedia article "List of power stations in Nepal" (operational plants as of 9 Mar 2026), text available under CC BY-SA 4.0. https://en.wikipedia.org/wiki/List_of_power_stations_in_Nepal

## Census

District population comes from the Nepal National Statistics Office 2021 census table "Total Population by Districts, NPHC 2021" (Table 1a). The statistics office portal was unavailable when the data was built, and its reuse terms were not retrieved. The values are published facts with a source credit.

## Boundaries

`nepal_districts.geojson` is the 77-district lightweight boundary file from Acesmndr/nepal-geojson, MIT licence, Copyright (c) Acesmndr. It is simplified and unsuitable for measurement at fine scale.
