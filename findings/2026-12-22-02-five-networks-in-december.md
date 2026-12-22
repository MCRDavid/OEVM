# Five networks added in December: Tesla, Osprey, Connected Kerb, EZO and Qwello

On 1 December 2026 the project asked twelve networks for their open data. Five gave access the same
day: Tesla, Osprey, Connected Kerb, EZO and Qwello. By the daily fetch of 22 December 2026 they had
3,545 locations on the map. Each sends its data in a different way, and three of the five do not say
whether their prices include VAT.

## Asked and answered

| Network | How it was asked | What came back on 1 December 2026 | On the map, 22 December 2026 |
|---|---|---|---|
| Connected Kerb | Email | A token and its API documentation | 2,611 |
| Osprey | Contact form | An address, a username and a password | 410 |
| EZO | Its data request form | A token from Eco-Movement | 216 |
| Tesla | Its developer website | An automatic OCPI connection | 196 |
| Qwello | Email | A guide to two addresses that need no key | 112 |

The other seven are APCOA, Dragon Charging, Joju, LEAP24, Rontec, TotalEnergies and Wattif. No reply
from them had been recorded by 22 December 2026. The [transparency page](transparency/) has the date
and channel of each request.

In [the November post](findings/go-zero-and-no-data-route/) we had found no open data page for
Osprey, Connected Kerb or Qwello, and when we last looked their websites still did not say where the
data is. Asking was the only way we found to reach it.

## Tesla: connected within a minute

Tesla shares its data through an OCPI connection started from its developer website, where the other
side must run a service that Tesla can call. The project built one in October 2026. The owner sent
the form on 1 December 2026, choosing UK sites, and Tesla's system connected within a minute. We
found no terms, licence or rate limit on its developer pages.

- **Prices.** The feed gives no VAT rate. At one site on 1 December 2026, Tesla's app showed 78p and
  44p per kWh for drivers who are not members where the feed gave 0.65 and 0.37, which is those
  prices with 20% added. By the owner's decision the map adds VAT. The overnight price came out a
  penny higher than the app's, which we cannot explain.
- **Congestion fee.** Tesla adds its own kind of charge to OCPI: a fee for staying on after the
  battery reaches a set level while the site is busy. The map shows it as an extra, with its
  conditions, and not as part of the price per kWh.
- **Conditions the map cannot use.** Some prices for parked time depend on how busy the site is,
  through two fields that are not in OCPI 2.2.1. The map ignores those two fields, and the [feed
  health page](status/) counts them.
- **Country code.** Its UK sites carry the country code US.

## Osprey: one price for every charger

Osprey sends all its locations and a single tariff in one response. Its reply said that no connector
refers to that tariff, and that it shows the most a driver pays on its network. In the data read
that day, all 2,808 connectors did refer to it, and its price of 89p per kWh including VAT was the
contactless price on Osprey's website. The map shows the feed's price, which was 84p on 22 December
2026, and says that paying in Osprey's app is cheaper.

## Connected Kerb: several prices, and nothing to say when

46 of Connected Kerb's 125 tariffs listed between two and six prices per kWh on 1 December 2026, with
nothing to say when each applies. 7,677 of its 9,882 connectors named at least one of them. Read
strictly, OCPI 2.2.1 uses the first price and ignores the rest, which might not be the price in
force. The owner decided on 1 December 2026 to show the full range instead. On 22 December 2026 the
most common price line was "49p to 69p per kWh including VAT", at 1,037 locations. If Connected Kerb
publishes the conditions, the map will show the right price for the time.

## EZO: council chargers in the north of Scotland

EZO, formerly EasyGo, runs chargers in Northern Ireland and, since they left ChargePlace Scotland,
the public networks of Aberdeen City, Aberdeenshire, Highland and Moray councils. Many of its sites
were still in ChargePlace Scotland's feed too: see [the post on sites listed
twice](findings/listed-twice/).

Its prices give no VAT rate. The feed's 0.4583 per kWh for AC chargers comes to 55p with 20% added,
which matches the price including VAT on EZO's Scotland price page (1 December 2026), so by the
owner's decision the map adds VAT. Its rapid charger price does not fit as well: 65p with VAT added,
which is lower than the rapid prices on that page. Which one drivers pay is unknown.

## Qwello: live data in its own format

Qwello's guide gives a limit of 30 requests a minute and says no terms apply to the data. The data
is in Qwello's own format rather than OCPI, so the map converts it. Three things had to be settled:

- **Prices.** The guide says the full list includes prices, but it held none on 1 December 2026. They
  are in the file that Qwello's own price page reads, so the map takes them from there.
- **VAT.** Nothing says whether prices include it. Qwello's public map showed drivers the same
  figures as the file on 2 December 2026, so the owner decided to read them as including VAT.
- **Power.** The data does not say how many phases each AC charger has, which decides its power.
  Qwello's public map gives 22 kW, so the owner decided to read them as three phase. Each power
  figure says it was worked out by this project.
