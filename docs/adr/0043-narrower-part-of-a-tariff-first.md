# 0043: The narrower part of a tariff first, where the feed's order changes

Date: 2026-12-28. Status: accepted.

OCPI 2.2.1 lists a tariff's parts (elements) in order and uses the first whose conditions
hold. Nine networks, all sent through Eco-Movement's platform, sent some tariffs with the
same parts in a different order from one daily fetch to the next between 19 and 27 December
2026, with the same last updated time: Allego, ChargePoint, ESB ecars, ESB Energy, EZO, Pod,
RAW Charging, Shell Recharge and ubitricity (its own feed, now switched off). No network on
another platform did.

Where the parts overlap, the order decides the price. In the fetch of 27 December a part that
applies all day, or for longer, came before a narrower one with another price at 12,694
locations:

| Network | Locations | Shown on 27 December | The narrower part |
|---|---|---|---|
| Shell Recharge | 10,831 | "from 45p" at every time of day | 67p from 16:00 to 19:59 |
| Shell Recharge | 1,437 | 39p at all times | 55p from 07:00 to 23:59 |
| Shell Recharge | 203 | 44p to 45p | 56p by day, 67p from 16:00 to 19:59 |
| ESB Energy | 39 | 41p at all times | 68p from 07:00 to 20:59 |
| ChargePoint | 2 | 42p excluding VAT at all times | 45p on weekdays from 06:00 to 18:00 |
| RAW Charging, Allego, ChargePoint | 128, 37, 12 | no parking fee | a fee after 45 minutes or more |

The other five locations use a Shell Recharge tariff of the same shape as the first row.

On 28 December 2026 the repository owner chose, on a decision card, to use the narrower part
first, rather than show a range or leave the order as sent.

## What the networks say

- ubitricity's price page, read on 28 December 2026, gives the same three prices as the first
  row, by time: the highest from 16:00 to 20:00, the lowest from midnight to 07:00.
- The feed's own description of each RAW Charging and ChargePoint tariff with such a parking
  fee, and of Allego's, says parking is charged after a number of minutes, in whichever order
  the parts come.
- The description of ChargePoint's tariff above gives the weekday price by its times.
- ESB Energy names its tariff a night tariff, and its price page gives 68p for fast charging.
- No page was found for the 39p and 55p tariff. It is read the same way because it comes from
  the same feed and has the same shape (inferred).

Wherever parts overlap in a feed on another platform (Tesla, ChargePlace Scotland, Evolt),
the narrower one is already listed first.

## Decisions

- **Opt-in per operator, by the owner only.** `narrower_elements_first` in the operator file
  records the date, the basis and evidence. Without it, tariffs are read in the order sent.
  It is recorded for the eight networks above that are switched on, not for others.
- **Narrower means inside the other.** One part is narrower than another when every case it
  covers (time of the week, length of the session, energy, power, current, dates) is also
  covered by the other, and not the reverse (schema/overlaps.py).
- **Only when that settles it.** The converter marks a tariff `narrower_first` only when two
  parts can apply at the same time and the narrower one always decides. Any other overlap at
  different prices is read in the order sent and noted in the run log. None was found in the
  nine fetches, or in that of 28 December.
- **The same words every day.** For a marked tariff, parts that change nothing are left out
  of the text, and its order comes from the parts themselves. Prices by time are laid out
  like opening hours even when a feed leaves out the minute between 06:59 and 07:00, because
  overlapping times in one sentence contradict each other. A fee that stops says when.
- **No line for a stray minute** (added 29 December 2026). A time that ends at 23:59 or 06:59
  can leave one minute at another price, such as "23:59 to midnight: 39p". Prices laid out like
  opening hours give that minute no line when its price is on another line. This changes the
  layout only: the price, the map label and the lowest and highest price stay as they were. A
  minute whose price is on no other line keeps it (one Shell Recharge tariff, 203 locations,
  where 44p applies only at 06:59 and 23:59). Reading such ends as the next whole minute would
  change that lowest price, and needs the owner's decision (ADR 0026).
- **The data is not changed.** The tariff is published in the order received, with
  `narrower_first` true.
- **Visible.** The transparency page shows the decision.

## Alternatives

- **Show every price as a range**, as ADR 0036 does. It never hides a higher price, but it
  cannot give the price for the time, even where the network's own page confirms it.
- **Leave the order as sent.** It follows the standard, but the price shown keeps changing
  with no change by the network.

## Consequences

- Over the nine fetches, each of the 82 tariff versions concerned gives one text, one range
  and one set of prices by time, whatever its order.
- `ppk`, `low` and the price bands in the map file follow the narrower part for these tariffs.
- If Eco-Movement or a network says which order is meant, the field can be removed.
