# 0036: Tariffs that list several prices with no conditions

Date: 2026-12-01. Status: accepted.

Connected Kerb's API (read 1 December 2026) has no field for a tariff's type or for the
conditions (restrictions) of its elements. 46 of its 125 tariffs list two to six elements
that give different prices per kWh, for example 59p, 59p, 69p and 69p including VAT, and
7,677 of its 9,882 connectors name at least one of them. OCPI 2.2.1 reads elements in
order and uses the first whose conditions hold, so after an element with no conditions the
rest never apply. Read that way the map would show only the first price, which may not be
the one in force: the conditions that say when each price applies are lost before the data
reaches this project.

On 1 December 2026 the repository owner chose, on a decision card, to show every price
such a tariff lists as a range, saying the feed does not give when each applies, rather than
"Price unknown" or the first price only.

## Decisions

- **Opt-in per operator, by the owner only.** `untimed_price_elements` in the operator file
  records the date, the basis and evidence. Without it, tariffs are read as OCPI 2.2.1
  reads them.
- **Only tariffs that fit exactly.** The converter marks a tariff `untimed_elements` only
  when it has two or more elements, none with any condition, that give different prices.
  A tariff whose elements give the same prices, or any element with a condition, is read
  as before. The tariff model rejects the mark on any other tariff.
- **Every price may apply.** pipeline/pricing.py reads every element of a marked tariff as
  a price that may apply: the text gives the lowest to the highest, such as "59p to 69p per
  kWh including VAT", and the site details say "Price depends on conditions the feed does
  not give."
- **Labels say "from".** The map label gives the lowest price marked "from" (ADR 0026), and
  a marked tariff has no prices by time of the week, so the "Prices at" picker does not give
  it a price at a chosen time.
- **The data is not changed.** The tariff is published unchanged in the location's detail
  file, with `untimed_elements` true. Nothing is taken from another source.
- **Visible.** The transparency page shows the decision, and the operator file records the
  finding and how it is handled.

## Consequences

- Connected Kerb's connectors that name such tariffs show a range and a "from" label, which
  is less exact than a single price but does not state a price that may not apply.
- If Connected Kerb publishes its elements' conditions, its tariffs stop being marked and
  are read as OCPI 2.2.1 reads them, with prices by time where those apply.
