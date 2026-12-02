# Osprey Charging: reply email, 1 December 2026

Channel: email, from Osprey Charging, in reply to the request sent through the contact form
on https://www.ospreycharging.co.uk on 2026-12-01, which asked for access to Osprey's OCPI
data under the Public Charge Point Regulations 2023.

Sender: "The Osprey Team". The username and password the email gave have been removed: the
password was never written down anywhere but a GitHub Actions secret, and the username is the
project's own contact address, kept out of this repository. Both are stored only as the GitHub
Actions secrets `OSPREY_USERNAME` and `OSPREY_PASSWORD`.

The reply's body, apart from the credentials and the sign-off:

> The UK Government Public Charge Point Regulations (2023) Open Data requirements, require us
> to publish location and tariff information via a public API.
>
> The Osprey Charging Network open data is available at this API:
>
> Osprey Charging Open Data API
> (https://apigw.ospreycharging.co.uk/portal/backend/opendata/ocpi221)
>
> Access Credentials:
>
> - Username: [removed]
> - Password: [removed]
>
> Data is published within 30 seconds accuracy and is free to access.
>
> The data is in machine-readable JSON format, returning both locations and tariff
> information in a single payload.
>
> For information about the format of the data see PCPR regulations and referenced OCPI
> 2.2.1 documentation.
>
> Additional guidance:
>
> How to send a request to the authenticated endpoint?
> Once you have the username and password, you include it in the API request like this:
>
> cURL Request (Command Line)
> curl https://apigw.ospreycharging.co.uk/portal/backend/opendata/ocpi221 -u "[removed]:password"
>
> Postman (Other API Testing Applications are available)
>
> 1. Open Postman
> 2. Create a new request
> 3. In the Authorization tab, select Basic Auth
> 4. Enter:
>
> - Username: [removed]
> - Password: [removed]
> - Click Send
>
> Please note that the tariff present in the data we supply is not referenced by any of the
> connectors but shows what the maximum price a user will pay on the Osprey Network. Better
> prices will be available in the Osprey app and also through third-party MSPs.
>
> If you require any further assistance, please do not hesitate to get back in touch.
>
> Kind Regards,
> The Osprey Team

The reply gives no licence, terms or rate limit for the data. The "Open Data" link in its
first sentence points to the Department for Transport's guidance on the regulations
(https://www.gov.uk/government/publications/the-public-charge-point-regulations-2023-guidance/public-charge-point-regulations-2023-guidance#open-data).
