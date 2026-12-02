# 0037: An operator's own sites in place of another feed's older records of them

Date: 2026-12-02. Status: accepted.

EZO's feed, switched on on 2 December 2026 (PR #186), has 214 locations, in Aberdeen City,
Aberdeenshire, Highland, Moray and Northern Ireland. The four Scottish councils' charge points
were on ChargePlace Scotland, and EZO's migration page (read 1 December 2026) says their move to
EZO's network is complete. ChargePlace Scotland's feed still lists them, under its own party,
GB CPS, with its own ids: 151 of EZO's locations were within 100 metres of one of them on
1 December 2026, most at the same coordinates, and ChargePlace Scotland's feed reported 540 of
the 546 EVSEs there as UNKNOWN, most last updated months before, with older prices. On the map
each of these sites would show twice, once with EZO's current prices and statuses and once with
ChargePlace Scotland's older ones.

ADR 0027 leaves off copies that a feed sends under the network's own codes. That does not fit
here: ChargePlace Scotland's records are under its own codes, the same as its other 1,300 or so
locations, so nothing in the records says which are EZO's. On 1 December 2026 the repository
owner decided that ChargePlace Scotland's older records of EZO's sites are left off while EZO's
own records of them are on the map.

## Decisions

- **Opt-in per operator, by the owner only.** `own_sites_over_old_records` in the operator file
  of the network whose own records are shown (here `operators/ezo.yaml`) records the date, the
  basis, the evidence, the operator whose feed carries the older records, the date the pairs
  were checked and the pairs themselves. It needs the network's own `ocpi_country_code` and
  `ocpi_party_id`, cannot name the network itself, and the registry checks the named operator
  exists. Without it both feeds are shown as published.
- **Pairs of exact ids, matched once by hand.** Each pair names one location in the other feed
  and the network's own location at the same place, both by their exact OCPI location ids. The
  pipeline never compares coordinates or names. The pairs were found once, on 2 December 2026,
  from the map files and EZO's recording: every ChargePlace Scotland location within 250 metres
  of an EZO location, kept only where the two names name the same place (for example "Tulloch
  Park Car Park, Forres" and "Tulloch Car Park") or the two points are a few metres apart. Nine
  nearby ChargePlace Scotland locations with other names (hotels, a railway station, other
  streets) were not paired and stay on the map. 168 ChargePlace Scotland locations are paired
  with 159 of EZO's: at a few places ChargePlace Scotland had two records.
- **Only while the network's own location is on the map.** An older record is left off only
  while the EZO location it is paired with is on the map, from this run or from EZO's last good
  copy (ADR 0018). When that location is not on the map, the older record is shown, so the site
  does not vanish.
- **Nothing is changed.** Neither feed's records are altered. The older records' map points and
  detail files are simply not written.
- **Visible.** As for copies (ADR 0027), the manifest counts the locations left off per feed
  (`replaced`, `replaced_ids` and `replaced_by`), the run report says how many, the feed health
  page lists them with their ids under "Shown from the network's own feed", and the transparency
  page shows the decision in the network's row. Each operator file records it as a dated
  finding.

## Consequences

- EZO's sites in the north of Scotland appear once, from EZO's own feed, with its prices,
  statuses and attribution.
- A new older record, or a new EZO location at a place ChargePlace Scotland still lists, is not
  paired until the pairs are checked again; until then both are shown, as without a decision.
  ChargePlace Scotland's contract ends in December 2026, so its records of moved sites are
  expected to go.
- Other moves away from ChargePlace Scotland, or between other networks, can be handled the same
  way, each by its own recorded decision and its own checked pairs.
