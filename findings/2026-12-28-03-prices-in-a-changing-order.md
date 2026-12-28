# One tariff, two prices: when the order of a price list changes

Some networks send the same tariff with its parts in a different order from one day to the next. The
order matters, because the first part that fits is the price. So the price on our map can change
overnight, even when the network's own record says the tariff has not been updated. On 27 December
2026 this affected about 1,600 locations, most of them on-street chargers in Shell Recharge's feed.

**Update, 28 December 2026:** a closer look found more, about 12,700 locations, and the map now has a
way to read these tariffs that does not depend on the order. From the daily fetch of 29 December
2026 it uses the part with the narrower time, whatever order the parts come in. The last section says
what we found.

**If you use one of these chargers, check the price before you start.** A single low price on the
map may be the night price only.

## An example

One tariff in Shell Recharge's feed has two parts. With VAT, they are:

- 55p per kWh from 07:00 to 23:59
- 39p per kWh from 00:00 to 23:59, which is all day

OCPI 2.2.1, the standard the regulations name, says the first part whose conditions fit is the one
that applies. So the order decides the price:

| Listed first | What the tariff then means | Seen in the daily fetch of |
|---|---|---|
| 55p | 55p by day and 39p by night | 22 and 24 December 2026 |
| 39p | 39p at all times | 20, 21, 25, 26 and 27 December 2026 |

From 20 to 24 December the tariff carried the same "last updated" time, 11 December, so by its own
account it had not changed while the order did. Until 22 December it was in ubitricity's feed, before
[its sites moved to Shell Recharge's](findings/ubitricity-moved-to-shell-recharge/).

A part that can never apply would have no purpose, so 55p by day and 39p by night is probably what is
meant (inferred). Only Shell Recharge can confirm it.

## How common it is

We compared every tariff with two or more parts across the daily fetches of 24 to 27 December 2026.

- **Seven networks** sent some tariffs in a different order from day to day: Allego, ChargePoint, ESB
  ecars, ESB Energy, Pod, RAW Charging and Shell Recharge.
- **All seven come through Eco-Movement's platform.** No network on another platform did it.
- **Most of the time it changes nothing you would see**, because the parts do not overlap or have the
  same price.

| Network | Locations where the price shown changed | Prices seen, including VAT |
|---|---|---|
| Shell Recharge | 1,398 | "39p to 55p", then "39p" |
| Shell Recharge | 203 | "44p to 45p", then "44p", then "44p to 45p"; on 22 December "44p to 67p" |
| ESB Energy | 18 | "41p to 68p", then "41p" |

Fees for staying too long can be affected in the same way. Why the order changes is unknown.

## What the map does

The map follows the order each feed gives, as OCPI 2.2.1 says, and publishes the tariffs as they
arrive. Whether it should read these tariffs another way is for the project owner to decide. Each
case is a dated finding on the [transparency page](transparency/).

## What a closer look found

**Update, 28 December 2026:** we compared the daily fetches of 19 to 27 December, and looked for every
part of a tariff that comes after a wider one with another price.

- **Nine networks, not seven.** EZO's tariffs also changed order, on earlier days, and ubitricity's
  did in its own feed.
- **Shell Recharge's most common tariff is affected too.** At 10,831 locations it gives 56p from 07:00
  to 23:59 and 67p from 16:00 to 19:59. With the 56p part first, the map listed both prices for the
  same hours, and its label said "from 45p" at any time of day.
- **Some fees for staying too long were not shown**, at 177 locations of RAW Charging, Allego and
  ChargePoint.

Where a network describes its prices in words, the words agree with the narrower part. ubitricity's
price page has its highest price from 16:00 to 20:00, and the feed's own descriptions of these
parking fees say they start after a number of minutes. So the project owner chose to use the
narrower part first for these networks: 67p from 16:00 to 19:59, and 56p for the rest of the day.
Read this way, each of these tariffs gave the same price on every day we checked.

For the 39p and 55p tariff in the example, we found no page that confirms the reading. It is still
inferred, so check the price before you start.
