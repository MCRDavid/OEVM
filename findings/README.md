# Findings

What we found when we tried to collect the open data about the UK's public electric car chargers:
where it is, what is in it and what is missing.

Since November 2024 the companies that run public chargers have had to give the public free data
about them, under the Public Charge Point Regulations 2023. This project puts that data on [one
map](https://mcrdavid.github.io/OEVM/). The posts below are what we learned on the way.

## The main points

As they stood on 28 December 2026. [Where things stand](findings/where-things-stand/) has the figures
behind them.

- **Open does not mean easy.** Finding, getting, reading and checking the data each take work. [What
  it takes](findings/open-but-not-easy/).
- **There is no public list of where the data is.** Each network's data has to be found or asked
  for. [Why there is no list](findings/no-single-list/).
- **Asking often works.** The map reads 52 networks. 21 need no key of your own, 29 gave the project
  a key, token or account, and 2 sent a copy by email. [Get the data yourself](get-the-data/).
- **The map has about 70% as many chargers as the government counts.** It had 89,875 on 28 December
  2026. The government counted 128,430 on 1 December. [The two counts
  compared](findings/two-counts-compared/).
- **The government says most operators have a feed, but not where.** Its first figures say 95% of
  the operators inspected had one. [What the figures say](findings/government-figures-on-open-data/).
- **Prices need care.** Some feeds leave out VAT without saying so, some give only the dearest way
  to pay, and some list the parts of a price in an order that changes, which the map now allows
  for. [How the order matters](findings/prices-in-a-changing-order/).
- **"Status unknown" does not mean broken.** It means the feed does not say whether the charger is
  working. [Where statuses are missing](findings/missing-statuses-and-slow-answers/).
- **Feeds move, fail and refuse.** A third of the map vanished for a day in December. [What
  happened](findings/ubitricity-moved-to-shell-recharge/).

## Posts by subject

- **Start here:** [where things stand](findings/where-things-stand/); [why there is no official
  list](findings/no-single-list/); [the official count and
  ours](findings/two-counts-compared/); [what the feeds send](findings/what-the-feeds-send/).
- **Finding the data and asking for it:** [what it takes to use the
  data](findings/open-but-not-easy/); [where the links are](findings/finding-the-data/); [small
  networks](findings/small-networks/); [Monta's emailed export](findings/monta-emailed-export/);
  [three requests answered](findings/three-requests-answered/); [Go Zero, and networks with no data
  route](findings/go-zero-and-no-data-route/); [five networks in
  December](findings/five-networks-in-december/); [missing networks checked
  again](findings/missing-networks-checked-again/).
- **What particular networks send:** [Monta](findings/monta-feed-and-prices/); [six smaller
  networks](findings/six-more-networks/); [Eco-Movement's networks](findings/eco-movement-networks/);
  [Zest](findings/zest-monthly-copy/).
- **Prices:** [VAT](findings/prices-and-vat/); [Pod's prices](findings/pod-prices-exclude-vat/);
  [prices that said "from"](findings/prices-that-said-from/); [other ways to
  pay](findings/other-ways-to-pay/); [prices in a changing
  order](findings/prices-in-a-changing-order/).
- **Places, plugs and statuses:** [mistakes in the data](findings/data-quality/); [plugs and
  power](findings/plugs-power-and-misplaced-values/); [sites listed twice](findings/listed-twice/);
  [statuses every hour](findings/statuses-every-hour/); [missing
  statuses](findings/missing-statuses-and-slow-answers/).
- **When feeds move or fail:** [November](findings/refusals-and-outages/);
  [December](findings/refusals-in-december/); [ubitricity's
  move](findings/ubitricity-moved-to-shell-recharge/).
- **The rules:** [reports and enforcement](findings/reports-and-enforcement/); [the government's
  first figures](findings/government-figures-on-open-data/).

## Words used here

- **Network or operator:** the company that runs the chargers.
- **Charger or charge point:** one that can charge one vehicle at a time. A **location** is a place
  with one or more of them, and a **connector** is a plug or socket.
- **Feed:** a web address where a computer can read a network's data. The map reads each feed once a
  day (the daily fetch), and reads statuses about every hour.
- **Key or token:** a password for a feed.
- **Tariff:** a set of prices in a feed.
- **OCPI 2.2.1:** the format the regulations say the data must use.
- **The project owner:** the person who runs this project and decides how the map shows the data.

## How to read the posts

Each post says what was checked and when, and links to its sources. When something changes, a dated
update is added and the old text is kept. The posts describe what we found. They do not say whether
any operator meets the regulations, which is for the enforcement authority to decide. The project
owner's opinions are labelled as such.

The [transparency page](transparency/) has the dated record for each network, and the [feed health
page](status/) shows how each feed did in the latest daily run. If something here is wrong or out of
date, please [report a mistake](report/).
