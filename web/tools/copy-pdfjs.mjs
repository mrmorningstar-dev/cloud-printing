// The browser loads these parts of PDF.js only when someone opens a PDF.
import { cpSync, rmSync } from "node:fs";

const from = "node_modules/pdfjs-dist/";
const to = "public/pdfjs/";
rmSync(to, { recursive: true, force: true });
for (const folder of ["cmaps", "standard_fonts", "wasm", "iccs"]) {
  cpSync(from + folder, to + folder, { recursive: true });
}
cpSync(from + "legacy/build/pdf.worker.min.mjs", to + "pdf.worker.min.mjs");
