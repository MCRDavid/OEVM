# Where things stand at the end of 2026: 52 networks, 37,868 locations

On 27 December 2026 the map showed 37,868 charging locations from 52 networks, up from 11,471
locations and 12 networks on 17 October. That is about three quarters as many chargers as the
government counts. Most networks gave access when asked, but there is still no public list of where
their data is. This post sums up what can be collected, what is missing and how much of it can be
trusted.

**Update, 29 December 2026:** the 91,874 chargers below include some that their operators mark as
planned or removed. Without those the map had 89,875 on 28 December 2026, about 70% of the
government's newer count of 128,430 for 1 December. See [the two counts
compared](findings/two-counts-compared/).

## How much of the UK is covered

| | On this map, 27 December 2026 | Government count, 1 October 2026 |
|---|---|---|
| Public chargers | 91,874 | 124,738 |
| Locations | 37,868 | Not compared here |

A charger here means one that can charge one vehicle at a time, which is how the Department for
Transport counts them too. Its figure is from its [charging
statistics](https://www.gov.uk/government/statistics/electric-vehicle-charging-infrastructure-statistics-1-october-2026)
(updated 25 November 2026). The comparison is rough: the dates differ, and each count has its own
gaps.

## How the data was reached

| Route | Networks |
|---|---|
| No key of your own needed | 21 |
| A key, token or account given to the project | 29 |
| A copy sent by email, with no feed | 2 |

33 of the 52 come through just four software platforms: Eco-Movement (23), Fuuse (5), SWARCO's
smartcharging.uk (3) and Clenergy (2). Half of the map's locations, 19,322, come through
Eco-Movement alone. That makes collecting easier, and it means that one platform's problem can reach
many networks at once.

If you want the data yourself, [this guide](get-the-data/) lists where to get it for each network.

## What is missing

The project knows of 60 more networks. Eight of them reach the map through another network's feed.
For the other 52, this is what the project's records said on 28 December 2026:

| Where things stand | Networks |
|---|---|
| No open data, or way to ask for it, found on the network's own website | 24 |
| Access on request, and not on the map | 10 |
| Asked, and no data yet | 8 |
| Not yet established | 4 |
| May not run public chargers itself | 4 |
| A signed agreement is asked for | 1 |
| Waiting on the project owner's decision | 1 |

"None found" means only that. A network may publish its data somewhere we have not found. The
[transparency page](transparency/) has the dated record for each one.

## How good the data is

In the daily fetch of 27 December 2026:

- **Prices.** 94% of locations showed a price, 5.5% showed "Price unknown" and 0.5% showed as free.
  Over half of the unknown prices are at char.gy (1,203 locations), and another fifth are at sites
  in Monta's feed (408).
- **Statuses.** 91% of chargers in the networks' feeds had a status other than unknown. The weakest
  were Evolt Network, at 11%, and ChargePlace Scotland, at 54%. See [the post on missing
  statuses](findings/missing-statuses-and-slow-answers/).
- **Copies.** Connekt's and Zest's chargers come from copies made on 26 October 2026. Their prices
  may have changed since, and their statuses are always shown as unknown.

## What we have learned

- **Asking works.** On 1 December 2026 five of twelve networks gave access the same day. See [the
  post on those five](findings/five-networks-in-december/).
- **A feed is not a promise.** Since October feeds have moved, emptied, refused requests and let
  their security certificates lapse. See [the post on December's
  refusals](findings/refusals-in-december/) and [the post on
  ubitricity](findings/ubitricity-moved-to-shell-recharge/).
- **Prices need checking against what drivers pay.** Some feeds leave out VAT without saying so, some
  hold only the dearest way to pay, and some list the parts of a price in an order that changes. See
  the posts on [VAT](findings/prices-and-vat/), [other ways to pay](findings/other-ways-to-pay/) and
  [tariffs whose order changes](findings/prices-in-a-changing-order/).
