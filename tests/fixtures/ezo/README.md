# EZO fixtures

Responses recorded from Eco-Movement's PCPR API (OCPI 2.2.1), which serves EZO's data under the
Public Charge Point Regulations 2023, on 1 December 2026. They were recorded once in GitHub Actions
with the token from the `EZO_TOKEN` secret:

- https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/?limit=1000 (214 locations, one page)
- https://open-chargepoints.com/api/ocpi/cpo/2.2.1/tariffs/?limit=1000 (3 tariffs in one page)
- https://open-chargepoints.com/api/statuses/ (214 locations in one response, no paging)

To keep the fixtures short:

- `locations_page1.json` keeps 5 of the 214 locations, chosen to cover a Lidl store in Northern
  Ireland with an EVSE out of order, a site in Portree with PLANNED EVSEs and DC and AC charge
  points, a site in Aberdeen also listed in ChargePlace Scotland's feed with an EVSE charging, a
  site whose connectors name no tariff, and a site with AC connectors that give 400 V.
- `tariffs_page1.json` keeps all 3 tariffs, which those locations' connectors name.
- `statuses_page1.json` keeps the 5 locations that `locations_page1.json` keeps.
- `X-Total-Count` was changed to match the kept counts, and the `Link` header's offset to the
  kept count. Every response recorded that day linked to a next page past the last record, which
  the adapter does not follow (see `adapters/eco_movement.py`). Every record is exactly as
  Eco-Movement sent it.

Only the content-type, link, x-total-count and x-limit headers were kept; the token is never in a
response. `manifest.json` tells `python -m pipeline.run --fixtures` how to replay them. A status
refresh reads the statuses endpoint alone (`adapters/eco_movement.py`, `fetch_statuses`).

## Source and licence

Contains data from EZO published under the Public Charge Point Regulations 2023, used in line with
the Open Government Licence v3.0
(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- Source: https://open-chargepoints.com/api/ocpi/cpo/2.2.1/locations/,
  https://open-chargepoints.com/api/ocpi/cpo/2.2.1/tariffs/ and
  https://open-chargepoints.com/api/statuses/, retrieved 1 December 2026.
- This data belongs to EZO. It is not covered by this project's Apache-2.0 code licence. See
  `DATA_LICENCES.md` at the repository root.
- The data is a snapshot for testing and will go out of date. Do not use it to find a charger.
