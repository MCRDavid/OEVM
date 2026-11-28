# 0026: Price labels on the map

Date: 2026-10-17, VAT added 2026-10-22, the price for now added 2026-11-28. Status: proposed.

The owner asked for the price of each charger to be shown above its point on the map, so
people can see the cheapest place to charge nearby without opening every charger: the
cheapest price the visitor can use there, through the charging plans they ticked, or
otherwise through a free app or paying at the charger by contactless card.

## Decisions

- **One label per point: the lowest price per kWh the visitor can pay there.** It is the
  lowest of each connector's label and the fixed price of a plan the visitor ticked
  (`site/assets/js/labels.js`). Only the price per kWh is compared, as in a site's
  details (ADR 0016): fees per session or for staying longer are left out, and the key
  and the details say so.
- **Every tariff a connector lists counts.** The price shown for a connector prefers its
  pay-at-the-charger tariffs (`pipeline/tariffs.py`), but the label uses the lowest price
  among all of them, because the operator's own app or account is free to use and is
  often cheaper (GeniePoint: 82.8p with its app, 92.4p by contactless, 17 October 2026).
  OCPI 2.2.1 cannot say whether a tariff needs a paid subscription, so a feed tariff is
  taken as open to anyone, as the details already list it. Tariffs from a related
  operator's feed count only where ADR 0020 already matched them by exact id. A tariff
  outside its own start and end dates when it was fetched does not count.
- **"Free" only for a connector confirmed free.** A label says "Free" only when the
  connector's price state is free_confirmed. "0p" is never shown, because it reads as
  free. A tariff that charges nothing per kWh at all (only by time or per session) is
  left out, because it is not priced per kWh. When a connector that is not confirmed free
  lists a free tariff, or one that is free per kWh only at some times, it has no label:
  its lowest price per kWh is 0p, which a label could not say. Tariffs the owner named in
  zero_price_tariffs (ADR 0022) are left out. A connector whose price is unknown (drawn
  with "?") has no label, even if another of its tariffs can be read.
- **The lowest figure, with its VAT basis.** Labels use the same prices as the details,
  so where the owner has recorded vat_not_stated for an operator (char.gy and Clenergy
  EV since 22 October 2026, ADR 0003), VAT at 20% is already added and the label is a
  price including VAT: char.gy's weekday night price is "from 39p", which is what its
  own page gives, not the feed's 32.5p. A price whose VAT is not stated and that no
  decision covers is marked "excl. VAT", and the details add that it may be higher. The
  lowest figure wins whether or not its VAT is stated, because a higher price including
  VAT could be the dearer one: 30p plus any VAT is still less than 60p. Prices are
  compared to the tenth of a penny the label shows. On a tie, a price including VAT
  comes first, then a price that applies all the time. A price that applies only in
  some cases (the tariff charges more per kWh, or not per kWh, at other times, speeds
  or amounts of energy) is marked "from".
- **Plans count only once ticked.** A plan from `providers/` counts at a location only
  when the visitor ticked it under "Your charging plans", its provider publishes a fixed
  price including VAT, and it names the location's network. Plans nobody ticked are left
  out because many are limited (taxi drivers only, off-peak hours, one council area).
  Discounts are never turned into prices (ADR 0016). A plan whose price applies only at
  some times (`only_at_some_times` in its provider file, such as off-peak plans) is
  marked "from". A plan is compared like any other price including VAT; on a full tie
  the operator's own price is kept, as it needs no plan. A label from a plan is drawn in
  amber with a thicker edge, so it is not told apart by colour alone, and the list and
  details say "with your plan".
- **Labels follow the filters.** Only connectors that match the power, connector, price
  and status filters count, so a rapid charger is never labelled with a slow connector's
  price. No label shows a price above the "Maximum price per kWh" filter; a price whose
  VAT is not stated and not added is held to it as published, since VAT could only raise
  it. The line
  in a site's details ("Cheapest here") says which tariff gives the price, and how it is
  paid for, only where every listed tariff giving that price agrees, and follows filter
  changes while the details are open.
- **Wording stays in the pipeline.** Each kind of connector in `data/locations.geojson`
  carries `low` (the lowest price per kWh, in pence), `lvat`, `lvar` and `lt`, the label
  worded by `pipeline/pricing.py` (`map_label`); plans in `data/plans.json` carry `label`
  (`plan_label`). The browser only picks one. The map file grows by about 17%
  before compression (7% gzipped, measured on the fixtures).
- **Readable at a glance.** Labels appear at any zoom on every point that is not grouped
  into a numbered circle, as the owner asked on 22 October 2026 (until then they appeared
  only from zoom 11, about a town, which meant zooming in far). Where labels would
  overlap, the lowest figures are placed first and the others left out (the key says
  "lowest figures", as a price whose VAT is not stated may be higher); a label never
  covers a numbered circle's count, and the letters in the points are drawn over the
  labels. Grouped points (numbered circles) have no label. Pressing a label opens its own
  charger, even where it lies over a neighbouring point, except on that point's letter.
  The text of a point out of service keeps full contrast; only its box fades. The list
  shows the same label
  for each charger, so the information does not depend on seeing the map. Where a
  browser hands back made-up pixels from a canvas (Tor Browser, for example), labels are
  drawn with a halo instead of a box, amber for a plan.
- **Files kept from before this change.** A kept copy of an operator's files (up to 7
  days, when its fetch fails) written before this change has no labels until the
  operator's next good fetch. No published plan names a network yet, so no plan label
  can show at such a site meanwhile.

## Needs testing

- Whether any operator's feed lists a tariff that needs a paid subscription (OCPI 2.2.1
  has no field for it). If one does, the label could show a price that needs one.
- The "Maximum price per kWh" filter still hides chargers by their highest
  pay-at-the-charger price, so a charger can be hidden by it while its label, from the
  operator's app, is under the limit.
- No tariff in the feeds sampled on 17 October 2026 (Glasgow and Leeds) gave a start or
  end date, or a price per kWh that is 0p at some times, so those rules have only been
  tested with made-up tariffs.

## Amended 15 November 2026: a shorter details screen

ADR 0033 changes how the details screen words and lays out some of what this record
decided. The data and the facts shown are unchanged; see ADR 0033, "Amendments to earlier
decisions".

## Amended 15 November 2026: the visitor's own rates

ADR 0035 adds a third source for a label: the rate the visitor typed in under "Your own
rates" for a network's AC or DC chargers. It is drawn like a ticked plan's price and said
to be the visitor's own; on a full tie the operator's own price is kept, then a plan's.

## Amended 28 November 2026: plans for some chargers

A ticked plan whose price is for some of a network's chargers only, and that names those
chargers' tariffs (`charger_tariffs`, ADR 0016 as amended on 28 November 2026), counts
for a label at the connectors that list one of those tariffs, and nowhere else. The map
file names it on those connectors (`cons[].plans`). Lidl Plus gives 59p at Lidl's rapid
machines and 40p at its fast chargers.

## Amended 28 November 2026: the price for now, or a time picked

The owner asked whether labels could follow prices that change through the day or at
weekends, and chose "Now, plus a time picker" on 28 November 2026.

- **A connector whose lowest price changes only with the time of day or the day of the
  week gets its prices through the week.** `pipeline/pricing.py` (`week_prices`) reads
  each tariff's price per kWh at each minute of the week in UK time, Monday 00:00 being
  0, with VAT as `energy_range` reads it. At each minute the first element that applies
  and gives a price per kWh is used, as OCPI 2.2.1 says; a start time is included and an
  end time is not, an end before the start runs past midnight, and an end of 00:00 ends
  with its own day. A minimum of zero (such as `min_duration: 0`) is no condition.
  `pipeline/tariffs.py` (`week_bands`) picks the lowest of a connector's tariffs at each
  time as `lowest_energy` does, and the highest of its pay at the charger tariffs,
  including VAT, for the maximum price filter.
- **No week, so the label keeps "from", when a price per kWh depends on anything else**:
  the length of the session, the energy, the speed or current, a date still to come, a
  time past midnight on some days only (OCPI 2.2.1 does not settle which day it belongs
  to), a start equal to its end, or an element with another price that is never the first
  to apply (seen in one Pod tariff on 28 November 2026: a peak listed after a day rate
  that covers it, so which price the operator means then is unclear). None either when
  `lowest_energy` gives no label, or when nothing changes through the week.
- **The map file holds each week once.** A connector names its week by `sch`, the start
  of a hash of its bands, and `data/locations.geojson` holds `schedules`: bands of
  `[start, low, lvat, lt, high]`, with the label `lt` worded by `pipeline/pricing.py`. A
  minute no tariff covers gives a band with no price, and the connector's own label is
  shown then. A kept copy (ADR 0018) keeps the weeks its connectors name.
- **The page uses the price for now, in UK time, and moves on when a band changes**
  (`site/assets/js/times.js`): labels, the list, "Cheapest here" and the maximum price
  filter read each connector as it is priced then, a ticked plan or the visitor's own rate
  is compared with that price, and a card's percentage off is taken off it. A timer moves
  the prices on at the next change (checked at least every 30 minutes) and when the page
  comes back into view. The list and the details say "now", and the details say when the
  price next changes, such as "until 07:00".
- **"Prices at" in Filters picks a day and a time instead.** It is kept in the address
  (`at=sat-1830`) and counted as a filter, so a link can share it, but never saved with
  "Remember my settings", so a later visit starts at now. The list and details then say
  the time picked.

### Needs testing

- Some feeds end their times at 23:59 or 06:59 rather than 00:00 or 07:00 (ubitricity,
  ChargePoint and RAW on 28 November 2026), which leaves one minute a day that no element
  covers. Read as OCPI 2.2.1 says, the label is the connector's own "from" price for that
  minute. Reading such ends as the next whole minute would need the owner's decision.
- Times are read in UK time (Europe/London) for every location, as every mapped location
  is in the UK (ADR 0017); no feed's `time_zone` is read.
- Prices that change on dates (`start_date`, `end_date`) and tariffs that start or end on
  a date (`start_date_time`, `end_date_time`) are read as on the day of the daily fetch,
  as before; a week is the week as published that day.
