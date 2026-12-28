# One server, three networks: missing statuses and slow answers

Evolt Network's feed has said very little about whether its chargers are working since 1 December
2026. On 27 December only 11% of them had a status, down from 82% on 30 November. For four days in
the middle of the month, the two other networks on the same server had almost none either. From 23
December the server was also slow to answer.

The three are Evolt Network, ChargePlace Scotland and PoGo Charge. Their data comes from one address,
info.smartcharging.uk, on SWARCO's platform.

**"Status unknown" does not mean broken.** It means the feed does not say. Locations and prices were
not affected.

## Statuses that went missing

Share of chargers with a status other than unknown, in the daily fetch:

| Day in 2026 | Evolt Network | ChargePlace Scotland | PoGo Charge |
|---|---|---|---|
| 30 November | 82% | 56% | 95% |
| 1 December | 22% | 56% | 91% |
| 10 December | 11% | 55% | 94% |
| 12 to 15 December | 0.1% | 0.9% | 0% |
| 16 December | 11% | 54% | 95% |
| 27 December | 11% | 54% | 94% |

- **The feed itself says unknown.** The map shows a status as unknown when a feed uses a word that is
  not in the standard, and the logs show no such word here.
- **The records are still being touched.** 2,405 of Evolt's chargers had a status on 30 November and
  none on 27 December. 2,347 of those were marked as updated just after midnight on 27 December.
- **It is not only at night.** Fourteen hourly refreshes between 25 and 28 December, spread over the
  day, all gave Evolt 11% or 12%.

Evolt may be moving its chargers to a new system. Its [FAQ
page](https://evoltnetwork.co.uk/faqs/), last changed on 8 December 2026, now links a feed at a new
address. On 28 December the new feed had 1,348 tariffs but no locations, so reading it would take
every Evolt site off the map. In the old feed, 627 of 723 sites have no known status at all, 82 have
one for every charger and only 14 are mixed. That would fit a move made one site at a time, with
statuses stopping in the old feed as each site goes (inferred). Evolt's page does not say so, and it
would not explain 12 to 15 December, when all three networks were affected.

The map keeps reading the old feed, and the project checks the new one each day.

We only noticed on 28 December, because the [feed health page](status/) does not change a network's
colour when its statuses go missing.

## Answers that took a minute or more

From 23 to 25 December 2026 the server often took longer than the 60 seconds the map waited.

- **ChargePlace Scotland:** 89 of 130 requests had no answer in time, and 11 of 52 hourly refreshes
  got nothing.
- **Evolt Network:** 19 of 71 requests, and 4 of 52 refreshes.
- **PoGo Charge:** none missed.

Since 25 December the map waits up to two minutes. In the 65 refreshes from then until 01:30 UTC on
28 December, ChargePlace Scotland was missed twice, when the server answered with an error (HTTP
500), and Evolt not at all.

The daily fetch of 26 December also failed for ChargePlace Scotland, after three requests with no
answer and one error. The map kept the copy from 25 December for a day, and the next fetch took 34
seconds.

## ChargePlace Scotland is due to wind down

ChargePlace Scotland says the owners of its charge points will move them to other networks by the end
of December 2026 ([its page on the
change](https://chargeplacescotland.org/transition-resource-hub/), read 28 December 2026). On 27
December its feed still held 1,477 locations, the same as on 22 December, and 1,309 of them were on
the map. The rest are older records of sites [now in EZO's feed](findings/listed-twice/).
