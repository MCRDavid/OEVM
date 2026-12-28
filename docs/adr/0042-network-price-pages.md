# 0042: Pages on what each network charges

Date: 2026-12-28. Status: accepted. The repository owner approved the first
five pages on 28 December 2026, from a preview.

Prices and chargers only appear inside the map, which a script draws, so a search engine finds
little to read on the site. Someone who searches for one network's prices is not shown it. On 28
December 2026 the repository owner asked for pages on single networks, and asked whether search
engines would mark them down as AI-generated.

Google's guidance, read on 28 December 2026, does not describe any label or penalty for using AI.
What it warns about is value and effort:

- Its [spam policies](https://developers.google.com/search/docs/essentials/spam-policies) cover many
  pages made mainly for ranking that help nobody, however they are made, including pages made from
  other sites' feeds that add little, and near-identical pages that only lead to one other page.
- Its [advice on helpful content](https://developers.google.com/search/docs/fundamentals/creating-helpful-content)
  counts pages generated from feeds without oversight or curation as low effort, and asks sites to
  say who made a page, how and why.
- Its [advice on generative AI](https://developers.google.com/search/docs/fundamentals/using-gen-ai-content)
  asks for facts to be checked, and suggests telling readers how automation was used.

So being built from real data is not enough by itself: pages that only repeat a feed would be the
kind it warns about.

## Decisions

- **One comparison page and a few network pages.** `networks/` sets every network on the map side
  by side. `networks/<name>/` covers one network. The first are Tesla, Osprey, IONITY and Lidl.
- **A page needs notes written for it.** A network has a page only when `networks/<operator id>.md`
  exists: a few dated facts the data cannot give, such as what kind of price the feed holds. The
  owner reads the notes before they are merged, and the page says a person checked them. This keeps
  the pages few and picked by hand.
- **Figures the feeds do not give.** Each page works out what a single feed cannot say: the typical
  price by charger speed, how it compares with the other networks that day, the middle price by
  time of day, and the cheapest and dearest sites. Each is useful without opening the map.
- **How prices are compared.** Only prices per kWh including VAT. A site has a lowest price (any
  time, any listed tariff) and a highest one (paying at the charger). A network's typical site is
  the middle one in order of price, always a price some site charges, never an average. Networks
  are placed by the highest price at their typical site. A network needs 10 priced sites at a speed
  to be compared, and shows "mostly unknown" when fewer than half of its sites have a known price.
  A copy an operator sent (ADR 0029) is listed with its date and not compared.
- **Speeds.** Under 50 kW, 50 to 149 kW (rapid) and 150 kW or more (ultra-rapid), by the power the
  feed gives each connector.
- **Existing rules hold.** Prices are worded by pipeline/pricing.py. Added VAT keeps its mark and
  footnote (ADR 0003). Hidden locations are left out and counted (ADR 0023). Cheaper ways to pay
  are named without a price where the provider's terms need that (ADR 0034). "Free" is only used
  for sites confirmed free.
- **Built with the site.** `pipeline/build_site.py` writes the pages from the map files, so they
  change after each daily fetch and make no request of their own. They have no scripts, no cookies
  and no structured data beyond the tags every page has. They are in the sitemap, and every footer
  links to "Prices by network".
- **How the page is made is on the page.** It says a program builds it each day from the operator's
  open data, that the program and notes were written with an AI assistant's help, that no AI writes
  or changes the figures, and that the network does not endorse it.

## Consequences

- Nobody can promise a place in search results. Whether these pages help is to be checked in Search
  Console after some weeks, before adding more.
- A network that leaves the map loses its page until it is back.
- Notes can go out of date. They carry dates, and leave figures that change to the daily data.
- bp pulse and ChargePlace Scotland were left for later. On 30 October 2026 many of bp pulse's
  records were reported out of service, and ChargePlace Scotland's town field often holds a street.
