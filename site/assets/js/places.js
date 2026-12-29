// The search box's list of places (assets/places.json, made by pipeline/places.py, ADR 0044)
// and how what someone types is matched to it. Everything happens in the page: the whole
// list is one file, so the words typed are never sent anywhere.

// What each kind of place in the file is, and how far the map zooms in for it: city,
// town, suburb, village.
const ZOOM = [11, 13, 14, 14];
const LIMIT = 8;

export const NO_NI_POSTCODES =
  "Northern Ireland postcodes are not open data, so they cannot be searched. Type a town or village instead.";
const OUTSIDE = "The Isle of Man and the Channel Islands are outside the UK, so this map does not cover them.";
const NOT_FOUND = "No postcode or place found. Check the spelling, or type a nearby town.";

// Lower case, without accents, apostrophes, full stops or hyphens, and with "saint" as "st".
export function plain(text) {
  return String(text)
    .normalize("NFD")
    .replace(/[\u0300-\u036f'\u2018\u2019.]/g, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .replace(/\bsaint\b/g, "st")
    .trim();
}

// The file as a list ready to search: each place with its plain name, other name and area.
export function readPlaces(file) {
  const places = [];
  for (const [area, items] of Object.entries(file.places ?? {})) {
    const where = plain(area);
    for (const [name, kind, lat, lon, other] of items) {
      const label = `${name}${other ? ` (${other})` : ""}, ${area}`;
      const names = [plain(name), ...(other ? [plain(other)] : [])];
      places.push({ label, kind, names, area: where, centre: [lon, lat], zoom: ZOOM[kind] ?? 13 });
    }
  }
  return { postcodes: file.postcodes ?? {}, places };
}

function codeResult(postcodes, district, sector) {
  const entry = Object.hasOwn(postcodes, district) ? postcodes[district] : null;
  if (!entry) return null;
  const found = sector && entry[sector] ? sector : "";
  const [lat, lon, zoom] = entry[found];
  return { label: `Postcode area ${district}${found ? ` ${found}` : ""}`, centre: [lon, lat], zoom };
}

// The postcode areas something typed can mean: a whole postcode ("YO1 7HH"), a sector
// ("YO1 7") or a district ("YO1"). Without a space "M11" can be district M11 or sector
// M1 1, so both are given, the district first.
export function findPostcodes(text, postcodes) {
  const typed = text.trim().toUpperCase().replace(/\s+/g, " ");
  const whole = /^([A-Z]{1,2}[0-9][A-Z0-9]?) ?([0-9])[A-Z]{2}$/.exec(typed.replace(/ /g, ""));
  if (whole) return [codeResult(postcodes, whole[1], whole[2])].filter(Boolean);
  const spaced = /^([A-Z]{1,2}[0-9][A-Z0-9]?) ([0-9])[A-Z]?$/.exec(typed);
  if (spaced) return [codeResult(postcodes, spaced[1], spaced[2])].filter(Boolean);
  if (!/^[A-Z]{1,2}[0-9][A-Z0-9]{0,3}$/.test(typed)) return [];
  const found = [codeResult(postcodes, typed, "")];
  const joined = /^([A-Z]{1,2}[0-9][A-Z0-9]?)([0-9])[A-Z]?$/.exec(typed);
  if (joined && postcodes[joined[1]]?.[joined[2]]) found.push(codeResult(postcodes, joined[1], joined[2]));
  return found.filter(Boolean);
}

// How well a place fits: 0 for its exact name, 1 when its name starts with what was
// typed, 2 when only a later word in its name does; null when it does not fit. Words after
// the name can be its area, as in "newport wight".
function fit(place, typed, words) {
  let best = null;
  for (const name of place.names) {
    let score = null;
    if (name === typed) score = 0;
    else if (name.startsWith(typed)) score = 1;
    else if (typed.startsWith(`${name} `)) {
      const rest = typed.slice(name.length + 1).split(" ");
      const area = place.area.split(" ");
      if (rest.every((word) => area.some((part) => part.startsWith(word)))) score = 0;
    } else if (words.every((word) => ` ${name}`.includes(` ${word}`))) score = 2;
    if (score !== null && (best === null || score < best)) best = score;
  }
  // "Westminster" is the City of Westminster, but "London" is not first the City of London.
  if (place.names[0] === `city of ${typed}`) return 0.5;
  return best;
}

// The best matches for what was typed, at most LIMIT: postcodes first, then places by how
// well the name fits, how large a place it is, and the alphabet.
export function findPlaces(text, data) {
  const codes = findPostcodes(text, data.postcodes);
  const typed = plain(text);
  if (codes.length || typed.length < 2) return codes;
  const words = typed.split(" ");
  const found = [];
  for (const place of data.places) {
    const score = fit(place, typed, words);
    if (score !== null) found.push({ place, score });
  }
  found.sort((a, b) => a.score - b.score || a.place.kind - b.place.kind || a.place.label.localeCompare(b.place.label));
  return found.slice(0, LIMIT).map(({ place }) => ({ label: place.label, centre: place.centre, zoom: place.zoom }));
}

// Why nothing was found.
export function notFound(text) {
  const typed = text.replace(/\s+/g, "").toUpperCase();
  if (/^BT[0-9]{1,3}([A-Z]{2})?$/.test(typed)) return NO_NI_POSTCODES;
  if (/^(IM|JE|GY)[0-9]{1,3}([A-Z]{2})?$/.test(typed)) return OUTSIDE;
  return NOT_FOUND;
}
