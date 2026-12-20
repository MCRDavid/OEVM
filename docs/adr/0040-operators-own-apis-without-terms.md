# 0040: An operator's own API with no terms of its own may be used, as a standing rule

Date: 2026-12-20. Status: accepted.

The owner's standing rule of 10 October 2026 lets a thread switch on an operator whose
regulation 10 data has no terms of its own, reading the operator's general website or
charging terms as not covering the data (see DATA_LICENCES.md and ADR 0028). It was written
for data the operator publishes as its open data.

Believ shows the gap. Its open data API (https://api.believ.com/) answers one charger at a
time, by the label printed on the charger, at 100 calls a day, and has no way to list
chargers, so Believ has been off the map. On 20 December 2026 a thread found that Believ's
public charging map (https://charge.believ.com/map), which Believ's open data page links to
for live availability, is built on an interface that lists all 980 of its locations, every
charger's label, connectors, power and price per kWh, with no key and no sign-in. That
interface has no terms of its own. Believ's website legal notices and its customer terms
(clause 11.2, which names the "Believ Map") say the website's content may not be copied or
distributed (evidence/believ/2026-12-20-map-check.md).

Regulation 10(5) of the Public Charge Point Regulations 2023 requires reference and
availability data to be available to the public free of charge, in a machine readable
format, without any requirement to agree to terms on its use. On 20 December 2026 the
repository owner decided: "if an api exists and no terms exist, then we just go ahead and use
it as it should be publicly accessible per the regulations".

## Decisions

- **Standing rule.** From 20 December 2026, a thread may read an operator's charge point data
  (locations, charge points, connectors, prices and availability) from an API, and switch the
  operator on, without asking the owner again, when all of these hold:
  - the API is the operator's own: on the operator's own website or app, or its charging
    platform's servers that the operator's own website or app uses. This includes the
    interface behind an operator's public map or charger finder, documented or not;
  - anyone can use it: it needs no key, or only a key anyone can get free for themselves;
  - it has no terms of its own: nothing written for that API or its data restricts its use.
- **General terms do not count as the API's terms.** As in the 10 October 2026 rule, an
  operator's general website, app or charging terms are read as not covering the data, even
  where they name the website's map or app, because regulation 10(5) requires the data to be
  available without terms on its use.
- **Still goes to the owner:** terms written for the data or the API itself (such as Fastned's
  Fair Use Policy, ADR 0028, or Gridserve's API terms); a route that needs a signed agreement,
  payment or a key given only on request; and any operator the owner has already decided
  about.
- **The usual rules still apply.** The project User-Agent, never disguised; no address
  rotation (ADR 0010); never passing a bot check, captcha or sign-in; at least the project's
  minimum gap between requests, or any published limit plus the margin (ADR 0003); as few
  requests as the data needs; never Open Charge Map, OpenStreetMap or another aggregator's
  copy; data shown as published, with values that cannot be read shown as unknown.
- **Prefer the documented route.** Where the operator's documented open data feed gives the
  same data in reasonable time, use that. Use another interface of the operator's only for
  what the documented feed cannot give.
- **If the operator refuses or blocks.** A refusal, block or new terms written for the API
  stop the fetch for that operator; the thread records it as a dated finding and asks the
  owner.
- **Recording.** The operator file lists the API's address and where it was found under
  `sources`, quotes any general terms in its licence basis with this ADR as the reason, and
  records a dated finding that the data is read from that interface. The data is used in line
  with the Open Government Licence v3.0 and attributed like every other operator's (ADR 0002),
  with a row in DATA_LICENCES.md.

## Consequences

- Believ's chargers can be read from the interface behind its public map without another
  decision, within the usual rate rules.
- Threads no longer need a decision card for an operator whose only full route is its own
  undocumented interface, as long as no terms are written for that interface or its data.
- An undocumented interface can change without notice. The feed health page shows such a
  failure, and the fetch of the other operators carries on (ADR 0018).
- CLAUDE.md's line on switching an operator on points to this ADR.
