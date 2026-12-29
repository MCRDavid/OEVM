# 0045: A page of DfT's statistics on public chargers

Date: 2026-12-29. Status: accepted. The repository owner approved the page on 29 December 2026, from a
preview.

On 29 December 2026 the repository owner asked for useful statistics from the government's pages
on EV charging to be used on the site. The Department for Transport (DfT) publishes how many
public chargers the UK has, by month, area, speed and kind of place, as spreadsheets on GOV.UK
under the Open Government Licence. The owner also asked for great care with anything public that
names another organisation: facts only, nothing implied.

## Decisions

- **One page, apart from the map.** `uk-charging-in-numbers/` shows DfT's figures and says first
  that they are DfT's and not this map's. They have their own file, `data/dft-statistics.json`.
  They are never mixed with operator data, and the page does not compare the two counts. (Later
  the same day the owner asked for a comparison: it has its own page, ADR 0046.)
- **DfT's notes come with its figures.** They say, for example, that about 1,200 of the chargers
  added in November 2026 were a correction to one operator's data. Notes on the dates shown are
  always in view, word for word, in quotation marks and marked as DfT's. New notes appear with new
  figures, without anyone here rewording them.
- **Only GOV.UK is read.** DfT names Zapmap as its source for charger figures, so the page credits
  both. Zapmap's own site is never read: its terms do not allow automated reading.
- **Read once a day, in Fetch daily.** File addresses change with each release, so
  `pipeline/dft.py` asks the GOV.UK Content API for the two pages that list the tables and
  downloads a spreadsheet only when its address is new. That is two requests on most days, at least
  2 seconds apart, against a published limit of 10 a second, with no retries. DfT publishes at
  9:30am and the fetch runs early in the morning, so new figures show the next day.
- **Trouble never empties the page.** Each table must have the columns and rows expected, and must
  not end earlier than the copy already held. Otherwise that table keeps its last copy, the run
  gives a warning, and the page still shows each figure's own date. A copy in the repository is
  the last resort, so the page is there from the first deploy.
- **What is worked out here** is only the change over a year and the shares by speed. Vehicles for
  each charger are DfT's own figures.
- **Chargers from 1 January 2025.** DfT's earlier counts of chargers are, in its words,
  "indicative only", and its counts of devices measure something else.
- **DfT's names for speeds** are used on this page, each with its power.

## Consequences

- If DfT changes a table's layout or a file's name, that table stops updating until
  `pipeline/dft.py` is changed. The warning in the Fetch daily run is the sign.
- Notes DfT writes in future will appear without being read here first. They are official text
  under an open licence, quoted and credited.
- Tables by council area (EVCI0102) can be read with the same code.
