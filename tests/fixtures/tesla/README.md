# Tesla fixtures

**Made by hand, not recorded.** These responses were written on 1 December 2026 from Tesla's
signed-in Charging API documentation (see `operators/tesla.yaml`, sources and findings),
before the daily run first read Tesla's feed. Every name, id, address, price and condition
is invented for the tests, and the host `tesla.example` stands for the addresses Tesla's
handshake hands over (the real ones are never written down, D8 in ADR 0025). Replace them
with a trimmed recording once the first run has read Tesla.

What they cover:

- `locations_page1.json`: two locations, named to sort last in the list, with Tesla's documented extra fields `access_type`
  and `evse_count` (not OCPI 2.2.1, ignored), country code US and party ID TSL as in
  Tesla's credentials, one DC site with two EVSEs and one AC site.
- `tariffs_page1.json`: a DC tariff in the shape Tesla sent on 1 December 2026: no VAT
  figure, five time-of-day energy prices every day, then an energy price with no
  conditions that never applies, and a congestion fee (`CONGESTION_TIME`, with
  `min_vehicle_soc` and `min_congestion_threshold`, Tesla's extensions read under the
  owner's `congestion_fees` decision) that is free for its first 5 minutes. Also an AC
  tariff with an energy price only, also with no VAT figure.

`manifest.json` tells `python -m pipeline.run --fixtures` how to replay them; its
`handshake` entry gives the addresses a replay uses in place of the Worker's handout.

## Source and licence

Invented test data in the shape of Tesla's documented OCPI 2.2.1 locations and tariffs.
Tesla's real data is used under the Public Charge Point Regulations 2023, in line with the
Open Government Licence v3.0 (see `DATA_LICENCES.md`).

Attribution for Tesla's real data: Contains data from Tesla published under the Public Charge
Point Regulations 2023, used in line with the Open Government Licence v3.0.
These files are not covered by this project's Apache-2.0 code licence.
