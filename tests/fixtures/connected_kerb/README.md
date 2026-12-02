# Connected Kerb fixtures

Responses recorded from Connected Kerb's CPMS Public API on 1 December 2026, run once in
GitHub Actions with the token from the `CONNECTED_KERB_TOKEN` secret, sent in the
`Authorization` header. The addresses come from Connected Kerb's API documentation,
https://api.cpms.connectedkerb.co.uk/api-docs, which its reply of 1 December 2026 pointed to:

- https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/charging-pools?limit=1000&page=1 (2,623
  charging pools in 3 pages of 1000)
- https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/tariffs?limit=1000&page=1 (125 tariffs in
  one page)

To keep the fixtures short:

- `pools_page1.json` keeps 8 of the 2,623 pools, from the first page and others, in the
  order the feed sent them. They cover single-phase and three-phase AC sockets, DC cables at
  125 A and 150 A, the EVSE statuses AVAILABLE, CHARGING, INOPERATIVE, OUTOFORDER, PLANNED,
  REMOVED and UNKNOWN, REMOVED EVSEs with no `evse_id` and no connectors, a status schedule,
  directions as one DisplayText object, single-phase connectors at 400 V, connectors naming
  one tariff or three, a pool with no EVSEs and one archived pool with `publish` false. Every
  kept name sorts after the browser tests' "WCCC Edgbaston - Location 1", so the map list's
  first 200 names are unchanged.
- `tariffs_page1.json` keeps the 7 tariffs those pools name, including ones that list
  several prices with no conditions.
- In each `pagination` object, `totalCount` is the kept count, `totalPages` is 1 and `next`
  is null, so each module is one page, as only `X-Total-Count` may change in other
  fixtures. Every record is exactly as Connected Kerb sent it.

Only the content-type and rate limit headers were kept; the token is never in a response.
`manifest.json` tells `python -m pipeline.run --fixtures` how to replay them.

## Source and licence

Contains data from Connected Kerb published under the Public Charge Point Regulations 2023,
used in line with the Open Government Licence v3.0
(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- Source: https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/charging-pools and
  https://api.cpms.connectedkerb.co.uk/api/2.2.1/v1/tariffs, retrieved 1 December 2026.
- This data belongs to Connected Kerb. It is not covered by this project's Apache-2.0 code
  licence. See `DATA_LICENCES.md` at the repository root.
- The data is a snapshot for testing and will go out of date. Do not use it to find a
  charger.
