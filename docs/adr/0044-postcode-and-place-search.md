# 0044: Postcode and place search, worked in the page

Date: 2026-12-29. Status: accepted. The repository owner chose this feature on a decision card
on 29 December 2026.

To find chargers in a town, a visitor had to move and zoom the map by hand or share their
location. Most sites answer this with a search service, which receives every place typed. This
site promises that nothing about a visitor is sent anywhere (docs/PRIVACY_AND_COOKIES.md).

## Decisions

- **One file, matched in the page.** `site/assets/places.json` holds every postcode area and
  place, and the browser fetches it whole when the search box is first used (about 380 KB
  compressed). No server, this site's included, learns what was typed. The words are not put in
  the address or stored.
- **Postcode sectors, not whole postcodes.** "YO1 7HH" goes to the middle of "YO1 7". All 1.7
  million postcodes would need a far larger file, or one file for each area, and asking for one
  area's file would tell the host which area was typed. The page says the map goes to the
  middle of the area, and puts no pin there.
- **Open data only.** Postcodes come from Ordnance Survey's Code-Point Open and places from OS
  Open Names. Northern Ireland's towns and villages come from OSNI Open Data. All are under the
  Open Government Licence. Northern Ireland's postcodes are not open data, so the box says to
  type a town instead. Hamlets, streets and stations are left out to keep the file small.
- **Same names are told apart by area.** Suggestions read "Newport, Isle of Wight". Exact names
  come first, then larger places.
- **It only moves the map.** Filters stay as they were. On a small screen showing the list, or
  where the map cannot start, the list is in order of distance from the place instead.
- **Made by hand, not in a workflow.** `pipeline/places.py` makes the file from the downloads and
  the result is committed, so no build depends on an outside service.

## What still leaves the browser

Moving the map makes the browser fetch background map files for the new area from OpenFreeMap,
as any move does, and the position appears in the address after the #. The privacy notice says so.

## Alternatives

- **An outside search service.** It would find streets and landmarks, but would receive every
  search and the visitor's IP address.
- **A search on a Worker of our own.** It would need no large file, but would still receive every
  search, and would be one more thing to run.

## Consequences

- The file dates. New postcodes and places appear only when someone runs the command again; its
  `checked` date says when that was. An unknown sector falls back to its district.
- The site credits Ordnance Survey, Royal Mail, National Statistics and OSNI in the page footer
  and in DATA_LICENCES.md.
- Places in Northern Ireland are put where the gazetteer's map label is, so they can be a little
  off the centre. The listing's own download was not working on 29 December 2026; the copy used
  is described in DATA_LICENCES.md.
