# 0047: Pages on charging in a council area

Date: 2026-12-29. Status: proposed. The repository owner is to read the first four pages from a
preview before they are merged.

On 29 December 2026 the repository owner asked for useful figures from the government's statistics on
EV charging to be used on the site. The Department for Transport (DfT) counts public chargers in each
of 361 council areas. It does not give their prices, networks or places. The operators' data does, and
someone who searches for charging in one city finds no page about it here.

## Decisions

- **A few areas, picked by hand.** `areas/` lists them and `areas/<name>/` covers one. The first are
  Leeds, Birmingham, Glasgow and Cardiff: large cities in England, Scotland and Wales where this map
  held 73% to 88% of DfT's count on 28 December 2026. As with the network pages (ADR 0042), an area
  has a page only when notes have been written for it in `areas/<name>.md` and the owner has read
  them. Hundreds of near-identical pages would be the kind search engines warn about.
- **What a page adds.** The typical price by charger speed beside the whole map's, the lowest prices,
  every network there side by side, chargers by postcode district, and every site of 50 kW or more.
  Prices follow the rules of ADR 0042, including 10 priced sites before a price is called typical.
- **In an area by coordinates.** A charger counts when its point is inside the boundary, never by the
  town or postcode in its feed, which can be missing or name a neighbouring place. Boundaries are the
  Office for National Statistics' own, under the Open Government Licence, and are kept in the
  repository for the areas with a page. The ones used are accurate to 20 metres. On 28 December 2026
  they put every location in the same area as ONS's full-resolution ones did, in the four areas.
  DfT's own map layer was not used, because it states no open licence.
- **DfT's count is beside ours.** ADR 0045 kept DfT's figures apart from operator data. These pages
  make one exception: they give DfT's count, its date, and how much of it this map holds, because a
  reader needs to know the page is not complete. The words say only that the two counts differ in
  date and method and that some networks are not on this map. DfT's notes stay word for word.
- **Areas are never ranked.** This map holds from none to more than all of DfT's count, depending on
  the area, so our count says nothing about which areas have more chargers. The list is by name.
- **What is counted.** Chargers a feed marks as planned or removed are left out, as DfT counts only
  ones reported as operational. Hidden locations (ADR 0023) are left out and said to be. A charger
  counts once, at its most power.
- **Notes about councils and companies** say only what a dated page shows, in our own words, with a
  link. Pages that refuse automated reading were not read, so nothing is said to come from them.

## Consequences

- The site build works the pages out from the map files, so they change after each daily fetch and
  make no request. DfT's table by area (EVCI0102) is read with its others once a day.
- Council areas change now and then. After a change, the boundaries file is made again by hand, and
  an area whose code changed shows no DfT count until then.
- Notes can go out of date. They carry dates, and Glasgow's will need another look once chargers have
  left ChargePlace Scotland.
- Whether the pages help is to be checked in Search Console after some weeks, before adding more.
