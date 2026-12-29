# Privacy and cookies

General information, not legal advice. Checked against the legislation on 7 October 2026.
The site has been live at https://mcrdavid.github.io/OEVM/ since 8 October 2026 (blueprint
task 10). This page sets out the rules it is built to, what it does and the notice it
shows at `privacy/`.

## The law in short

UK cookie law is regulation 6 of the Privacy and Electronic Communications (EC Directive)
Regulations 2003 (PECR). The Data (Use and Access) Act 2025 replaced regulation 6 and
added Schedule A1 from 5 February 2026.

- Regulation 6(1): a person "must not store information, or gain access to information
  stored, in the terminal equipment of a subscriber or user", unless Schedule A1 allows
  it. This covers cookies and also browser storage such as `localStorage`.
- Schedule A1 allows storage or access in these cases relevant to this project:
  - **Consent** (paragraph 2): the visitor is given "clear and comprehensive information"
    about the purpose and gives consent.
  - **Strictly necessary** (paragraph 4): needed to provide a service the visitor asked
    for. Its examples include "maintaining a record of selections made on a website, or
    information put into a website". No consent or notice is required.
  - **Statistics** (paragraph 5): counting how the site is used to improve it, if the
    information is not shared except to help with that, the visitor gets clear
    information, and the visitor has "a simple means of objecting, free of charge".
  - **Appearance and functions** (paragraph 6): adapting how the site looks or works to
    the visitor's preferences, with the same clear information and simple, free way to
    object.
- UK GDPR still applies to any personal data, such as the IP addresses that web hosts
  see.

Sources:
- Regulation 6: https://www.legislation.gov.uk/uksi/2003/2426/regulation/6
- Schedule A1: https://www.legislation.gov.uk/uksi/2003/2426/schedule/A1

The ICO's guidance on the amended rules was not reviewed for this note. Read it before
the site goes live.

## Rules for the site

1. **No tracking.** No analytics, advertising, tracking pixels, social media embeds or
   fingerprinting. (The blueprint already rules out analytics.)
2. **No third-party files that track.** Check every external font, map style, tile
   server or script before adding it, and record whether it sets cookies or uses storage.
   Prefer self-hosted files. Checked so far:
   - **MapLibre GL JS** (the version pinned in `package.json`): served from the site
     itself, not from a script host. No telemetry was found in 6.11.2's source, nor in
     6.12.0's bundles (searched 8 October 2026). Search again after major updates.
   - **OpenFreeMap** (`tiles.openfreemap.org`, Liberty style, and its Dark style for dark
     mode): the only outside host the page contacts. Header checks on 8 October 2026 saw
     no cookies and no storage; the Dark style's headers, checked on 9 October 2026, set
     no cookie and carry the same 7-day NEL policy. The
     responses carry Cloudflare's Network Error Logging (NEL) headers, which ask some
     browsers to keep a reporting policy and to report failed connections to
     `a.nel.cloudflare.com`. This site does not control that. **Decided by the
     repository owner on 8 October 2026:** acceptable, on condition that the privacy
     notice below and the page footer say so. If that changes, the fallback is a
     self-hosted basemap (ADR 0008).
3. **Prefer the address bar.** Settings carried in the page address (for example
   `?free=1&plug=ccs`) store nothing on the device.
4. **Saving settings is opt-in.** Settings are saved to the device only after the visitor
   turns on "Remember my settings on this device", which is off by default. A short
   explanation sits beside the switch, and "Forget my settings" deletes everything saved.
   This gives consent under paragraph 2 and also meets paragraph 6. Today the filters
   are saved (with whether the map groups nearby chargers, added 12 October 2026), the
   charging plans the visitor ticked under "Your charging plans" (as plan
   ids from `data/plans.json`, added 9 October 2026), the visitor's own rates typed in
   under "Your own rates" (a network id, an AC and a DC price in whole pence and an
   optional note of up to 40 characters for each network, added 15 November 2026, ADR
   0035), the visitor's own cards typed in under "Your own cards" (a name of up to 40
   characters, the network ids a card works on, its prices in whole pence or percentage
   off for every network and for single networks, an optional monthly fee and an
   optional note, added 21 November 2026, ADR 0035), and the choice of light or dark
   mode if the visitor pressed the button, all under one `localStorage` key
   (`oevm.settings.v1`). Ticked plans, own rates and own cards are used only in the page
   to order and compare prices, and are never sent anywhere or put in the page address.
   Without that switch, own rates, own cards, ticked plans and light or dark mode last
   only for the visit. Favourites and a home location are not built yet; they
   must follow this rule when they are.
5. **Saved settings stay on the device.** The site never sends them anywhere. The map
   still fetches map files for the area on screen (see the notice below), so a saved home
   location, if one is added, would be visible to the map host as an area on every visit.
   Do not open the map at a saved location without saying so in the notice.
6. **"Find my location" stays in the browser.** The button asks the browser for one
   position, only when pressed, and the browser asks the visitor first. The position is
   used to move the map and is never saved or sent anywhere by the site. Moving the map
   there makes the browser fetch map files for that area, as for any area, and the map
   position then appears in the page address after the #. The notice says both.
   The search box (added 29 December 2026, ADR 0044) keeps to the same rule: what is typed
   is matched in the page against `assets/places.json`, a list on this site that the
   browser fetches whole when the box is first used. No request, address or stored setting
   holds the words typed. Moving the map there has the same two effects as above.
7. **No cookie banner is needed while rules 1 to 6 hold**, because nothing optional is
   stored until the visitor asks for it. Check what the hosting service itself stores when
   the site is deployed, and update this page if it stores anything.
8. **Any new storage needs review first.** Check it against Schedule A1 and update this
   page before it ships. Paragraph 4 must not be stretched to cover storage the visitor
   did not ask for.
9. **Every page links to the privacy and cookies notice**, the disclaimer, the data
   sources and the security policy.
10. **Privacy questions go through GitHub.** The "Privacy question" issue form warns that
   issues are public. Anything involving personal data that should not be public goes
   through GitHub's private vulnerability reporting instead (see `SECURITY.md`).
11. **Workers that browsers never call** (16 October 2026). The relay (ADR 0010) and the OCPI
   handshake Worker (ADR 0025) answer only the daily run and operators' servers. The map never
   contacts them, so they receive nothing from visitors and the notice does not mention them.
   The handshake Worker stores only an operator's token, hashes of the tokens it accepts and of
   setup tokens already used, the operator's OCPI addresses and roles, when the connection was
   made, when and how the operator last called it, the result of the last handshake and how
   often the token was handed out, none of which is personal data, and Cloudflare's logs are
   off for both. If the map ever calls one of them, update the notice first, as for the live
   status Worker (ADR 0015).

## Notice for the site

Published on the site as `privacy/` by `pipeline/privacy.py`, which turns the quoted text
below into the page; CI fails if the page is out of date. Edit the notice here, then run
`uv run python -m pipeline.privacy`. Check each statement against the deployed site when
anything changes, and update the date.

> **Privacy and cookies**
>
> This site has no accounts, no analytics and no advertising. It does not collect your
> personal data.
>
> **What is saved on your device.** Nothing, unless you turn on "Remember my settings on
> this device". If you do, your filters, whether the map groups nearby chargers, the charging plans you ticked, the rates and cards you typed in under "Your own rates" and "Your own cards", and light or dark mode if you picked one, are
> saved in your browser's local storage so the map opens the same way next time. They are not sent anywhere. Turn the switch off or
> press "Forget my settings" at any time to delete them. Your browser may also keep copies
> of the site's files and map files in its normal cache, as it does for any website. When
> the map loads, Cloudflare, which delivers OpenFreeMap's map files, may also ask your
> browser to keep a small instruction to report failed connections to it (Network Error
> Logging). The headers checked on 8 October 2026 asked browsers to keep it for up to 7
> days. This site does not set or control it.
>
> **Your location.** If you press "Find my location", your browser asks whether to share
> your location with the page. If you allow it, the map moves to where you are. Your
> location is not saved and this site does not send it anywhere, but your browser then
> fetches map files for the area around you from OpenFreeMap, and the map's position
> appears in the page address. Check the address before you share a link.
>
> **Searching for a place.** What you type in the search box is looked up in your own
> browser, in a list of postcodes and places that comes from this site. It is not sent
> anywhere or saved. When the map moves there, your browser fetches map files for that area
> from OpenFreeMap, and the map's position appears in the page address, as when you move
> the map by hand.
>
> **Links you share.** When you change a filter or turn off grouping, your choices appear in the page address,
> and the map's position appears after the # sign, so you can bookmark or share them.
> Filters you saved on this device are not added to the address until you change one.
> Anyone you send that link to can see those settings and the area you were looking at. The page tells
> browsers to send only the site's address, not the full page address, with the requests
> it makes.
>
> **Who else sees your visit.** This site is hosted by GitHub Pages. The background map
> comes from OpenFreeMap (tiles.openfreemap.org), a free service delivered through
> Cloudflare. To draw the map, your browser asks OpenFreeMap for the map files covering
> the area on your screen. Like any web server, it receives your IP address, the address
> of this site (not your filters) and basic browser details, and it can tell roughly which
> area you are looking at. OpenFreeMap says it does not use cookies and does not keep IP
> addresses in its access logs. When we checked on 8 October 2026, none of its map files
> set a cookie. The map service also asks some browsers to report failed connections to
> Cloudflare (a.nel.cloudflare.com). This is a browser feature called Network Error
> Logging, and this site does not control it. Privacy notices: GitHub
> (https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement),
> OpenFreeMap (https://openfreemap.org/privacy/), Cloudflare
> (https://www.cloudflare.com/privacypolicy/).
>
> **Contact.** Open an issue on GitHub using the "Privacy question" form. Issues are
> public, so please do not include personal information. If your question involves
> personal data that should not be public, report it privately with the "Report a
> vulnerability" button on the repository's Security and quality tab (called Security on
> older pages). Both routes need a GitHub account.
>
> Last updated: 29 December 2026.

The OpenFreeMap statements come from its privacy page and response headers as read on
8 October 2026 (ADR 0008). Re-check them before publishing and from time to time, because
the service can change without notice.
