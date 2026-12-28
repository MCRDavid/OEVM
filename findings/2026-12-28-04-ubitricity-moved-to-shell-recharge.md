# The day 12,626 locations vanished: ubitricity's move to Shell Recharge's feed

On 22 December 2026 ubitricity's feed, a third of the map, went from 12,626 locations to none within
an hour. It gave no error. The next day the same chargers appeared in Shell Recharge's feed. The map
was without them for about a day, and we found no announcement of the change.

ubitricity runs chargers in lamp posts and at the kerb, and is part of Shell Recharge. Both feeds come
through Eco-Movement's platform.

## What happened

| When (UTC) | What we saw |
|---|---|
| 22 December, 07:30 | ubitricity's feed holds 12,626 locations |
| 22 December, 08:30 | It answers normally, with no locations |
| 23 December, 04:18 | The daily fetch reads an empty feed, so the sites leave the map |
| 23 December, between 07:30 and 08:30 | Shell Recharge's feed grows from 270 locations to 12,850 |
| 24 December, 04:18 | The daily fetch puts the sites back on the map, under Shell Recharge |

By 24 December ubitricity's own feed refused the project's token (HTTP 401). 12,620 of its 12,626
locations were in Shell Recharge's feed with the same ids.

## Why the map did not notice

When a feed fails, the map keeps the last good copy for up to seven days. But this feed did not fail.
It answered, correctly formed, with nothing in it, and the map took that as the network's answer. On
23 December 2026 the project owner decided to leave it that way: the map shows what a feed says, even
when it says nothing.

On 24 December the owner decided to stop reading ubitricity's old feed. The [feed health
page](status/) now shows ubitricity with Shell Recharge's colour.

## Two places, one id

The move caused a second problem. Shell Recharge's own sites and ubitricity's had been numbered
separately, and 49 numbers were in both. After the move, 49 pairs of different places shared an id
within one feed. The map kept only one of each pair, so 49 places were missing on 24 December, among
them Shell Thrapston and Shell Redbourn.

Since 25 December 2026 the map shows both places when two records share an id but list different
chargers at different coordinates.

## What changed for drivers

- **The name.** These chargers now show as Shell Recharge on the map, not ubitricity.
- **Prices.** 203 locations showed a different price on 24 December, because of the order of the
  parts in their tariff. More changed the next day. See [the post on tariffs whose order
  changes](findings/prices-in-a-changing-order/).
- **Paying less.** Details for ubitricity's chargers used to say that a Shell Recharge subscription
  is cheaper. That note belonged to ubitricity's record, so these chargers no longer show it. Whether
  the Shell Recharge discount sold through Octopus Electroverse covers them is unknown.
