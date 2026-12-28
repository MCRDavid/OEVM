# Refusals in December: Mer UK, Roam and MFG EV Power

Between mid November and 22 December 2026 Mer UK's feed refused about one in ten of this project's
hourly requests, and it refused the daily fetch on 20 and 22 December. The refusals come from
Cloudflare, the service in front of Mer's website, and the same address answers normally from
elsewhere. On 22 December 2026 the project owner decided to fetch Mer's feed another way. Roam's
feed came back in November but twice asked for a long wait in December, and MFG EV Power's refused
requests for one night.

**Update, 28 December 2026:** Mer UK has not refused a request sent the new way, Roam asked for one
more long wait, and MFG EV Power's security certificate ran out for half a day. Details are under
each network below.

## Mer UK: refused by Cloudflare, but not every time

The map asks Mer UK's open data address once in each daily fetch and once in most hourly status
refreshes, from GitHub's computers, where the project runs. Some of those requests are answered
HTTP 403, "forbidden", by a server that names itself as Cloudflare.

- **Daily fetches.** Four have been refused: 2 November, 28 November, 20 December and 22 December
  2026.
- **Hourly refreshes.** From the first on 13 November to 07:30 UTC on 22 December 2026, 897
  refreshes asked Mer's address and 88 were refused, on 22 of the 40 days. The first was on 15
  November. The most in one day was 9, on 28 November, and none were refused from 30 November to 5
  December.

The feed itself was working. On the mornings of 2 November, 28 November, 20 December and 22 December
2026, one request from another network, with the same project name in it, was answered in full. That
suggests Cloudflare refuses some of the many addresses GitHub's computers use and not others
(inferred). Why it does is unknown, and the project has not asked Mer.

We were slow to see how often this happened. A refused refresh keeps the statuses read an hour or
more earlier and still counts as a successful run, so the daily check showed only the refused daily
fetches. The figures above come from reading every refresh's log on 22 December 2026.

For drivers the effect has been small. After each refused daily fetch the map kept Mer's last good
copy, about a day old, and the [feed health page](status/) said so. On 22 December 2026 that was 181
locations, as fetched on 21 December.

On 22 December 2026 the project owner decided to fetch Mer's feed through the project's relay, a
small service it runs on Cloudflare's own network. GeniePoint's feed has been read that way since
October 2026, after it refused the first daily run in the same way. The relay does not hide who is
asking: each request still carries the project's name and web address, at the same slow pace, and it
is used only for feeds that need no key. The first daily fetch through it is due on 23 December
2026. Whether Mer's address will answer the relay is not yet known.

**Update, 23 December 2026:** Mer's address answers the relay. From 09:31 UTC on 22 December to 06:31
UTC on 23 December 2026 it answered all 21 hourly refreshes and the daily fetch of 23 December, which
put 180 locations on the map. It is too early to say the refusals have stopped: requests sent
directly also had spells with none, the longest from 30 November to 5 December. One refresh, at 08:31
UTC on 22 December, failed because the relay was not ready yet, not because Mer refused it.

**Update, 28 December 2026:** still no refusals. Mer's address answered all 96 hourly refreshes from
09:31 UTC on 22 December to 01:30 UTC on 28 December 2026, and all five daily fetches from 23 to 27
December.

## Roam: back in November, then two long waits

[The post on November's refusals](findings/refusals-and-outages/) ended with Roam's locations
address answering HTTP 502. It did so for seven days. The map keeps a copy for at most seven days,
so Roam's chargers left the map with the daily fetch of 23 November 2026. The address answered again
the next morning, and 443 locations returned.

On 19 and 21 December 2026 the daily fetch read Roam's locations, but the answer said no more
requests were allowed for about 40 minutes the first time and 20 minutes the second. The fetch waits
at most 10 minutes for one request, so it did not ask for the prices, and the map kept its last full
copy. Both times the project was within Roam's limit of five requests an hour. The waits also imply
an hour that began when the project had sent nothing, so the allowance may be shared with others who
use the same addresses (inferred). The fetches of 20 and 22 December 2026 read Roam in full.

**Update, 28 December 2026:** it happened a third time on 26 December 2026, with a wait of 40
minutes. The map kept the copy of 25 December for a day, and the fetch of 27 December read Roam in
full.

## MFG EV Power: one night

On 4 December 2026 MFG EV Power's prices address answered HTTP 429, "too many requests", four times
in the daily fetch, asking for waits of 4 to 6 seconds, which the fetch kept to. The map kept the
copy of 3 December for a day. One request at 06:55 UTC the same morning was answered normally, and so
has every daily fetch since. MFG states no rate limit that we have found.

**Update, 28 December 2026:** MFG's feed failed again on 27 December 2026, for another reason. The
security certificate for its address ran out at the end of 26 December (23:59 UTC), and the map does
not read from an address it cannot verify. Eleven hourly refreshes and the daily fetch of 27
December failed, so the map kept the 608 locations of 26 December. The address had a new
certificate, valid until 13 July 2027, when the map next read it at 12:30 UTC.
