# 0003: Transparency page, rate limits, GBP pricing, security and privacy of the owner

Date: 2026-10-07. Status: accepted.

## Transparency page

- `pipeline/transparency.py` builds `site/transparency/index.html` and
  `site/data/transparency.json` from the registry only, so the committed page is
  reproducible and CI checks it is up to date. Its "last reviewed" date is the latest date
  in the registry, not today's date.
- Run logs (`pipeline.run --log-dir`) can be added with `--runs`. They hold counts and
  logged problems, never records or keys. A failed run writes a log too, so failures show
  on the page. The committed page never includes run logs: building with `--runs` needs
  `--out`, and the daily fetch (blueprint task 10) will publish that build.
- Findings are recorded by hand in each operator file (`findings:`), dated, with a kind
  (spec conformance, data quality, access, documentation), how the project handles each
  one, and evidence.
- Published wording passes a coarse check for accusatory words (`neutral_text`). It is a
  safety net, not a replacement for careful wording.
- The page has no scripts, no cookies and no third-party files, and shows the short
  disclaimer and the required links.

## Rate limits

- The regulations set no limit on how often data users may request data. Regulation
  10(4)'s 30-second rule is a duty on operators to update status data. DfT guidance allows
  "terms and conditions covering the means of access", which is where operators' limits
  come from.
- Project floor: at least 1 second between any two requests to a host.
- Each operator's published limits are recorded as numbers, with the exact quote, source
  and date checked. The registry rejects a gap shorter than any limit needs plus a 1
  second safety margin. One gap covers every endpoint, so the strictest limit decides it.
  The client also works the gap out again itself, so a gap that skipped validation
  cannot make it faster.
- The gap is measured from when the previous response finished, so uneven network delays
  can never bring two requests closer together at the server than the gap.
- Timers are kept per host and shared by every client in the process, so operators served
  from the same host (the four Eco-Movement operators) share one gap and one Retry-After
  (per key since 29 October 2026 where the owner has decided so; see the amendment below).
  Timers live in memory: runs that use the same host must never be started in parallel,
  and a future scheduled workflow needs a concurrency group for that.
- Every Retry-After is honoured, in seconds or as an HTTP date, on any attempt including
  the last. One that cannot be read counts as a one hour wait. A wait longer than 600
  seconds makes the client stop and send nothing more to that host until it has passed.
- Tests simulate the client with a fake clock, check arrival times at the server with
  uneven network delays, and count windows inclusively. Eleven deliberately broken
  versions of the client and registry were each caught by the tests (2026-10-08).
- Re-checked on 2026-10-07: Eco-Movement publishes 30 requests an hour for locations,
  single locations and tariffs, and 1 per 30 seconds for statuses, so its operators use a
  125 second gap.
- Checked on 2026-10-08: Gridserve's API Fair Use Policy sets a default of 1 request per
  30 seconds per API key, although its developer documentation states no limit. The
  policy's limit is recorded with an exact quote, Gridserve uses a 31 second gap, and the
  difference is a finding on the transparency page. Each published limit now names its
  publisher (the operator, or the company hosting its data), and the page shows it.

### Amendment, 29 October 2026: limits read per key

Eco-Movement serves many networks from open-chargepoints.com, each with its own token, and
publishes 30 requests an hour for its locations and tariffs endpoints without saying
whether that counts per token or per address. One gap shared by every network made the
daily fetch of 13 networks about 80 minutes. On 29 October 2026 the repository owner
decided that these limits are read per token.

- **Opt-in per operator, by the owner only.** `limits_per_key` in the operator file records
  the date, the basis and where the limits are published. It needs a key of the operator's
  own, and every operator on the host must record it, or none, so a shared gap is never
  shortened by others' per-key gaps.
- **Each key keeps the operator's gap.** `adapters/http.py` keeps a timer per key on that
  host, with the same gap, margin, retries and slow-downs as before.
- **The host still gets one request at a time.** Any two requests to the host, whichever key
  they use, are at least the floor plus the margin (2 seconds) apart, operators on the host
  are still fetched one after another, and any wait the server asks for (Retry-After, rate
  limit headers, a refusal) holds back every key on the host.
- If Eco-Movement says its limits count per address, or refuses requests, the decision is
  removed and the shared gap returns.

### Amendment, 29 October 2026 (evening): networks take turns

A manual daily fetch on 29 October 2026 read all 13 Eco-Movement networks with their own
gaps, 39 requests from one address in about 56 minutes, with no refusal, retry or wait
asked for. The repository owner then decided that operators whose limits are read per key
are fetched together, taking turns at the host, rather than one after another.

- **Only where every operator in a host group records `limits_per_key`** (`pipeline.run.takes_turns`).
  Every other host is still fetched one operator at a time.
- **Still one request at a time.** Each operator waits for its own key's gap, then for the
  host's turn (`HostTimer.turn` in `adapters/http.py`), which it holds from the host's
  2 second floor until the answer and any wait the server asks for are recorded. No two
  requests to the host overlap, and none is closer than 2 seconds to the last.
- **Nothing else changes:** each key keeps its 125 second gap, retries and slow-downs, a
  wait the server asks of one key holds back every key, and one address is used.
- With 22 networks the slowest is ubitricity (14 requests), so the group takes about 30
  minutes rather than about 75. If Eco-Movement refuses requests, this and the per-key
  reading are revisited.

### Amendment, 29 October 2026 (late evening): limits read as an allowance

Eco-Movement publishes its limits as numbers of requests an hour ("The `locations`
endpoint has a rate limit of 30 requests per 1 hour", and the same for tariffs) and does
not say they must be spread evenly. Its user guide "strongly recommends limiting
simultaneous GET requests to a maximum of 5" without saying whether that counts per token
or in total. The daily fetch runs as one job on one GitHub runner, so every request comes
from one address. The repository owner decided at 22:36 UTC that each network's token may
use its hourly allowance close together, with at most 5 requests at once in total, which
keeps within either reading of the guide (`limits_as_allowance` in each operator file).

- **Only where every operator on a host records `limits_as_allowance`**, with the same
  `at_once`, and `limits_per_key` (registry and schema checks). Every other host keeps
  its spacing.
- **Within each limit, with one request in hand.** With a key, no period of a limit's
  length plus the 1 second margin holds more than one request fewer than the limit,
  retries included, counted for the endpoint the limit names (a request to none of the
  file's endpoints counts towards every limit). A limit of one request stays a spacing.
  Each request with the key starts at least 2 seconds after its last one finished.
- **At most 5 at once.** Requests to the host, from whichever key, are at most `at_once`
  at the same time (a semaphore per host in `adapters/http.py`), their starts at least
  the 1 second floor apart.
- **Back to spacing on any sign of trouble.** Any retry, wait the server asks for or
  refusal puts every key on the host back to its 125 second gap, one request at a time
  and at least 2 seconds apart, for the rest of the run; holds still apply to every key.
- One address, the project User-Agent and the once-a-day full fetch Eco-Movement
  recommends are unchanged. The whole dataset (57 requests; ubitricity's 14 the most for
  one token) fits within each token's hourly allowance, so the group should take about a
  minute and the whole fetch about 12 minutes, set by Roam and char.gy (estimates).

### Review, 13 November 2026: the fall back to spacing, corrected and made visible

A review of the client found that the rules above were not fully kept at the moment a
host's keys go back to spacing. None of these changes the owner's decisions; each makes
`adapters/http.py` do what they already say, and tests now cover each one.

- **The allowance still counts after the fall back.** A key that had sent requests close
  together and then went back to its 125 second gap was no longer counted against its
  hourly allowance, so in a test 28 requests close together followed by trouble became
  57 requests to one endpoint in an hour. The allowance is now kept in both modes.
- **A wait is seen by a request already waiting for its turn.** A request waiting the
  second after another one's start was still sent if a different key's answer asked for
  a wait in that second. Each wait is now followed by a second look.
- **One request at a time starts once the earlier ones have ended.** The first request
  after the trouble could start while up to four sent before it were still on their way.
  It now waits for them, and the host's 2 seconds after the last.
- **A Retry-After on any answer is kept**, including an answer that is not tried again,
  such as a refusal of the first request to a host or an HTTP 200.
- **Every retry is in the run's logged problems**, with the HTTP status or the kind of
  connection error and any wait the server asked for, and so is the moment a host's
  keys go back to spacing. Until now a retry left no trace.

What the run logs show (GitHub Actions logs of the fetch job, read 12 November 2026): the
runs of 29 October 23:01 UTC and 30 October 04:18 UTC fetched all 22 networks within
their allowance in about 1 minute 16 seconds. In the run of 30 October 10:45 UTC, and in
the runs of 4 and 12 November (the others were not read, but 31 October to 4 November all
took about 31 minutes rather than 17), one request to open-chargepoints.com was tried again
within the first 5 to 15 seconds, so every network went back to its 125 second gap and
ubitricity's 13 pages took about 28 minutes. No published limit was passed: spacing is
the stricter of the two. Why those requests were tried again is unknown, because the
logs of those runs do not say; the next daily run after this change will.

What the first runs after the change show (read 14 November 2026): the answers are HTTP
429 with no wait named. In the daily run of 14 November, 4 of 27 tariffs requests were
answered that way and none of 37 locations requests: one within the allowance, the
seventh tariffs request in 8 seconds, and three after the fall back, with requests one
at a time and each key 125 seconds after its last. In five hourly status refreshes on
13 November, 1 of 116 statuses requests was, the first request of its run. Each was
answered when sent again. Every key was within its recorded limits, so the reason is
unknown; each case is a dated finding in the network's operator file.

### Amendment, 15 November 2026: an HTTP 429 that names no wait slows only its key

The first runs that logged retries showed what had put every Eco-Movement network back
to spacing since 30 October: HTTP 429 answers from open-chargepoints.com with no
Retry-After and no rate limit header. In the daily run of 14 November 2026, 4 of 27
tariffs requests were answered that way and none of 37 locations requests; one came
while requests went close together and three while they went one at a time, each key
125 seconds after its last. Every token was within its published limits and each
request was answered when sent again. Going back to spacing did not stop them, and made
the fetch about 31 minutes rather than 17. The project asked the repository owner, with
three choices (ask Eco-Movement and change nothing, leave it, or slow only the token
that got the answer). The owner chose on 15 November 2026 to slow only that token
(`slow_only_refused_key` within `limits_as_allowance` in each operator file).

- **Only an HTTP 429 that names no wait**: no Retry-After, no rate limit header saying
  no requests are left, and none saying when they come back. That key alone goes back
  to its 125 second gap for the rest of the run, and its request is tried again after
  it. The other keys keep their allowance, and the host still gets at most 5 requests at
  once, started at least 1 second apart. The key's allowance still counts every request
  it sent.
- **Everything else is unchanged.** A 429 that names a wait, an HTTP 5xx, a connection
  error, a refusal and a rate limit header saying none are left still put every key back
  to its gap, one request at a time, for the rest of the run, and any wait asked for
  still holds every key.
- **Only where every operator on a host records it**, inside `limits_as_allowance`
  (registry check). It changes nothing on any other host.
- The retry and the slowed key are said in the run's logged problems, so each daily run
  shows how many tokens were slowed.

## Prices

- `pipeline/pricing.py` is the only way prices are shown: pounds and pence, GBP tariffs
  only. Other currencies show as "Price unknown" with the reason, and are never
  converted. Regulation 10(6)(d)(iv) describes the price in reference data as "the price
  in pence per kilowatt hour".
- VAT is added only when every component that costs something states it; otherwise
  prices are shown as published, which OCPI defines as excluding VAT, and marked
  "excluding VAT, VAT not stated". Sums use exact decimal arithmetic, so half pennies
  round up. Reservation fees are not shown as charging prices.

### Amendment, 22 October 2026: VAT added where a feed gives none

- The owner asked for every price on the map to include VAT, so prices can be compared.
  OCPI 2.2.1 reads a price with no VAT rate as having no VAT, but VAT on public charging
  in the UK is at the standard rate of 20%. In the daily run of 22 October 2026, 10 of the
  12 operators fetched gave a rate on their prices; char.gy and Clenergy EV gave none.
- char.gy's own pricing page gives each price 20% above its feed (39p against 32.5p).
  Clenergy EV's website gives no charging prices, but 120 of the 126 prices per kWh in
  its feed come to a whole penny, to within 0.02p, once 20% is added (0.4167 becomes 50p);
  only 23 are whole pence as published. That reading is inferred and needs confirming.
- So the owner's decision is recorded per operator in `vat_not_stated` (decided, basis,
  evidence and `add_percent`). Where it is recorded, `pipeline/pricing.py` adds that rate
  to every price component that gives no VAT rate; a component with its own rate keeps
  it. The price says "including VAT, with VAT at 20% added by this project where the
  operator's feed does not state it", and a minimum charge has the rate added too. A
  tariff follows the decision of the operator whose feed published it, so a related
  operator's tariff (ADR 0020) follows its own file. The tariffs are published unchanged.
- Without a decision nothing changes: such prices are shown as published and marked
  "excluding VAT, VAT not stated". Only the owner adds a decision.
- The transparency page shows each decision in the operator's row, dated findings in
  both operator files, and a "VAT in prices" section on what was seen across operators.
- A last good copy kept from before the decision (ADR 0018) keeps its prices until the
  operator's next good fetch.

### Amendment, 23 October 2026: stated VAT read as already in the price

- BrightGreen's feed gives every price with VAT 20 and also a `price_display` field, not
  in OCPI 2.2.1, equal to the price as written: price "0.59", VAT 20 and price_display
  "£0.59" (12 of 12 tariffs on 23 October 2026). Read as OCPI says, that is 70.8p per kWh
  including VAT, while the display price shows 59p. Which one drivers pay is not stated.
- The owner decided the prices are read as the display price shows them. The decision is
  recorded per operator in `vat_in_price` (decided, basis, evidence). Where it is
  recorded, `pipeline/pricing.py` adds nothing to a price component that states its VAT,
  and the price says "including VAT, read as the operator's display price shows it"
  (since 29 October 2026, "including VAT, reading the VAT rate the feed states as already
  in the price", so the words also fit feeds with no display price). A
  component that gives no rate is still marked "VAT not stated"; this decision never
  supplies a rate. A minimum charge is read the same way.
- An operator cannot record both `vat_in_price` and `vat_not_stated`. The tariffs are
  published unchanged, the transparency page shows the decision in the operator's row and
  in its "VAT in prices" section, and only the owner adds one.

### Amendment, 29 October 2026: Eco-Movement networks

On 29 October 2026 the owner recorded `vat_not_stated` at 20% for five networks on
Eco-Movement's PCPR API (Allego, Blink Charging, evpoint, Lidl and RAW Charging), whose
prices give no VAT rate and come to whole pence once 20% is added, and `vat_in_price` for
three (Pod, ESB Energy and ESB ecars), whose prices state VAT 20 but are all whole pence as
published. Both readings are inferred from the figures and recorded as findings in each
operator file. The words a `vat_in_price` price carries were made general, as these feeds
have no display price.

### Amendment, 14 November 2026: Pod's VAT added

On 14 November 2026 the owner withdrew Pod's `vat_in_price`. Pod's app showed 44p per kWh
that day for a 7 kW connector whose tariff in the feed gives 0.37 with VAT 20, and 0.37 with
20% added is 44.4p, so Pod's prices exclude VAT as OCPI 2.2.1 says. Its stated VAT is now
added like any other feed's. Whole pence as published was not enough to show that VAT was
already in a price: the decisions for ESB Energy and ESB ecars still rest on that reading and
need confirming by each network.

### Amendment, 14 November 2026: whole pence

The same day the owner decided that every price including VAT is shown to the whole penny,
half pennies rounding up, for every network, as drivers are charged whole pence: Pod's 0.37
with VAT 20 shows as 44p, as its app does, not 44.4p. pipeline/pricing.py rounds the sum after
VAT is added, or the price as published where `vat_in_price` reads the VAT as already in it.
Where a feed rounds its prices without VAT to whole pence, two prices with VAT can fit (0.38
could be 45p or 46p), and the nearer is shown, which can be a penny out. A price whose VAT is
not stated is shown as published, to the tenth of a penny, as it is not what drivers pay.

### Amendment, 15 November 2026: shorter price wording

With the shorter details screen (ADR 0033) the owner asked for the price wording to be
shortened too. The meaning is unchanged:

- A price with VAT added under `vat_not_stated` says "including VAT (20% added by this
  project)", and its minimum charge the same. It still says so in the price; why the rate
  was added stays on the transparency page and in the operator file.
- A price read under `vat_in_price` says "including VAT (read as already in the feed's
  price)".
- A start date that had passed when the tariff was read is left out of when a price
  applies: bp pulse's tariffs, for example, all start on 23 October 2025, and its prices
  read in November 2026 said "65p per kWh from 23 October 2025". The element then counts
  as applying at any time, so its label on the map no longer says "from 65p", and a later
  element of the same tariff no longer applies, as OCPI 2.2.1 uses the first that matches.
  The day read is the day in the UK. A start date still to come is shown as before. The
  tariffs are published unchanged.

### Amendment, 16 November 2026: midnight to 23:59 is all day

After the change above, every Shell Recharge label on the map still said "from 89p",
because its tariffs apply "from midnight to 23:59" every day. The owner decided on 16
November 2026 that this is all day. A time of day from midnight to 23:59 is now read as no
time limit, as midnight to midnight already was: it is left out of the price wording, the
price counts as applying at any time, and its label no longer says "from". Other
conditions on the same element (a day of the week, a duration) are kept. On the live data
of 16 November 2026 this also applies to ChargePoint, ESB ecars, ESB Energy, evpoint, Mer
UK and RAW, which give the same times. Other times, such as midnight to 23:58 or 07:00
to 23:59, are said as before. The tariffs are published unchanged.

### Amendment, 21 November 2026: one price when every hour costs the same

Go Zero's tariffs, first fetched on 20 November 2026, each give two energy prices, 22:00 to
06:00 and 06:00 to 22:00 every day, at the same price. The details said "66p per kWh from
22:00 to 06:00, 66p per kWh from 06:00 to 22:00 including VAT" and the map label said
"from 66p", which suggests the price can be higher. The owner decided on 21 November 2026
to show one price when a tariff costs the same at every hour. Tariff elements are now read
as one price with no time when all of these hold: every element gives exactly the same
price components (kind, price, VAT figure and step size); no element has a condition other
than a time of day; each applies on every day of the week; and their times together cover
every minute of the day, a time that ends before it starts running past midnight. Go Zero's
prices then read "66p per kWh including VAT", the price counts as applying at any time, and
the label no longer says "from". Anything else, such as a different price at night, a gap
of an hour, weekdays only or a limit on energy, is said as before. In the fixtures only Go
Zero's prices change; a sample of 42 published locations from the 13 networks with "from"
labels on 20 November 2026 showed no change. The tariffs are published unchanged.

### Amendment, 28 November 2026: an asterisk for VAT this project added

The owner said "(20% added by this project)" cluttered each price line and gave too much
detail, and asked for an asterisk or similar instead. A price with VAT added under
`vat_not_stated` now says "including VAT*", and so does its minimum charge. A charger's
details give one footnote under its charge points: "* 20% VAT added by this project: the
feed does not state VAT." The footnote is worded by `pipeline/pricing.py`
(`vat_footnote`) and published with the location (`vat_note`), only where a price there
carries the asterisk; if two rates were ever added at one location it names both. The
price still says VAT was added, as this record requires, with the reason one line away;
why the rate was added stays on the transparency page and in the operator file. The
other notes, "(read as already in the feed's price)" and "(excluding VAT, VAT not
stated)", are unchanged.

### Amendment, 1 December 2026: prices by time laid out like opening hours

The owner asked (1 December 2026, on Tesla's prices) for the map to show the price for now
rather than the lowest, and for prices that change through the day to be set out like
opening hours rather than in one long sentence.

- An element with no conditions after elements that already give each of its kinds of
  charge at every minute of the week, limited only by time of day and day of the week,
  never applies under OCPI 2.2.1 (the first matching element is used). It is left out
  rather than shown as the price "otherwise", so it no longer stops the label working out
  the price for now (ADR 0026). Where the times leave any gap it is still shown.
- When the energy price depends only on time of day and day of the week, covers every
  minute of the week and has more than one price, it is set out one line per time: a line
  for each run of days with the same prices ("Every day:", "Weekdays:", "Saturday:"), then
  "08:00 to 18:00: 78p per kWh" for each time, neighbouring times at the same price joined.
  Other charges follow on lines starting "Plus", and the VAT note comes last ("Prices
  including VAT*"). The details screen keeps the line breaks. Prices with gaps, a single
  price, or other conditions keep the sentence.
- A charge that is zero for a first stretch and then priced under the same other conditions
  (Tesla's congestion fee, free for its first 5 minutes) says "after the first 5 minutes".

### Amendment, 2 December 2026: prices with no VAT figure read as including VAT

Qwello's feed and tariff file give no VAT figure, and its guide and tariff page do not say
whether prices include VAT, so its prices were shown as published and marked "VAT not
stated". The owner checked Qwello's public map for a UK site on 2 December 2026: it showed
drivers the same price per kWh and per minute, and the same overnight cap, as the tariff file.

- The owner decided that Qwello's prices that give no VAT figure already include VAT. The
  decision is recorded per operator in `vat_unstated_in_price` (decided, basis, evidence).
  Where it is recorded, `pipeline/pricing.py` adds nothing to a price component that gives
  no VAT figure, and the price says "including VAT (read as already in the feed's price)",
  the same words as under `vat_in_price`. A component that states its own VAT has it added,
  as OCPI 2.2.1 says. A minimum charge is read the same way.
- Such a price keeps the figure as published, to the tenth of a penny, rather than the whole
  penny of the 14 November amendment (owner, 2 December 2026): it is the price the operator
  shows drivers, so Qwello's 32.5p per kWh stays 32.5p rather than 33p. The whole penny
  still applies to every other price including VAT.
- An operator cannot record `vat_unstated_in_price` with `vat_in_price` or
  `vat_not_stated`. The tariffs are published unchanged, the transparency page shows the
  decision in the operator's row and in its "VAT in prices" section, and only the owner adds
  one.

### Amendment, 29 December 2026: a price that changes nothing is said once

The details of all 180 of Mer UK's sites gave one price seven times, once for each day of
the week ("65p per kWh on Monday for the first 24 hours, 65p per kWh on Tuesday ..."), and
ESB Energy's said "92p per kWh on Monday after 6397 seconds, otherwise 92p per kWh". This
applies the owner's decision of 21 November 2026 (one price when every hour costs the same)
to those shapes. It changes wording, never a price:

- A price is left out when another part of the tariff covers every case it does at the same
  price (amount, VAT figure and step size) and nothing at another price comes between them,
  so the driver pays the same with or without it (`without_repeats` in
  `schema/overlaps.py`, used until now only under ADR 0043).
- Neighbouring parts that differ only in their days of the week are read as one part for all
  of those days (`days_joined`).

Mer UK's price then reads "65p per kWh for the first 24 hours including VAT", and an ESB
Energy tariff with a day and a night price is laid out like opening hours, so its map label
gives the price for now instead of "from". Two parts at different prices that contradict
each other are still both said. In the site files of 28 December 2026 the wording changes at
405 sites of five networks (Mer UK, ESB Energy, ESB ecars, Evolt and Pod), besides
Shell Recharge tariffs that ADR 0043 already covers, and the lowest and highest price of
every tariff stay the same. The tariffs are published unchanged.

## Security

- `SECURITY.md` asks for private reports through GitHub's private vulnerability
  reporting. `site/.well-known/security.txt` follows RFC 9116 and lists the report form
  first and `SECURITY.md` second, because private reporting must be switched on by hand
  (GitHub's public API showed it off on 2026-10-08), and `SECURITY.md` gives a fallback
  route. A test fails 30 days before its Expires date.
- security.txt only works at the top of a domain, so a GitHub Pages project site needs a
  custom domain or a `<user>.github.io` repository. Publishing with
  `actions/upload-pages-artifact@v4` drops dot folders; use v5 with
  `include-hidden-files: true`.
- `.github/dependabot.yml` sets weekly grouped updates for uv and GitHub Actions. Settings
  that must be switched on by hand are listed in `docs/GITHUB_SETTINGS.md`.
- Privacy questions and data corrections use issue forms that warn issues are public.
- Keys are only sent over https; the registry rejects plain http feed URLs for operators
  that need a key, and the client refuses to send one. Anything a server sends back
  (headers, links, bodies, error text and logged issues) has the key removed before it
  is saved or shown, in case a server echoes it.
- Run logs are checked against a fixed list of fields before the transparency page uses
  them, and each log must be named after its operator.
- CI checks the locked dependencies against known vulnerabilities with pip-audit, because
  Dependabot alerts may not read `uv.lock`.

## Owner's privacy

- The owner's name, location and places they use were removed from every file. Synthetic
  test data now uses an obviously made-up place (Exampletown, 52.0, -1.0).
- Jolt's published key was replaced in the blueprint's example command by
  `$JOLT_API_KEY`, so no key value is in the current files. It remains in git history,
  and a test checks that no tracked file contains a key-shaped value again.
- The repository URL lives in one place (`pipeline/project.py`), plus security.txt and
  the issue forms, so it is easy to change if the repository moves.
- Removing text from the current files does not remove it from git history or from the
  GitHub account name. That decision is the owner's.
