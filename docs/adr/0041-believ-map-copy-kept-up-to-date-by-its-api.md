# 0041: Believ: one copy read from its public map, then kept up to date through its API

Date: 2026-12-21. Status: accepted.

Believ's open data API (https://api.believ.com/) answers one charger at a time, by the label
printed on the charger, at 100 calls in 24 hours, so this project's gap for it is 865
seconds (ADR 0003). It cannot list chargers: on 20 December 2026 every other route tried on
it answered that the route could not be found
(/mnt/project-files/operators/believ-routes-2026-12-20/api-probes.md, outside the
repository). Believ's public map (https://charge.believ.com/map) is built on an interface
that lists all of its 980 or so sites, every charger's label, connectors, power and price
per kWh, with no key and no terms of its own, so ADR 0040 lets it be read. ADR 0040 also
says to prefer the documented route, and on 20 December 2026 the owner preferred Believ's
documented API to reading the live map.

The API alone would take three to four weeks to read every charger once, and only if each
charger's label were already known. On 21 December 2026 the owner decided: "Could we do a
one off Believ live map read, and then from that, keep it updated with the official api
moving forward?"

## Decisions

- **One read of the map, started by hand.** The workflow "Read Believ's map"
  (.github/workflows/believ-map-read.yml, pipeline/believ_map.py) reads every site, every
  site's chargers and every connector's tariff from the map's own interface: about 4,200
  requests, one at a time, at least 2 seconds apart (the map states no limit), with the
  project User-Agent and no key. The interface's action names are read from the map page's
  own scripts each time, so a rebuilt page still works; anything unexpected stops the read
  and nothing is written.
- **Kept exactly as read.** The answers go in read_copies/believ/, gzipped, with a README
  giving each file's SHA-256, the counts and the run log. The operator file records the copy
  in `map_copy` (schema/operator.py): when the owner decided, the map's address, the folder,
  when the read finished and the gap used. A copy may be added only where that decision is
  recorded; never add one yourself.
- **Read without asking Believ.** The daily run reads the copy from the repository
  (adapters/believ.py) and makes no request to Believ. Its records carry the time the read
  finished, never the time of the run, so the map and the feed health page date them as
  read, and the run log says they come from a copy of Believ's map.
- **Statuses are unknown.** A status read once says nothing about now, so every charger
  from the copy shows its status as unknown. The hourly status refresh does not read Believ.
- **Kept up to date through the API.** In a later change, a small hourly job reads Believ's
  chargers through the API, oldest first: one token and three chargers an hour, 865 seconds
  apart, counting the token call against the 100 a day, so about 72 chargers a day. The job
  keeps the time of its last request between runs, so the gap holds across runs. The API is
  Believ's documented open data, but it gives less than the map for some fields: on
  23 October 2026 it gave a fast charger one flat price per kWh with its VAT rate, where the
  map gives fast chargers a day and a night price (evidence/believ/2026-10-23-api-check.md). How each answer is combined
  with the copy is added to this record, with the owner's decision, when the job is built.
- **New sites from a weekly look at the map's list.** In the same later change, once a week
  the map's site list alone is read again (two requests), and for each new site its
  chargers' labels (one request a site), so that the API can read them. Sites no longer on
  the list leave the map. Nothing else on the map is read again.
- **No second full read without the owner.** If the copy goes stale because the API stops
  answering, the thread asks the owner before reading the whole map again.
- **Other decisions stay with the owner.** The map gives no OCPI publish flag and does not
  say whether its prices include VAT. Believ's sites are shown only once the owner's
  decisions are recorded in `missing_publish_flag` and in the operator file's VAT settings
  (ADR 0003), as for every other operator.
- **If Believ objects.** A refusal, a block or new terms written for the map or its data
  stop any further read of the map; the thread records a dated finding and asks the owner
  whether the copy stays (ADR 0040).

## Consequences

- Believ's sites and chargers can be on the map within days, not weeks, and stay current
  through the documented API at the rate Believ publishes.
- Until the API job has been round every charger once (three to four weeks), some chargers
  show what the map said on the day of the read, dated as such.
- The copy holds only what the map showed: addresses, coordinates, connectors, power and
  prices. Fields that only the API gives arrive as the API reads each charger.
- The data is used in line with the Open Government Licence v3.0 and attributed like every
  other operator's (ADR 0002, ADR 0040), with a row in DATA_LICENCES.md.
