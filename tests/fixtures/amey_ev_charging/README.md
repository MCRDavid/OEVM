# Amey EV Charging fixtures

Responses downloaded on 20 December 2026 from the Fuuse open data addresses that Amey's open
data access page (https://evc.amey.co.uk/open-data-access) links for each council area, one
request each, 31 seconds apart, with this project's client
(`python -m pipeline.run --live amey_ev_charging --max-pages 1 --save-raw raw`):

| Area | Location file | Tariff file |
|---|---|---|
| Trafford | `locations_page1.json` (6 of 47 locations) | `tariffs_page1.json` (2 tariffs) |
| Manchester | `locations_page2.json` (5 of 48 locations) | `tariffs_page2.json` (2 tariffs) |
| Walsall | `locations_page3.json` (all 6 locations) | `tariffs_page3.json` (1 tariff) |

Each address is `https://api.fuuse.io/opendata/<area id>/location` or `.../tariff`; the area
ids are in `operators/amey_ev_charging.yaml`. Each file is one OCPI 2.2.1 response with
X-Total-Count and X-Limit headers.

Trimming: the Trafford and Manchester location files were cut to a handful of records chosen
to cover the feed's variety: 5 kW, 7 kW and 22 kW three-phase connectors; available,
charging, out of order and inoperative EVSEs; locations with and without the optional
`state` field; connectors that name no tariff (Taylors Road, Hermitage Road); and the one
location that names the all-zero "AmeyEV Training Free Tariff" (Pinewood Road). The Walsall
files and every tariff file are small, so they were not trimmed. Every record is exactly as
sent; only X-Total-Count was changed to match the trimmed count, and only the content-type,
X-Total-Count and X-Limit headers were kept.

`manifest.json` tells `python -m pipeline.run --fixtures` how to replay them.

## Source and licence

Contains data from Amey EV Charging published under the Public Charge Point Regulations
2023, used in line with the Open Government Licence v3.0
(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- Source: the six addresses above, linked from https://evc.amey.co.uk/open-data-access,
  retrieved 20 December 2026.
- This data belongs to Amey. It is not covered by this project's Apache-2.0 code licence.
  See `DATA_LICENCES.md` at the repository root.
- The data is a snapshot for testing and will go out of date. Do not use it to find a
  charger.
