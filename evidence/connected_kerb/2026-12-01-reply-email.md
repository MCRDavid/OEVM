# Connected Kerb: reply email, 1 December 2026

Channel: email, from Connected Kerb, in reply to the request emailed to the support address
named on https://connectedkerb.com/contact-us/ on 2026-12-01, which asked where Connected
Kerb's open charge point data under the Public Charge Point Regulations 2023 is published.

The access token the email gave has been removed. It was never written down anywhere but the
GitHub Actions secret `CONNECTED_KERB_TOKEN`. The sender's name has been removed.

The reply's body, apart from the token and the sign-off:

> Thank you for your OCPI data request.
>
> The requested information can be accessed via the following link:
> https://api.cpms.connectedkerb.co.uk/api-docs.
>
> Your individual access token code is [removed]
>
> The API documentation is designed to be self-explanatory.

The reply gives no licence, terms or rate limit for the data. The documentation it links to
(read 2026-12-01) is an OpenAPI 3.0 description titled "Connected Kerb CPMS Public API",
version 1.0.0, which says the API uses an API key sent in the `Authorization` header. It
states no rate limit and no terms for the data.
