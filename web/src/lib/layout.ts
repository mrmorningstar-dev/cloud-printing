import type { PrintSettings } from "./types.ts";

// Where each page goes on the paper, for the preview. The Windows program does the real work in
// windows/CloudPrinting/Printing/Layout.cs. Keep both the same.

/** Lengths are in points (1/72 inch). */
export type Size = { width: number; height: number };
export type Placement = Size & { page: number; x: number; y: number; turned: boolean };

export const A4: Size = { width: 595, height: 842 };
const GAP = 9;
// Every printer has its own margins and only Windows knows them. This is a common value.
const MARGIN = 12;

const PAPERS: Record<string, [number, number]> = {
  a2: [420, 594], a3: [297, 420], a4: [210, 297], a5: [148, 210], a6: [105, 148],
  b4: [257, 364], b5: [182, 257],
  letter: [216, 279], legal: [216, 356], tabloid: [279, 432], ledger: [432, 279],
  executive: [184, 267], statement: [140, 216], folio: [216, 330],
};

/** The size of a paper from the name that its driver gave it. */
export function paperSize(name: string | null): Size | null {
  if (!name) return null;
  const point = 72 / 25.4;
  const text = name.toLowerCase();
  const numbers = /(\d+(?:\.\d+)?)\s*(mm|cm|in|")?\s*x\s*(\d+(?:\.\d+)?)\s*(mm|cm|in|")?/.exec(text);
  if (numbers) {
    const [, a, unitA, b, unitB] = numbers;
    const largest = Math.max(Number(a), Number(b));
    const unit = unitB ?? unitA ?? (largest > 30 ? "mm" : "in");
    const factor = unit === "mm" ? point : unit === "cm" ? point * 10 : 72;
    return { width: Number(a) * factor, height: Number(b) * factor };
  }
  const known = text.split(/[^a-z0-9]+/).map((word) => PAPERS[word]).find(Boolean);
  return known ? { width: known[0] * point, height: known[1] * point } : null;
}

/** The page numbers to print, counted from 0. Null when the text cannot be read. */
export function selectPages(range: string | null, pageCount: number): number[] | null {
  const text = (range ?? "").replace(/\s/g, "");
  if (!text) return Array.from({ length: pageCount }, (_, i) => i);
  const pages: number[] = [];
  for (const part of text.split(",")) {
    const match = /^(\d{1,6})(?:-(\d{1,6}))?$/.exec(part);
    if (!match) return null;
    const first = Number(match[1]);
    const last = Number(match[2] ?? match[1]);
    if (first < 1 || last < first || last > pageCount) return null;
    for (let page = first; page <= last; page++) pages.push(page - 1);
  }
  return pages;
}

const isWide = (size: Size) => size.width > size.height;
const turn = (size: Size): Size => ({ width: size.height, height: size.width });

/** The paper as it lies in front of the reader, sideways or upright. */
export function layPaper(settings: PrintSettings, paper: Size, firstPage: Size): Size {
  const two = settings.pages_per_sheet === 2 || settings.pages_per_sheet === 6;
  const wide =
    settings.orientation === "auto"
      ? two !== isWide(firstPage)
      : settings.orientation === "landscape";
  const upright = isWide(paper) ? turn(paper) : paper;
  return wide ? turn(upright) : upright;
}

export function placePages(
  settings: PrintSettings,
  pages: number[],
  sizeOf: (page: number) => Size,
  paper: Size,
): Placement[] {
  const area = { width: paper.width - 2 * MARGIN, height: paper.height - 2 * MARGIN };
  return settings.pages_per_sheet === 1
    ? pages.map((page) => placeAlone(settings, page, sizeOf(page), paper, area))
    : placeTogether(settings, pages, sizeOf, paper, area);
}

function placeAlone(s: PrintSettings, page: number, size: Size, paper: Size, area: Size): Placement {
  const turned = s.orientation === "auto" && isWide(size) !== isWide(paper);
  const page_ = turned ? turn(size) : size;
  const fit = Math.min(area.width / page_.width, area.height / page_.height);
  const scale =
    s.scale === "fit" ? fit
    : s.scale === "actual" ? 1
    : s.scale === "custom" ? s.scale_percent / 100
    : Math.min(1, fit);
  const width = page_.width * scale;
  const height = page_.height * scale;
  return {
    page, width, height, turned,
    x: (paper.width - width) / 2,
    y: (paper.height - height) / 2,
  };
}

function placeTogether(
  s: PrintSettings, pages: number[], sizeOf: (page: number) => Size, paper: Size, area: Size,
): Placement[] {
  const wide = isWide(paper);
  const root = Math.sqrt(s.pages_per_sheet);
  const [columns, rows] =
    s.pages_per_sheet === 2 ? (wide ? [2, 1] : [1, 2])
    : s.pages_per_sheet === 6 ? (wide ? [3, 2] : [2, 3])
    : [root, root];
  const cell = {
    width: (area.width - GAP * (columns - 1)) / columns,
    height: (area.height - GAP * (rows - 1)) / rows,
  };
  const percent = s.scale === "custom" ? Math.min(1, s.scale_percent / 100) : 1;
  return pages.map((page, i) => {
    const size = sizeOf(page);
    const turned = isWide(size) !== isWide(cell) && size.width !== size.height;
    const page_ = turned ? turn(size) : size;
    const scale = Math.min(cell.width / page_.width, cell.height / page_.height) * percent;
    const width = page_.width * scale;
    const height = page_.height * scale;
    return {
      page, width, height, turned,
      x: MARGIN + (i % columns) * (cell.width + GAP) + (cell.width - width) / 2,
      y: MARGIN + Math.floor(i / columns) * (cell.height + GAP) + (cell.height - height) / 2,
    };
  });
}

/** Printed sides of paper for one copy, and sheets of paper for all copies. */
export function countSheets(settings: PrintSettings, pages: number) {
  const sides = Math.ceil(pages / settings.pages_per_sheet);
  const sheets = settings.duplex === "none" ? sides : Math.ceil(sides / 2);
  return { sides, sheets: sheets * settings.copies };
}
