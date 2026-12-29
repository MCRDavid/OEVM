# Notes for the council area pages

Each file here gives one council area its own page on the site, such as
[Leeds](https://mcrdavid.github.io/OEVM/areas/leeds/). The chargers, prices and counts on the page
come from the networks' open data each day (`pipeline/council_areas.py`, ADR 0047). The file holds
only what the data cannot say: what the area takes in, and what is changing there.

- Name the file after the area's name in the Office for National Statistics' list, such as
  `glasgow.md` for Glasgow City, and title it with the name people use.
- Say only what a source shows, with its date and a link, in our own words. Never quote a website.
- Name a company or a council only for a fact its own page or a dated report gives. Never judge it.
- Leave out figures that the daily data gives: they would go out of date here.
- After adding a file, make `pipeline/data/council-areas.json` again (the command is at the top of
  `pipeline/council_areas.py`).
- The page says a person has checked its notes, so the owner reads each file before it is merged.
- Add a few areas at a time, never one for every council at once.
