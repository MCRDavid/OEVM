# Osprey Charging fixtures

Response downloaded from Osprey Charging's open data API on 1 December 2026, in one request
with the username and password Osprey gave by email that day, from a one-off recording run
on a branch (GitHub Actions run 46638075210):

- https://apigw.ospreycharging.co.uk/portal/backend/opendata/ocpi221 (410 locations and
  1 tariff)

The response is an object holding two lists, `{"tariffs": [...], "locations": [...]}`, with
no OCPI response object, and the tariff gives camelCase field names (`priceComponents`,
`stepSize`, `lastUpdated`). It sends no paging headers. To keep the fixture short:

- `data.json` keeps 3 of the 410 locations, chosen to cover the statuses AVAILABLE,
  CHARGING and OUTOFORDER, AC three phase and DC (CCS and CHAdeMO), regular opening hours
  (most locations are open around the clock), and locations with and without
  `facilities`. Their names sort after every other fixture location's, so the map's list,
  which shows the first 200 by name, still shows the ones the browser tests open.
- It keeps the one tariff, which every connector names.
- Every record is exactly as Osprey sent it. Only the content-type header was kept. The
  username and password are not in the response; the request is replayed without them.

`manifest.json` tells `python -m pipeline.run --fixtures` how to replay it.

## Source and licence

Contains data from Osprey Charging published under the Public Charge Point Regulations
2023, used in line with the Open Government Licence v3.0
(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- Source: https://apigw.ospreycharging.co.uk/portal/backend/opendata/ocpi221, retrieved
  1 December 2026.
- This data belongs to Osprey Charging. It is not covered by this project's Apache-2.0 code
  licence. See `DATA_LICENCES.md` at the repository root.
- The data is a snapshot for testing and will go out of date. Do not use it to find a
  charger.
