import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { NO_NI_POSTCODES, findPlaces, findPostcodes, notFound, plain, readPlaces } from "../../site/assets/js/places.js";

const FILE = {
  postcodes: {
    YO1: { "": [53.958, -1.081, 14], 7: [53.961, -1.083, 14] },
    M1: { "": [53.478, -2.236, 14], 1: [53.482, -2.235, 14] },
    M11: { "": [53.479, -2.181, 13], 1: [53.48, -2.18, 14] },
    EC1A: { "": [51.518, -0.1, 14], 1: [51.519, -0.1, 14] },
  },
  places: {
    Cornwall: [["Newport", 2, 50.644, -4.366], ["St Ives", 1, 50.21, -5.48]],
    "Isle of Wight": [["Newport", 1, 50.7, -1.294]],
    Highland: [["Inverness", 0, 57.48, -4.226, "Inbhir Nis"], ["Newportmore", 3, 57, -4]],
    Norfolk: [["King's Lynn", 1, 52.754, 0.396], ["Great Newport", 3, 52.7, 1]],
  },
};
const DATA = readPlaces(FILE);
const labels = (text) => findPlaces(text, DATA).map((place) => place.label);

test("a whole postcode finds its sector, however it is spaced or written", () => {
  for (const text of ["YO1 7HH", "yo17hh", " Yo1  7hh ", "yo1 7", "yo1 7h"]) {
    assert.deepEqual(labels(text), ["Postcode area YO1 7"], text);
  }
  assert.deepEqual(labels("ec1a 1bb"), ["Postcode area EC1A 1"]);
  assert.deepEqual(findPlaces("YO1 7HH", DATA)[0], { label: "Postcode area YO1 7", centre: [-1.083, 53.961], zoom: 14 });
});

test("a sector the list does not have gives its district, and an unknown district nothing", () => {
  assert.deepEqual(labels("YO1 9AA"), ["Postcode area YO1"]);
  assert.deepEqual(labels("ZZ1 9AA"), []);
  // Names an object has anyway are not districts.
  assert.deepEqual(findPostcodes("constructor", FILE.postcodes), []);
});

test("a part postcode with two readings gives both", () => {
  assert.deepEqual(labels("m11"), ["Postcode area M11", "Postcode area M1 1"]);
  assert.deepEqual(labels("m1 1"), ["Postcode area M1 1"]);
});

test("places of one name are told apart by their area, larger ones first", () => {
  assert.deepEqual(labels("newport"), [
    "Newport, Isle of Wight",
    "Newport, Cornwall",
    "Newportmore, Highland",
    "Great Newport, Norfolk",
  ]);
  assert.deepEqual(labels("Newport, Cornwall"), ["Newport, Cornwall"]);
  assert.deepEqual(labels("newport wight"), ["Newport, Isle of Wight"]);
});

test("accents, apostrophes and saints do not matter, and other names are found", () => {
  assert.equal(plain("King\u2019s  Lynn"), "kings lynn");
  assert.equal(plain("Ynys M\u00f4n-Saint"), "ynys mon st");
  assert.deepEqual(labels("kings lynn"), ["King's Lynn, Norfolk"]);
  assert.deepEqual(labels("Saint Ives"), ["St Ives, Cornwall"]);
  assert.deepEqual(labels("inbhir"), ["Inverness (Inbhir Nis), Highland"]);
});

test("one letter or nothing finds nothing, and the words say why nothing was found", () => {
  assert.deepEqual(labels("n"), []);
  assert.deepEqual(labels("  "), []);
  assert.equal(notFound("bt1 1aa"), NO_NI_POSTCODES);
  assert.equal(notFound("BT48"), NO_NI_POSTCODES);
  assert.match(notFound("IM1 1AA"), /outside the UK/);
  assert.match(notFound("nowhere"), /No postcode or place found/);
});

test("the committed list finds places in every part of the UK", () => {
  const url = new URL("../../site/assets/places.json", import.meta.url);
  const real = readPlaces(JSON.parse(readFileSync(url, "utf8")));
  for (const [text, label] of [
    ["london", "London, Greater London"],
    ["york", "York, Yorkshire and the Humber"],
    ["caerdydd", "Cardiff (Caerdydd), Wales"],
    ["inverness", "Inverness (Inbhir Nis), Highland"],
    ["croydon", "Croydon, Greater London"],
    ["wimbledon", "Wimbledon, Greater London"],
    ["westminster", "City of Westminster, Greater London"],
    ["belfast", "Belfast, Northern Ireland"],
    ["derry", "Londonderry (Derry), Northern Ireland"],
    ["SW1A 1AA", "Postcode area SW1A 1"],
  ]) {
    assert.equal(findPlaces(text, real)[0]?.label, label, text);
  }
});
