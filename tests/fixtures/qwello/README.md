# Qwello fixtures

Responses recorded on 1 December 2026, one GET to each address with the project's
User-Agent and no key:

- https://api.qwello.eu/springspinne/v1/locations_groups?format=PUBLIC_DATA_FORMAT_FULL&country=gbr,
  the full UK dataset given in the guide Qwello sent by email on 1 December 2026
  (`evidence/qwello/2026-12-01-reply-email.md`): 106 sites in Qwello's own JSON format.
- https://tariff-locations-file-production.s3.eu-central-1.amazonaws.com/tariff-view.json,
  the one tariff file read by Qwello's public tariff page, tariff.qwello.eu: 6,412 stations
  across Europe, 106 of them in the UK.

`adapters/qwello.py` reads both. To keep the fixtures short:

- `locations.json` keeps 6 of the 106 sites, chosen to cover single-post and group sites,
  sockets at 32 A and tethered cables at 16 A, EVSEs with both a cable and a socket, all six
  statuses seen on the day (available, charging and four that are not OCPI 2.2.1 values),
  the three UK tariffs (42p, 32.5p and 38p per kWh), a site whose address fields end in
  commas, and London Wall Car Park with ten EVSEs.
- `tariffs.json` keeps the 6 UK stations those sites' EVSEs are named in, plus one station
  in Austria (EUR) and one in Sweden (SEK), which the adapter does not read.
- Every record is exactly as Qwello sent it. Only the content-type header was kept; neither
  response sent a rate limit header.

`manifest.json` tells `python -m pipeline.run --fixtures` how to replay them.

## Source and licence

Contains data from Qwello published under the Public Charge Point Regulations 2023, used in
line with the Open Government Licence v3.0
(https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

- Source: the two addresses above, retrieved 1 December 2026.
- This data belongs to Qwello. It is not covered by this project's Apache-2.0 code licence.
  See `DATA_LICENCES.md` at the repository root.
- The data is a snapshot for testing and will go out of date. Do not use it to find a
  charger.
