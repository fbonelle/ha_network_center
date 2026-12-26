// A page made a PDF: where it is cut into sheets, the file itself, and the paper of each country.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {paperCuts, pdfOfImages, paperSheet} = runInNewContext(bundle + "\n({paperCuts, pdfOfImages, paperSheet})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, TextEncoder, Uint8Array});
const plain = value => JSON.parse(JSON.stringify(value));
const rows = (from, count, height = 10) => Array.from({length: count}, (_, place) => ({top: from + place * height, bottom: from + (place + 1) * height}));

test("a page is cut between two lines, and where a part asks for a new sheet", () => {
  assert.deepEqual(plain(paperCuts(rows(0, 25), [], 250, 98)), [0, 90, 180, 250]);
  assert.deepEqual(plain(paperCuts(rows(0, 25), [120], 250, 100)), [0, 100, 120, 220, 250]);
  assert.deepEqual(plain(paperCuts([], [], 40, 100)), [0, 40]);
  assert.deepEqual(plain(paperCuts([], [], 0, 100)), [0]);
});

test("a title goes with what follows it, and a long piece never stops the page", () => {
  const titled = [...rows(0, 9), {top: 90, bottom: 98, title: true}, ...rows(98, 5)];
  assert.deepEqual(plain(paperCuts(titled, [], 148, 100)), [0, 90, 148]);
  assert.deepEqual(plain(paperCuts([{top: 0, bottom: 350}], [], 350, 100)), [0, 100, 200, 300, 350]);
  assert.deepEqual(plain(paperCuts([{top: 0, bottom: 8, title: true}, {top: 8, bottom: 300}], [], 300, 100)), [0, 100, 200, 300], "a title at the top of a sheet stays there");
});

test("the file says where each of its parts begins", () => {
  const image = {bytes: new Uint8Array([255, 216, 1, 2, 3, 255, 217]), width: 20, height: 30};
  const file = Buffer.from(pdfOfImages([image, image], {width: 794, height: 1123}, "Réseau · Мережа")), text = file.toString("latin1");
  assert.ok(text.startsWith("%PDF-1.4\n") && text.endsWith("%%EOF\n"));
  const table = Number(text.match(/startxref\n(\d+)/)[1]);
  assert.equal(text.slice(table, table + 4), "xref");
  const offsets = [...text.slice(table).matchAll(/(\d{10}) 00000 n /g)].map(match => Number(match[1]));
  assert.equal(offsets.length, 9);
  offsets.forEach((offset, place) => assert.ok(text.startsWith(place + 1 + " 0 obj\n", offset), "object " + (place + 1)));
  assert.match(text, /\/Kids \[4 0 R 7 0 R\]/);
  assert.ok(text.includes("/Title <FEFF005200E9"), "a title of any alphabet");
  for (const match of text.matchAll(/\/Length (\d+) >>\nstream\n/g)) assert.equal(text.slice(match.index + match[0].length + Number(match[1]), match.index + match[0].length + Number(match[1]) + 11), "\nendstream\n");
});

test("each country has its paper", () => {
  assert.deepEqual([paperSheet("US").height, paperSheet("fr").height, paperSheet(null).height, paperSheet().width], [1056, 1123, 1123, 794]);
});
