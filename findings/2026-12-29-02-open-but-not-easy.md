# Open, but not easy: what it takes to use the UK's charger data

UK rules say data about public electric car chargers must be free and open to everyone. In practice
it takes a lot of work to find it, get it, read it and check it. This post sums up what we ran into
while collecting data from 52 networks between October and December 2026.

It can be done. When we asked for data, most networks said yes. But it took us months, and a lot of
code.

## Finding it

- **There is no list.** We have found no public list of where each network's data is. We found links
  in page footers, questions and answers, and a blog post. See [where the links
  were](findings/finding-the-data/).
- **Some networks give no clue.** For 24 of the 112 networks we know of, we found no data on their
  own website and no way to ask for it. That does not mean there is none, and the rules do not ask
  very small firms for open data.
- **The rules leave a gap.** We found nothing in them that says an operator must list its data
  address anywhere. See [why there is no list](findings/no-single-list/).

## Getting it

- **There are many ways in.** Of the 52 networks on our map, 21 need no key of your own. For 29 we
  needed a key, token or account, and 2 sent files by email.
- **You may have to ask one by one.** We asked 35 networks. 27 answered within a week. The other 8
  had sent no data by 28 December 2026.
- **It is not always automatic.** One of the two that email files asks us to fill in its form again
  each month for a new copy. The government's guidance says methods other than a live feed may be
  possible, but asks operators to consider the burden of any that cannot be automated.

[Our guide](get-the-data/) lists how to get each network's data.

## Reading it

- **One standard, many versions.** The rules name one format, OCPI 2.2.1. For 33 of the 52 networks
  we have noted at least one difference from it. Six needed code of their own. Whether any difference
  matters under the rules is for the enforcement authority to say.
- **Prices need working out.** For 22 of the 52, the feed gives no VAT rate, so it does not
  say whether VAT is included. See [prices and VAT](findings/prices-and-vat/).
- **Some values are missing.** On 27 December 2026, 94% of locations showed a price and 91% of
  chargers had a known status. At one network only 11% did. See [missing
  statuses](findings/missing-statuses-and-slow-answers/).
- **Some values are wrong.** We have found sites in the sea, test chargers and swapped coordinates.
  See [mistakes in the data](findings/data-quality/).

## Keeping it working

Getting a feed once is not enough. Since October, feeds have moved, refused requests, stopped
answering and let their security certificates run out. In December one network's 12,626 locations left
its feed and appeared in another network's the next day. We found no announcement. See [what
happened](findings/ubitricity-moved-to-shell-recharge/) and [December's
refusals](findings/refusals-in-december/).

## Checking it

- **There is little to check against.** The government's charger statistics do not list the operators
  they include. Its report on the rules says 95% of the operators inspected had a feed, but not which
  ones or where. See [what the report says](findings/government-figures-on-open-data/).
- **The same site can appear twice.** We matched 168 older records by hand after chargers moved to a
  new network. Nothing in the data links the two. See [sites listed
  twice](findings/listed-twice/).
- **A feed cannot prove itself.** It can say a charger is working, but only a visit shows whether it
  is.

## Private and taxi-only chargers

**The law leaves them out.** Under [regulation
3](https://www.legislation.gov.uk/uksi/2023/1168/regulation/3/made), a public charge point does not
include one only for staff and visitors at a workplace, or only for people in a particular job. The
[government's guidance](https://www.gov.uk/government/publications/the-public-charge-point-regulations-2023-guidance/public-charge-point-regulations-2023-guidance)
gives taxi drivers as an example.

**They still turn up in the data, marked in different ways.** OCPI 2.2.1 has no value for "taxis
only" and no field that says a listed site is private. Some networks put it in the site's name, two
use a code of their own, and some mention it only in a note. On 28 December 2026 our map had 97 such
locations, out of 37,868: 66 for taxis and 31 marked private or restricted. We hide them unless a
visitor asks. There may be others that we cannot recognise.

**Are they in the government's count?** Partly, from what the Department for Transport publishes:

- It aims to count only chargers the public can use. Its [methodology
  note](https://www.gov.uk/government/publications/electric-vehicle-charging-device-statistics-information/electric-vehicle-public-charging-infrastructure-statistics-methodology-note)
  says private home and workplace chargers are not covered.
- Its total does include 5,022 chargers it calls semi-public, with some limit on who can use them. It
  gives workplace car parks and car dealerships as examples. That is 4% of the 124,738 counted on 1
  October 2026. The figures are in its
  [report](https://www.gov.uk/government/statistics/electric-vehicle-charging-infrastructure-statistics-1-october-2026)
  and [table
  EVCI0302](https://www.gov.uk/government/statistical-data-sets/electric-vehicle-charging-infrastructure-statistics-data-tables-evci).
- Private chargers have been counted by mistake. A note in its [monthly
  table](https://www.gov.uk/government/statistics/developing-faster-indicators-of-transport-activity)
  says one operator took about 1,270 out of its feed in June 2026, after reporting them as public.
- We found nothing in its notes about taxi-only chargers, so we do not know whether any are counted.

So some chargers in the total may not be open to every driver, and the headline figure does not say
so. We have found nothing to show that the total is badly out because of private or taxi-only
chargers, but we have no way to check.

## Our view

This section is the project owner's opinion, not a finding.

Data is only open in a useful sense if an ordinary person can find it, use it and check it. Four
things would help most:

- a public list of each operator's data address and how to get access;
- one clear way to mark a charger as private, taxi-only or limited to certain users;
- a list of the operators included in the official count;
- notice before a feed moves or closes.
