import assert from "node:assert/strict";
import { test } from "node:test";
import { A4, countSheets, layPaper, paperSize, placePages, selectPages } from "./layout.ts";
import type { PrintSettings } from "./types.ts";

const settings = (changes: Partial<PrintSettings> = {}): PrintSettings => ({
  copies: 1, color: true, duplex: "none", paper_size: null, orientation: "auto", page_range: null,
  scale: "shrink", scale_percent: 100, pages_per_sheet: 1, collate: true, quality: "normal", tray: null,
  ...changes,
});
const place = (s: PrintSettings, pages: number[], page = A4) =>
  placePages(s, pages, () => page, layPaper(s, A4, page));

test("page ranges", () => {
  assert.deepEqual(selectPages("", 3), [0, 1, 2]);
  assert.deepEqual(selectPages(" 1-2, 5 ", 5), [0, 1, 4]);
  for (const wrong of ["0", "3-2", "6", "a", "1,,2", "1-"]) assert.equal(selectPages(wrong, 5), null);
});

test("paper names of Windows drivers", () => {
  const mm = (name: string) => {
    const size = paperSize(name);
    return size && [size.width, size.height].map((n) => Math.round((n / 72) * 25.4));
  };
  assert.deepEqual(mm("A4"), [210, 297]);
  assert.deepEqual(mm("A4 (210 x 297 mm)"), [210, 297]);
  assert.deepEqual(mm("Letter, Borderless"), [216, 279]);
  assert.deepEqual(mm("62mm x 29mm"), [62, 29]);
  assert.deepEqual(mm('4 x 6"'), [102, 152]);
  assert.equal(paperSize("My own paper"), null);
});

test("one page keeps its size only with actual size", () => {
  const [fitted] = place(settings(), [0]);
  assert.ok(fitted!.width < A4.width && fitted!.x >= 12);
  const [actual] = place(settings({ scale: "actual" }), [0]);
  assert.deepEqual([actual!.x, actual!.width], [0, A4.width]);
  const [half] = place(settings({ scale: "custom", scale_percent: 50 }), [0]);
  assert.equal(half!.width, A4.width / 2);
});

test("two upright pages share a sheet that lies sideways", () => {
  const s = settings({ pages_per_sheet: 2 });
  assert.ok(layPaper(s, A4, A4).width > layPaper(s, A4, A4).height);
  const [left, right] = place(s, [0, 1]);
  assert.ok(left!.x + left!.width < right!.x);
  assert.equal(left!.turned, false);
});

test("a wide page is turned on upright paper only when the user chose no direction", () => {
  const wide = { width: 842, height: 595 };
  const place = (orientation: "auto" | "portrait") =>
    placePages(settings({ orientation }), [0], () => wide, A4)[0]!.turned;
  assert.equal(place("auto"), true);
  assert.equal(place("portrait"), false);
});

test("sheets of paper", () => {
  assert.deepEqual(countSheets(settings({ copies: 3, duplex: "long_edge" }), 2), { sides: 2, sheets: 3 });
  assert.deepEqual(countSheets(settings({ pages_per_sheet: 4 }), 9), { sides: 3, sheets: 3 });
});
