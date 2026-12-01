# Qwello: reply email, 1 December 2026

Channel: email, from Qwello, in reply to the request sent on 2026-12-01 to the business
enquiries address named on https://qwello.uk/en/contact, which asked where Qwello's open
data under regulation 10 of the Public Charge Point Regulations 2023 is published.

Sender: Qwello's staff. The reply gave no sender name.

The reply's body, in full:

> Good morning,
> Please find attached our open data as per the PCPR 2023.
>
> Kind regards

## The attachment

One PDF, "Qwello Live Charge Point Data 2026" (4 pages, exported from Google Docs,
SHA-256 838b48e051646fb4c97a78005023b8940caed4d80aa65d58ef345b4c48d56009). It is not a copy
of the data: it describes two public addresses that serve it live. The PDF itself is kept
privately, outside this repository. Its key statements, quoted exactly:

> Qwello provides free, machine-readable access to live information for all our UK public
> charge points which is compliant with the UK's Public Charge Point Regulations (PCPR) 2023.
> No registration is needed and no terms are placed on use of the data.

> We hold location, EVSE, connector and tariff data in OCPI 2.2.1, and share it over OCPI
> with roaming partners and platforms such as Zapmap. Status changes reported by our
> chargers appear on the public endpoints within 30 seconds.

> The public endpoints are rate-limited to 30 requests per minute per IP address to ensure
> service stability. Please request only the data you need and cache it. Repeatedly scraping
> every EVSE individually puts unnecessary load on the service, and the full dataset
> endpoint makes it unnecessary.

The two addresses it gives:

- Full public dataset, every UK location, EVSE and connector in one request:
  `https://api.qwello.eu/springspinne/v1/locations_groups?format=PUBLIC_DATA_FORMAT_FULL&country=gbr`
- One EVSE, looked up by its EVSE id:
  `https://api.qwello.eu/springspinne/v1/pub/evses/{EVSE_ID}`

It says both return JSON with location, connectors, live status and tariff data, describes
the fields (statuses such as `EVSE_STATUS_ENUM_AVAILABLE`, connector types such as
`CONNECTOR_TYPE_ENUM_TYPE2`, prices as a significand times ten to a power), and names
Qwello's public tariff website, tariff.qwello.eu, as a place to look up EVSE ids. It states
nothing about VAT.
