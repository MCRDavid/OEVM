# Listed twice: moved chargers, extra listings and shifting pages

The same charging site can appear twice on a map without anyone making a mistake in the map itself.
In December 2026 we found 168 locations that one network's feed still listed after the chargers had
moved to another network. Two other networks tidied up their own extra listings, so their location
counts fell while the number of chargers did not. A fourth network's list shifted while it was being
read, so some sites came twice and others not at all.

## ChargePlace Scotland and EZO: 168 older records

EZO's website says the chargers of Aberdeen City, Aberdeenshire, Highland and Moray councils have
finished moving to it from ChargePlace Scotland (read 1 December 2026). ChargePlace Scotland's feed
still lists them. On 1 December 2026, 151 of EZO's 214 locations were within 100 metres of one of
ChargePlace Scotland's, most at exactly the same point. Of ChargePlace Scotland's 546 charge points
there, 540 had an unknown status, and most had last been updated months before.

Shown together, each site would appear twice, once with EZO's current price and status and once with
an old record. Nothing in the data links the two, so the project paired them by hand, checking names
and positions: 168 of ChargePlace Scotland's locations against 159 of EZO's. Nine nearby places with
other names, such as hotels and a railway station, were left alone.

By the project owner's decision of 1 December 2026, the older record is left off the map while EZO's
record of the same site is on it. If EZO's record goes, the older one comes back. Neither feed's
data is changed, and the [feed health page](status/) lists every location left off.

More of this is likely. ChargePlace Scotland has said that the owners of its charge points will move
them to new networks by the end of December 2026, and its feed still put 1,309 locations on the map
on 22 December 2026.

## Arnold Clark Charge: half the locations, all the chargers

Arnold Clark Charge went from 125 locations on 30 November 2026 to 63 on 20 December 2026. That
looks like a network closing sites, but it still had 429 charge points, the same as before. Many of
its dealerships had been listed twice, once under a plain name and once with "(App Bookings)" after
it. The second listings went a few at a time, and their chargers moved to the plain ones. None were
left on 20 December 2026.

## Roam: chargers folded into their main sites

Roam's feed held 438 locations on 26 October 2026 and 402 on 22 December 2026. We compared the two:
50 of the October locations have gone and 14 are new. 44 of the 50 have names ending in "RV" and a
number, such as "Stratford Manor Hotel RV 1". What RV stands for is unknown. Every one of the 44 is
at the same place as another Roam listing that is still there. At Stratford Manor Hotel, the main
listing had 3 charge points and the extra one had 1, and the main listing now has 4. Over the same
time Roam's total rose from 1,137 charge points to 1,196.

So a falling number of locations does not always mean fewer chargers.

## Connected Kerb: a list that moves while it is read

Connected Kerb sends its sites in pages of up to 1,000, so the whole list takes three requests. If
the order changes between requests, a site can move from a page not yet read to one already read, or
the other way. On 3 December 2026 the three pages held 2,624 records, exactly as many as the feed
said there were. But 24 were repeats, and 24 other sites were missing from the map that day.

The total alone could not show the problem, so since 3 December 2026 the map counts different sites.
If any are missing, it reads every page again, up to eight times, and keeps the last complete copy
if that is not enough. On 5 December 2026 it took four reads to see all 2,651. On 22 December 2026
the first read found 2,643 of 2,659, and a second found the rest. The API's documentation gives no
way to ask for a fixed order, which would remove the need.

**Update, 28 December 2026:** another kind of double turned up when ubitricity's sites moved into
Shell Recharge's feed: 49 pairs of different places shared one id. See [the post on the
move](findings/ubitricity-moved-to-shell-recharge/).
