# 0046: This map's own statistics, kept for good

Date: 2026-12-29. Status: accepted, on the repository owner's request of 29 December 2026.

The repository owner asked for this map's own statistics to be saved over time, to show numbers and
charts like those on the page of DfT's figures (ADR 0045), and to compare the two sources. Until
now each daily fetch replaced the map files. The feed health page kept 30 days of locations for
each network, and GitHub keeps each run's files for 30 days, so older figures were lost.

## Decisions

- **One record a day, in one file.** After the map files are written, Fetch daily runs
  `pipeline/our_statistics.py`. It counts the day and adds it to `data/our-statistics.json`, which
  is published with the map files. Each day has, for each network: locations, chargers, chargers by
  speed and by status, and the typical site's prices by speed. It holds nothing about single
  locations.
- **No day is dropped.** Each run starts from the last run's file and the committed copy in
  `pipeline/data/`, and keeps every day in either. Where a date has two runs, the later one counts.
- **Trouble never shortens the record.** If a day cannot be counted, or the last file cannot be
  read, nothing is written over it: the last file is carried on and the run gives a warning. A
  missed day can be added for 30 days, from that run's files.
- **Chargers planned or removed are left out** of the totals, as in the findings, because DfT counts
  chargers reported as working. They stay in the counts by status.
- **Copies are marked.** A network whose fetch failed that day, or whose data is a copy it sent, is
  counted from that copy and marked so.
- **The first 30 days were rebuilt** from the files of the daily runs of 29 November to 28 December
  2026, before GitHub deleted them, with the same counting code.

## The page

- **`map-in-numbers/` shows the record**: chargers day by day, by speed and by network
  (`pipeline/our_numbers.py`). It says first that it counts this map and not the UK. Every day a
  network is added or leaves, or changes by 500 chargers or more, is listed, because most changes
  come from the data and not from new chargers.
- **DfT's totals are set beside ours there**, date by date. DfT's figures are for the first of a
  month, and each is paired with our record of that day, or the nearest within three days. Speeds
  are quarterly, so until a date matches, our newest day is used and both dates are given.
- **The words stay neutral.** The page says why the counts differ. It does not say that either is
  wrong or work out what DfT's count would be missing. DfT's notes on the dates shown are quoted.
- **Not shown yet:** statuses, which are one moment early each morning, and prices, which move when
  a network is added. Both are saved, for when there is enough to show fairly.

## Where the record is kept

Workflows here cannot write to the repository, on purpose, so the newest days are on the site and in
the daily runs' files, not in git. They would be lost only if no fetch worked for 30 days and the
site's copy was also gone. The committed copy guards against that, and is renewed now and then from
the live file. The file grows by about 14 KB a day, about 5 MB a year.
