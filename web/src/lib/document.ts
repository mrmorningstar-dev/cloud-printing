import type { PDFDocumentProxy } from "pdfjs-dist";
import type { Size } from "./layout";
import { A4 } from "./layout";

export const MAX_BYTES = 50 * 1024 * 1024;
const MAX_PAGES = 500;
const LONG_SIDE = 1200; // pixels of a page picture

/** A file that the user chose. It stays in the browser until they press Print. */
export type OpenFile = {
  file: File;
  type: "application/pdf" | "image/jpeg" | "image/png";
  pageCount: number;
  page: (index: number) => Promise<PagePicture>;
  /** Frees the memory. Pictures that something still shows can be kept. */
  close: (keep?: string[]) => void;
};
export type PagePicture = { url: string; size: Size };

/** The file cannot be printed. The text is shown to the user. */
export class FileProblem extends Error {}

const TYPES: Record<string, OpenFile["type"]> = {
  pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png",
};

export async function openFile(file: File): Promise<OpenFile> {
  // Some systems leave the type of a file empty, so the name decides.
  const type = TYPES[file.name.split(".").pop()?.toLowerCase() ?? ""];
  if (!type) throw new FileProblem("Only PDF, JPG and PNG files can be printed.");
  if (file.size === 0) throw new FileProblem("This file is empty.");
  if (file.size > MAX_BYTES) throw new FileProblem("This file is larger than 50 MB.");
  return type === "application/pdf" ? openPdf(file) : openPicture(file, type);
}

async function openPicture(file: File, type: OpenFile["type"]): Promise<OpenFile> {
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw new FileProblem("This picture is damaged and can't be opened.");
  }
  // The backend makes a picture as large as A4 allows, in the direction of the picture.
  const [short, long] = [image.naturalWidth, image.naturalHeight].sort((a, b) => a - b) as [number, number];
  const scale = Math.min(A4.width / short, A4.height / long);
  const size = { width: image.naturalWidth * scale, height: image.naturalHeight * scale };
  return {
    file, type, pageCount: 1,
    page: async () => ({ url, size }),
    close: (keep = []) => {
      if (!keep.includes(url)) URL.revokeObjectURL(url);
    },
  };
}

async function openPdf(file: File): Promise<OpenFile> {
  const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
  pdfjs.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
  const task = pdfjs.getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
    cMapUrl: "/pdfjs/cmaps/",
    standardFontDataUrl: "/pdfjs/standard_fonts/",
    wasmUrl: "/pdfjs/wasm/",
    iccUrl: "/pdfjs/iccs/",
  });
  let pdf: PDFDocumentProxy;
  try {
    pdf = await task.promise;
  } catch (error) {
    void task.destroy();
    const name = error instanceof Error ? error.name : "";
    if (name === "PasswordException") {
      throw new FileProblem("This PDF is locked with a password. Save a copy without it first.");
    }
    throw new FileProblem("This PDF is damaged and can't be opened.");
  }
  if (pdf.numPages > MAX_PAGES) {
    void task.destroy();
    throw new FileProblem(`This file has ${pdf.numPages} pages. The limit is ${MAX_PAGES}.`);
  }

  const pictures = new Map<number, Promise<PagePicture>>();
  let last: Promise<unknown> = Promise.resolve();
  const page = (index: number) => {
    let picture = pictures.get(index);
    if (!picture) {
      // One at a time, so that 16 pages on a sheet do not freeze a phone.
      picture = last.then(() => drawPage(pdf, index));
      last = picture.catch(() => undefined);
      pictures.set(index, picture);
    }
    return picture;
  };
  return {
    file, type: "application/pdf", pageCount: pdf.numPages, page,
    close: (keep = []) => {
      for (const picture of pictures.values()) {
        picture.then((p) => keep.includes(p.url) || URL.revokeObjectURL(p.url), () => undefined);
      }
      void task.destroy();
    },
  };
}

async function drawPage(pdf: PDFDocumentProxy, index: number): Promise<PagePicture> {
  const page = await pdf.getPage(index + 1);
  const full = page.getViewport({ scale: 1 });
  const viewport = page.getViewport({ scale: LONG_SIDE / Math.max(full.width, full.height) });
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(viewport.width));
  canvas.height = Math.max(1, Math.round(viewport.height));
  await page.render({ canvas, viewport, intent: "print" }).promise;
  page.cleanup();
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/png"));
  if (!blob) throw new Error("The page could not be drawn.");
  return { url: URL.createObjectURL(blob), size: { width: full.width, height: full.height } };
}
