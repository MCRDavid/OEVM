# CLAUDE.md

## What this is
Open map of UK public EV chargers from operator open data (Public Charge Point Regulations 2023,
reg 10, OCPI 2.2.1). Static site on GitHub Pages; Python pipeline on GitHub Actions. A personal,
experimental, AI-assisted learning project (see DISCLAIMER.md). The brief is docs/BLUEPRINT.md;
decisions are in docs/adr/.

## Commands
- Lint: uv run ruff check . && uv run ruff format --check .
- Test: uv run pytest -q (add -n auto to use every core, as CI does)
- Validate registry: uv run python -m pipeline.registry --validate
- Validate plan providers: uv run python -m pipeline.plans --validate
- Offline pipeline: uv run python -m pipeline.run --fixtures
- Map files from fixtures: uv run python -m pipeline.run --fixtures --publish build (never site/)
- Feed health page: uv run python -m pipeline.run --fixtures --log-dir logs --publish build, then
  uv run python -m pipeline.status --runs logs --out build --map build/data/locations.geojson
- One live page (sparingly, enabled operators only): uv run python -m pipeline.run --live chargy --max-pages 1
- Status refresh from fixtures (after the map files): uv run python -m pipeline.refresh --fixtures --map build --out build,
  then its status files for the site: uv run python -m pipeline.live_site --map build --live build
- Daily run (workflows only, not locally): uv run python -m pipeline.run --live all --log-dir logs --publish build
- After adding a council area's notes (areas/<name>.md): uv run python -m pipeline.council_areas
  --boundaries <geojson> --checked <date> (source in DATA_LICENCES.md; by hand, never in a workflow)
- DfT's statistics (the Fetch daily workflow only, or by hand to renew the committed copy): uv run python -m pipeline.dft --out pipeline/data/dft-statistics.json
- This map's own statistics (after the map files): uv run python -m pipeline.our_statistics --map build --out build/data/our-statistics.json
- Status refresh (the Refresh statuses workflow only, not locally): uv run python -m pipeline.refresh --live all
- Believ's one-off map read (the Read Believ's map workflow only, not locally): uv run python -m pipeline.believ_map --out believ-copy
- After changing a model: uv run python -m schema.export (CI runs it with --check)
- After changing operators/*.yaml: uv run python -m pipeline.transparency (CI runs it with --check)
- After changing the notice in docs/PRIVACY_AND_COOKIES.md: uv run python -m pipeline.privacy (CI runs it with --check)
- When the search box's places are updated (by hand, never in a workflow): uv run python -m pipeline.places
  --code-point <zip> --open-names <zip> --northern-ireland <geojson> --checked <date> (sources in DATA_LICENCES.md)
- Secret scan and file checks: uv run pre-commit run --all-files
- Dependency audit: see the pip-audit and npm audit steps in .github/workflows/ci.yml
- Map page: npm ci, then uv run python -m pipeline.run --fixtures --publish build and
  uv run python -m pipeline.build_site --out build (add --offline-style for tests)
- Front-end and Worker tests: npm test; browser tests and Lighthouse: CHROME_PATH=<chrome> uv run pytest -q -m e2e

## Where things live
- schema/models.py: Location, EVSE, Connector, Tariff, Provenance. schema/operator.py: registry file model.
- adapters/http.py: polite client. adapters/ocpi_221/: paging and OCPI conversion. adapters/replay.py: fixtures.
  adapters/jolt.py, adapters/monta.py, adapters/osprey.py, adapters/qwello.py and adapters/roam.py:
  custom adapters (pipeline/run.py CUSTOM_ADAPTERS).
  Monta asks for a token (auth client_credentials), skips sites its server cannot send and drops each
  record's owner. Osprey asks for a username and password (auth basic) and sends both modules as two
  lists in one response. Roam gives its OCPI 2.1.1 connectors their 2.2.1 names. Qwello's own JSON
  becomes OCPI 2.2.1; its prices come from the one file its tariff page reads.
  adapters/sent_copy.py: reads a copy an operator sent (sent_copies/<id>/, gzipped as received; ADR 0029).
  adapters/believ.py: reads the copy of Believ's public map (read_copies/believ/, map_copy, ADR 0041);
  pipeline/believ_map.py makes that copy, run only by the Read Believ's map workflow.
  adapters/connected_kerb.py: custom adapter for Connected Kerb's CPMS Public API (charging
  pools read as locations, paged by page and limit, stepSize read as step_size).
  adapters/eco_movement.py: Eco-Movement's PCPR API (adapter eco_movement_pcpr), ocpi_221 with pages of
  1000; one token per network, each keeping its limits as an hourly allowance (limits_per_key and
  limits_as_allowance), at most 5 requests at once to the host.
- pipeline/registry.py, pipeline/run.py. operators/*.yaml: one file per operator.
- pipeline/pricing.py: the only way prices are shown. pipeline/tariffs.py: price per connector.
- providers/*.yaml: charging plans from providers' own pages (schema/provider.py, pipeline/plans.py,
  ADR 0016, providers/README.md). Plans only where the provider's terms allow reuse; never
  estimate a price. Permission requests to the others are tracked in providers/README.md;
  their own_networks' site details say their plans cannot be shown (ADR 0016). A plan for some
  chargers only reaches the map only through charger_tariffs (exact feed tariff ids, cons[].plans).
- pipeline/transparency.py: site/transparency/. pipeline/publish.py: map files; schema/published.py.
- pipeline/geography.py and pipeline/data/: whether a point is in the UK (Natural Earth outlines).
- pipeline/access.py: names that mark a location private or restricted, hidden unless asked (ADR 0023).
- pipeline/status.py: feed health page, with a green, yellow, red or grey circle per operator;
  a switched-off network covered by other feeds shows their colour (covered_by, ADR 0039).
  schema/runlog.py: run log format. pipeline/health.py: figures.
- pipeline/documents.py: disclaimer, data licences, security, data guide, report and findings pages, written by build_site.
  GET_THE_DATA.md: how people get the data from operators themselves, with our own files last;
  it lists every network switched on by how to get it, and a test checks the list.
  findings/: blog-style findings posts, one dated Markdown file each (naming rules in pipeline/documents.py).
  findings/README.md is the top of the findings page: a new post needs a link there under "Posts by
  subject" (a test checks), and its dated main points are brought up to date when they change.
- pipeline/networks.py: networks/ (what every network charges, side by side) and a page for each
  network with checked notes in networks/<operator id>.md, written by build_site from the map
  files (ADR 0042). Add a page by adding its notes, a few at a time, never one for every network
  at once; the owner reads each notes file before it is merged.
- pipeline/council_areas.py: areas/ and a page for each council area with checked notes in
  areas/<name>.md, written by build_site from the map files (ADR 0047). A charger is in an area by
  its coordinates and pipeline/data/council-areas.json (ONS boundaries, made again by hand after
  adding a notes file). A few areas at a time; the owner reads each notes file before it is merged.
  Areas are never ranked, and DfT's count is shown beside ours with why they differ.
- pipeline/dft.py: DfT's statistics on public chargers, read from GOV.UK once a day by fetch-daily
  (ADR 0045) into data/dft-statistics.json; the committed copy in pipeline/data/ is the last resort.
  read_ods, GovUk and Spec can read other DfT tables. pipeline/uk_numbers.py: the
  uk-charging-in-numbers/ page. DfT's figures are never mixed or compared with operator data,
  except its count beside ours on each council area page (ADR 0047), and its notes on them are
  always shown, word for word.
- pipeline/our_statistics.py: this map's own statistics (ADR 0046): chargers, speeds, statuses and
  typical prices for each network, one record a day, added by fetch-daily to data/our-statistics.json.
  No day is ever dropped. The copy in pipeline/data/ is a safety copy: renew it now and then from
  the live file, never by hand.
- pipeline/project.py: repository URL (also in site/index.html, site/.well-known/security.txt,
  .github/ISSUE_TEMPLATE, relay/worker.js and ocpi/worker.js).
- pipeline/seo.py: what search engines and link previews read: each page's description, canonical
  address (SITE_URL in pipeline/project.py, copied in the head of site/index.html), Open Graph tags,
  the map's schema.org Dataset and sitemap.xml (written by build_site). No robots.txt: crawlers
  read one only at the top of the host. site/assets/share.png is the link preview picture.
- site/index.html, site/assets/: the map page. pipeline/build_site.py: build folder with MapLibre.
  site/assets/js/labels.js: the cheapest price drawn above each map point (ADR 0026).
  site/assets/js/times.js: prices for now or a picked time, from the weeks that
  pricing.week_prices and tariffs.week_bands work out (schedules in the map file, ADR 0026).
  site/assets/js/plans.js and calculator.js: plans, the cheapest way to pay and the subscription
  calculator (ADR 0016); rates.js: a visitor's own rates; cards.js and cardform.js: a
  visitor's own cards, with prices or a percentage off per network (both ADR 0035).
  site/assets/js/places.js and placesearch.js: the search box; postcodes and places are matched in
  the page against site/assets/places.json (pipeline/places.py, ADR 0044), so what is typed is
  never sent, stored or put in the address. Never swap it for an outside search service.
  site/assets/js/live.js: status counts on the details screen, and the status file read for the
  charger that was opened (data/live/, ADR 0032); the time shown is when the feed was read.
- Statuses between daily fetches (ADR 0032: refreshed hourly, served from the site, shown on the
  details screen only). pipeline/live_snapshot.py, schema/live.py: snapshots per operator.
  pipeline/refresh.py: the status refresh, run each hour by refresh-statuses; it never reads a tariff
  or changes the map files, and never asks a host before its gap has passed since the last run
  (--last-run-ended, or the daily fetch's whole job limit after the map files were made).
  adapters/statuses.py: statuses alone (Eco-Movement's statuses endpoint; other feeds statuses_only).
  pipeline/live_site.py: the status files the site serves (data/live/), only statuses newer than
  the map files and only for locations on the map. proxy/: the Worker of ADR 0015, not deployed.
- ocpi/: OCPI 2.2.1 credentials handshake Worker (oevm-ocpi, ADR 0025). One Durable Object holds
  the connection's tokens; the daily run will read the operator's token from it. Cloudflare
  deploys ocpi/ from main (ocpi/wrangler.toml; owner's steps in docs/GITHUB_SETTINGS.md, section 11).
  Tests: tests/js/ocpi.test.js and tests/test_ocpi_worker.py.
- .github/workflows/: ci, fetch-daily (calls deploy), refresh-statuses (calls deploy),
  deploy (Pages from main, with the newest statuses), keepalive.
  pipeline/refresh_runs.py: the refresh stops while a fetch or another refresh has not
  finished, and both keep every host's gap since the last run that asked feeds ended.
  The relay Worker's timer starts fetch-daily, and refresh-statuses at half past each hour;
  GitHub's schedule is a backup for fetch-daily only, and pipeline/daily_runs.py lets only
  the first each day fetch and records runs (ADR 0024).

## Hard rules
- Never commit or print secrets. Reference keys by secret_name only, even keys an operator publishes.
- Never call live feeds in tests. Use tests/fixtures.
- Never label a charger "Free" unless price_state == free_confirmed.
- Never overwrite operator data with OSM, Open Charge Map or user reports. Record bad values as unknown.
- Status wording: neutral, dated, evidenced. No claims that anyone broke the law.
- British English. No em dashes. Write "unknown" or "needs testing" rather than guessing.
- Only use feed URLs with a known source; record the source in the operator file.
- One issue per change; small PRs; never push to main.
- No personal details of the owner anywhere: no name, location or places they use.

## Prices and rate limits
- Show prices only through pipeline/pricing.py: pounds and pence, GBP tariffs only. Never convert
  currencies; other currencies show as "Price unknown".
- Show a price including VAT to the whole penny, half pennies up (owner, 14 November 2026,
  ADR 0003); a price whose VAT is not stated keeps its tenth of a penny.
- Add VAT to a price whose feed gives no VAT rate only where the operator file records the
  owner's decision in vat_not_stated, at its rate, saying so in the price ("including VAT*" with
  one footnote, ADR 0003); never add one yourself.
  Read a stated VAT rate as already in the price only where the owner recorded vat_in_price.
  Read a price with no VAT figure as already including VAT, shown as published to the tenth of
  a penny, only where the owner recorded vat_unstated_in_price (ADR 0003, 2 December 2026).
- Never go below 1 second between requests to a host, or below any limit in an operator's
  rate_limit.limits plus a 1 second margin. Record each published limit with its publisher, an
  exact quote, source URL and date; tests enforce these rules. Never run two fetches that use the same host in parallel,
  except operators that all record limits_per_key, which the owner decided on 29 October 2026 may be
  fetched together, taking turns: still one request at a time to the host, at least 2 seconds apart.
- Operators on one host share its gap. Keep the gap per key only where the operator file records
  the owner's decision in limits_per_key, with every operator on that host agreeing; the host still
  gets one request at a time, at least 2 seconds apart. Never add one yourself.
- Exception decided by the owner on 29 October 2026 (ADR 0003): where every operator on a host also
  records limits_as_allowance with the same at_once, each key keeps its published limits as an
  allowance rather than a spacing (one request in hand in each limit's period plus the margin,
  each request at least 2 seconds after the key's last one finished), and the host gets at most
  at_once requests at the same time, started at least 1 second apart. Any retry, wait the server
  asks for or refusal puts every key back to its gap, one request at a time. Never add one yourself.
- Exception decided by the owner on 15 November 2026 (ADR 0003): where every operator on a host
  records slow_only_refused_key in limits_as_allowance, an HTTP 429 that names no wait (no
  Retry-After, no rate limit header saying none are left or when they come back) puts only the
  key that got it back to its gap; the others keep their allowance. Never add one yourself.
- Exception decided by the owner on 22 October 2026 (D1 in ADR 0025): in answer to an
  operator's own credentials call, the OCPI handshake Worker may overlap the daily pull, closer
  than the operator's gap, by up to three requests (two for a renewal). Nothing else may.
- Record spec differences, data quirks and access issues as dated findings in the operator file,
  in neutral words, then regenerate the transparency page.
- Record every access request, follow-up, reply and check as a dated step in engagement.log
  (see operators/_template.yaml); saved replies go in evidence/<id>/ with names and addresses removed.

## Words (ADR 0031, amended 29 December 2026)
- Speeds: standard (3 to under 8 kW), standard plus (8 to under 50), rapid (50 to under 150),
  ultra-rapid (150 or more). Never "slow" or "fast" as a name, except in a published tariff or plan name.
- "Charger" for what charges one vehicle at a time (OCPI EVSE), "location" or "site" for the place.
  Never count "charge points"; "charge point operator" and the regulations' name stay.

## Data licences (DATA_LICENCES.md)
- Apache-2.0 covers our code only. Never apply it, or any other licence, to data. Data keeps its source's licence.
- Every record keeps its provenance. Every source gets attribution and a row in DATA_LICENCES.md.
- Never use operator logos or suggest any operator or public body endorses the project.
- Show an EVSE status that is not an OCPI 2.2.1 value as anything but unknown only when the
  operator file records the owner's decision in nonstandard_statuses; never add one yourself.
- Never keep locations whose OCPI publish flag is false. Keep ones with no flag only when the
  operator file records the owner's decision in missing_publish_flag; never add one yourself.
- Map only locations whose coordinates are genuinely in the UK (pipeline/geography.py, ADR 0017).
- Correct coordinates only where the operator file records the owner's decision in
  swapped_coordinates, and only obvious latitude/longitude swaps or missing longitude minus signs (ADR 0013); show and record each one.
  A point that is inside the UK as published moves only if the owner names it in sign_missing.
- Work out an AC connector's power from a voltage other than the one published only where the
  operator file records the owner's decision in line_to_line_voltage (ADR 0031), only for that
  exact voltage and only when the feed gives no power figure; never add one yourself.
- Read an AC connector that gives no number of phases as single or three phase only where the
  operator file records the owner's decision in assumed_ac_phases (ADR 0031), only for the exact
  power_type values it names, saying so; never add one yourself.
- Switch an operator on only after reading its own terms and filling in its licence section.
  An operator's own API with no terms of its own, including the interface behind its public
  map, may be used without asking; general website or app terms do not count, data or API
  terms still go to the owner (owner, 20 December 2026, ADR 0040).
- Price a connector from another operator's tariff only where the operator file records the
  owner's decision in tariffs_from, only by exact tariff id, never by name (ADR 0020); never add one yourself.
- Hide a location as private only by the phrases in pipeline/access.py, and as taxi-only only
  where the operator file records the owner's decision in nonstandard_parking_restrictions
  (ADR 0023); never add one yourself. Hidden locations stay in the data and are listed on the
  feed health page.
- Where a provider's terms keep its prices off the map, say paying it directly is cheaper only
  through cheaper_direct in providers/<id>.yaml (ADR 0034): own words, never a price or a quote
  from its pages, dated, and only where the feed shows the price at the charger.
- Show a tariff whose prices are all zero as "Price unknown" rather than "Free" only where the
  operator file records the owner's decision in zero_price_tariffs, by exact tariff id (ADR 0022); never add one yourself,
  except a tariff whose own name or description in the feed says it is a test, training, demo or trial
  tariff, which the owner decided on 20 December 2026 may be added by exact id, quoted, with a finding (ADR 0038).
- Show every price of a tariff whose elements give different prices with no conditions, as a
  range, only where the operator file records the owner's decision in untimed_price_elements
  (ADR 0036); otherwise only the first applies, as OCPI 2.2.1 says. Never add one yourself.
- Use the narrower of two parts of a tariff that can apply at the same time (67p from 16:00 to
  19:59 before 56p from 07:00 to 23:59), whatever order the feed lists them in, only where the
  operator file records the owner's decision in narrower_elements_first (ADR 0043,
  schema/overlaps.py); otherwise the first listed applies, as OCPI 2.2.1 says. Never add one yourself.
- Read Tesla's congestion fee (price component CONGESTION_TIME, restrictions min_vehicle_soc and
  min_congestion_threshold) only where the operator file records the owner's decision in
  congestion_fees (ADR 0025), shown as an extra; never add one yourself.
- Leave off another operator's copies of a network's locations (records under the network's own
  country and party codes) only where the network's operator file records the owner's decision in
  own_feed_over_copies, and only while its own locations are on the map (ADR 0027); never add one yourself.
- Show a switched-off network on the feed health page with the colour of other operators' feeds
  only where its operator file records the owner's decision in covered_by (ADR 0039), naming
  switched-on operators whose feeds carry its sites; never add one yourself.
- Leave off another operator's older records of a network's sites (records under the other
  operator's own codes, after the sites moved) only where the network's operator file records the
  owner's decision in own_sites_over_old_records, only the pairs it names by exact location id,
  checked by hand, and only while the paired own location is on the map (ADR 0037); never add one yourself.
- Show a copy of its data that an operator sent (sent_copies/<id>/) only where the operator file
  records the owner's decision in sent_copy (ADR 0029): kept exactly as received, dated when it was
  made, every status unknown, and said to be a copy wherever it is shown; never add one yourself.
- Show a copy read once from an operator's public map (read_copies/<id>/) only where the operator
  file records the owner's decision in map_copy (ADR 0041): kept exactly as read, dated when it was
  read, every status unknown; never read a whole map again without the owner; never add one yourself.
- Fetch through the relay (relay/worker.js) only when the operator file records the owner's
  decision in relay; only feeds that need no key; same User-Agent and rate limits; never
  rotate addresses or disguise the project. Cloudflare deploys relay/ from main (relay/wrangler.toml).
- The OCPI handshake Worker (ocpi/worker.js, ADR 0025) only answers an operator's credentials
  handshake and hands its token to the daily run behind OCPI_PULL_TOKEN. It never fetches
  locations, tariffs or statuses, never holds a GitHub token, never logs a token, retires each
  setup token by hash once it has registered, and keeps the project User-Agent and the
  operator's rate limits for its own calls, apart from the D1 overlap above. The daily
  run uses the addresses from the operator's latest handshake, never a fixed copy, and the
  operator file names that handshake as their source (D8). No operator's name in a Worker,
  route, object or subdomain name. An operator connected this way stays
  switched off until its terms are read.

## The site (docs/PRIVACY_AND_COOKIES.md)
- No analytics, ads, tracking or third-party files that set cookies or use storage.
- Text from feeds goes into the page as text only (textContent), never as HTML.
- Tests never contact the basemap (OpenFreeMap): use --offline-style.
- Nothing is stored on a visitor's device until they opt in; "Forget my settings" deletes it all.
- A visitor's own rates and cards (site/assets/js/rates.js and cards.js, ADR 0035) are used only
  in the page, marked as theirs: never sent, published, put in the address or treated as
  operator data. Starting a card from a listed roaming provider ticks its networks, never its prices.
- Every page shows the short disclaimer and links to the disclaimer, data sources, privacy notice
  and security policy pages. Footer links stay on the site; only "Source code" goes to GitHub.

## Security (SECURITY.md)
- Vulnerabilities, leaked keys and personal data are reported privately, never in public issues.
- Renew Expires in site/.well-known/security.txt before it lapses; a test fails 30 days ahead.
- Keys live in GitHub Actions secrets. Only a handshake connection's tokens live with the ocpi
  Worker, as Worker secrets and in its Durable Object (ADR 0025). Whoever can merge to ocpi/ on
  main can read them, so every change there gets a careful review.

## Adding an operator
Copy operators/_template.yaml to operators/<id>.yaml, pick an adapter, set secret_name, read the
operator's terms and fill in licence, then run the registry validator. Record a trimmed fixture with
--save-raw, add tests, add a row to DATA_LICENCES.md, the network to GET_THE_DATA.md and an evidence entry. The /add-operator skill
(.claude/skills/add-operator/SKILL.md) walks through each step, including when a key arrives.
