# Notes for the network pages

Each file here gives one network its own page on the site, such as
[Osprey's](https://mcrdavid.github.io/OEVM/networks/osprey/). The prices, counts and sites on the
page come from the network's open data each day (`pipeline/networks.py`, ADR 0042). The file holds
only what the data cannot say: what kind of price the feed gives, and what to watch for.

- Name the file after the operator's id, such as `bp_pulse.md`, and title it with the name the map
  uses.
- Say only what a source shows, with its date, in our own words. Never quote a network's website.
- Leave out figures that the daily data gives: they would go out of date here.
- Never write a price from a page whose terms keep it off the map (ADR 0034).
- The page says a person has checked its notes, so the owner reads each file before it is merged.
