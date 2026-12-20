# 0038: Zero-price test and training tariffs shown as price unknown, as a standing rule

Date: 2026-12-20. Status: accepted.

Amey EV Charging's Manchester tariff file, read on 20 December 2026, holds a tariff described
as "AmeyEV Training Free Tariff" whose energy, flat and time prices are all zero. One
connector, at Pinewood Road, names it; Amey's other tariffs charge 37.5p per kWh plus the
stated 20% VAT. Under ADR 0002 that tariff is `free_confirmed`, so the map would show the
connector as "Free".

This is the same case as ScottishPower Recharge's "Harbour test" tariff in ADR 0022, where
the owner chose "Price unknown". On 20 December 2026 the repository owner chose "Price
unknown" for Amey's tariff on a decision card, and asked for the rule to be recorded so the
same case is handled the same way in future.

## Decisions

- **Amey EV Charging.** `zero_price_tariffs` in operators/amey_ev_charging.yaml names the
  tariff by its exact id, with this ADR as its basis.
- **Standing rule for the same case.** From 20 December 2026, a thread may add a tariff to
  an operator's `zero_price_tariffs` without asking the owner again when both hold:
  - every price in the tariff is zero (it is `free_confirmed` as published); and
  - the tariff's own description or name, as the feed sends it, says it is a test,
    training, demo or trial tariff (for example "Harbour test" or "AmeyEV Training Free
    Tariff").
  The entry gives the date, quotes the description, cites this ADR in its basis, and names
  the tariff by its exact id. A finding in the operator file records it.
- **Everything else still goes to the owner.** An all-zero tariff whose description does not
  say it is a test, training, demo or trial tariff may be a real free charger (for example
  a shop's free charging for customers), so it still shows as "Free" unless the owner
  decides otherwise, as ADR 0022 says.
- **ADR 0022 otherwise unchanged.** Matching is still by exact id only, never by name at run
  time; the decision applies only while every price is zero; the data is published
  unchanged and only the wording changes; the transparency page shows the decision.

## Consequences

- Amey's Pinewood Road connector shows "Price unknown" while the tariff's prices are all
  zero, and is not counted by the map's free filter.
- Threads no longer need a decision card for a zero-price tariff that names itself a test,
  training, demo or trial tariff. They still record it by exact id, so the map's behaviour
  stays visible and reviewable in the operator file and on the transparency page.
- CLAUDE.md's zero_price_tariffs line still says "never add one yourself". The standing rule
  above takes effect for threads once the owner adds a pointer to this ADR to that line;
  until then threads keep asking, which is the safer reading.
- The key scans treat the tariff id like other record ids an operator publishes: it is
  listed in tests/test_security_files.py.
