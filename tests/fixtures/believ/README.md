# Believ map fixtures

Trimmed answers from Believ's public map, https://charge.believ.com/map, read on 20 and 21
December 2026 (ADR 0041), for tests/test_believ.py:

- `sites.txt`: the getLocations action's answer, cut to three sites (Havelock Terrace, 22 kW
  AC; Lawnswood Crematorium Car Park, 10.35 kW AC; Plumbers Row, 240 kW CCS). Each site's
  distance from the point the read was centred on is blanked, as it is not used.
- `stations/<site id>.json`: each site's chargers, as read.
- `tariffs/<connector id>.txt`: the getConnectorTariff action's answer for one connector of
  each site, as read. The tests answer "no tariff" for the other connectors.
- `map.html`, `layout.js`, `chunk-9984.js`: the lines of the page and its scripts that name
  the two actions, cut from the real page and scripts.
