"use client";

import { ChevronLeft, ChevronRight, FileText, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useRouter } from "next/navigation";
import { type DragEvent, useEffect, useMemo, useRef, useState } from "react";
import { PrintSettingsForm } from "@/components/print-settings";
import { PrinterPicker } from "@/components/printer-picker";
import { Sheet, type SheetContent } from "@/components/sheet";
import { Button, ButtonLink, Loading, Problem } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { usePrinters } from "@/lib/data";
import { FileProblem, type OpenFile, openFile, type PagePicture } from "@/lib/document";
import { fileSize, plural } from "@/lib/format";
import { A4, countSheets, layPaper, paperSize, placePages, selectPages } from "@/lib/layout";
import { createJob, draft } from "@/lib/send";
import { DEFAULTS, supported } from "@/lib/settings";
import type { PrintSettings, Printer } from "@/lib/types";

const SLOW = { duration: 0.5, ease: [0.32, 0.72, 0, 1] } as const;
// The blue stage stays while the sheet and the settings on it change places.
const SHEET = {
  start: { opacity: 0, y: 24, scale: 0.96 },
  here: { opacity: 1, y: 0, scale: 1, transition: SLOW },
  gone: { opacity: 0, y: -16, transition: { duration: 0.2, ease: [0.23, 1, 0.32, 1] } },
} as const;

export default function PrintPage() {
  const [open, setOpen] = useState<OpenFile | null>(draft.open);
  const [opening, setOpening] = useState(false);
  const [problem, setProblem] = useState("");
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  function show(next: OpenFile | null) {
    draft.open = next;
    setOpen(next);
  }

  async function choose(file: File | undefined) {
    if (!file || opening) return;
    setProblem("");
    setOpening(true);
    try {
      const next = await openFile(file);
      open?.close();
      show(next);
    } catch (error) {
      setProblem(error instanceof FileProblem ? error.message : "This file can't be opened.");
    }
    setOpening(false);
  }

  const drop = {
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      setOver(true);
    },
    onDragLeave: (e: DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
    },
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setOver(false);
      void choose(e.dataTransfer.files[0]);
    },
  };

  return (
    <main className="work" {...drop}>
      <title>Print, Cloud Printing</title>
      <input
        ref={input} type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" hidden
        onChange={(e) => {
          void choose(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <AnimatePresence mode="wait" initial={false}>
        {open ? (
          <Prepare
            key="prepare" open={open}
            onRemove={() => {
              open.close();
              show(null);
            }}
            onSent={() => show(null)}
          />
        ) : (
          <motion.section key="empty" className="stage empty" initial="start" animate="here" exit="gone">
            <motion.div className="sheet drop-sheet" data-over={over} variants={SHEET}>
              <h1>{over ? "Let go to open it" : "Drop a file to print"}</h1>
              <p className="muted">PDF, JPG or PNG, up to 50 MB</p>
              <Button busy={opening} onClick={() => input.current?.click()}>Choose a file</Button>
              {problem && <Problem>{problem}</Problem>}
            </motion.div>
          </motion.section>
        )}
      </AnimatePresence>
    </main>
  );
}

const LAST_PRINTER = "last-printer";

function usePhone() {
  const [phone, setPhone] = useState(() => window.matchMedia("(max-width: 860px)").matches);
  useEffect(() => {
    const query = window.matchMedia("(max-width: 860px)");
    const update = () => setPhone(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return phone;
}

function Prepare({ open, onRemove, onSent }: { open: OpenFile; onRemove: () => void; onSent: () => void }) {
  const router = useRouter();
  const phone = usePhone();
  const { data: all, error: loadError } = usePrinters();
  const [printerId, setPrinterId] = useState(() => localStorage.getItem(LAST_PRINTER));
  const [choices, setChoices] = useState<PrintSettings>(DEFAULTS);
  const [side, setSide] = useState(0);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  // Stays the same when Print is pressed again after a lost answer, so it never prints twice.
  const attempt = useRef({ request: "", key: "" });

  const printers = useMemo(() => (all ?? []).filter((p) => p.enabled && p.installed), [all]);
  const printer: Printer | undefined =
    printers.find((p) => p.id === printerId) ?? printers.find((p) => p.online) ?? printers[0];

  const settings = printer ? supported(choices, printer.capabilities) : choices;
  const selected = selectPages(settings.page_range, open.pageCount);
  const rangeError = selected ? "" : `Write pages like 1-3, 5. This file has ${plural(open.pageCount, "page")}.`;
  const pages = selected ?? [];
  const perSheet = settings.pages_per_sheet;
  const { sides, sheets } = countSheets(settings, pages.length);
  const current = Math.min(side, Math.max(0, sides - 1));
  const shown = pages.slice(current * perSheet, (current + 1) * perSheet);
  const pictures = usePictures(open, [pages[0] ?? 0, ...shown]);

  const sheet = useMemo<SheetContent>(() => {
    const first = pictures.get(pages[0] ?? 0)?.size ?? A4;
    const sizeOf = (page: number) => pictures.get(page)?.size ?? first;
    const paper = layPaper(settings, paperSize(settings.paper_size) ?? A4, first);
    return {
      paper,
      gray: !settings.color,
      pages: placePages(settings, shown, sizeOf, paper).map((p) => ({ ...p, url: pictures.get(p.page)?.url ?? null })),
    };
  }, [pictures, JSON.stringify([settings, shown])]);

  async function print() {
    if (!printer || !selected) return;
    setBusy(true);
    setProblem("");
    const request = JSON.stringify([printer.id, settings]);
    if (attempt.current.request !== request) attempt.current = { request, key: randomKey() };
    try {
      const job = await createJob(open, printer.id, settings, attempt.current.key, sheet);
      localStorage.setItem(LAST_PRINTER, printer.id);
      router.push(`/job?id=${job.id}`);
      open.close(sheet.pages.flatMap((p) => p.url ?? []));
      onSent();
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }

  const word = perSheet === 1 ? "Page" : "Side";
  return (
    <motion.div className="work-inner" initial="start" animate="here" exit="gone">
      <section className="stage" aria-label="Preview">
        <motion.div
          className="file-pill"
          variants={{ start: { opacity: 0, y: -8 }, here: { opacity: 1, y: 0, transition: { delay: 0.15 } }, gone: { opacity: 0, transition: { duration: 0.15 } } }}
        >
          <FileText aria-hidden />
          <span className="two-lines">
            <b>{open.file.name}</b>
            <small>{plural(open.pageCount, "page")}, {fileSize(open.file.size)}</small>
          </span>
          <button type="button" className="round" aria-label="Remove this file" onClick={onRemove}><X aria-hidden /></button>
        </motion.div>
        <motion.div className="preview" variants={SHEET}>
          <Sheet {...sheet} />
        </motion.div>
        <div className="pager" data-hidden={sides < 2}>
          <button type="button" className="round" aria-label="Previous" disabled={current === 0} onClick={() => setSide(current - 1)}><ChevronLeft aria-hidden /></button>
          <span aria-live="polite">{word} {current + 1} of {Math.max(1, sides)}</span>
          <button type="button" className="round" aria-label="Next" disabled={current >= sides - 1} onClick={() => setSide(current + 1)}><ChevronRight aria-hidden /></button>
        </div>
      </section>

      <motion.section
        className="panel" aria-label="Print settings"
        variants={{
          start: phone ? { y: 40, opacity: 0 } : { x: 24, opacity: 0 },
          here: { x: 0, y: 0, opacity: 1, transition: SLOW },
          gone: { opacity: 0, transition: { duration: 0.15 } },
        }}
      >
        {!all && (loadError ? <Problem>{messageOf(loadError)}</Problem> : <Loading />)}
        {all && !printer && <NoPrinter any={all.length > 0} />}
        {printer && (
          <>
            <div className="settings">
              <PrinterPicker printers={printers} value={printer} onChange={setPrinterId} />
              <PrintSettingsForm
                value={asTyped(settings, choices)} can={printer.capabilities}
                pageCount={open.pageCount} rangeError={rangeError} phone={phone}
                onChange={(changes) => setChoices((old) => ({ ...old, ...changes }))}
              />
            </div>
            <div className="panel-end">
              {problem && <Problem>{problem}</Problem>}
              {!printer.online && <p className="hint">The PC of this printer is offline. Your file waits up to 24 hours.</p>}
              <Button wide busy={busy} disabled={!selected} onClick={print}>
                {settings.copies > 1 ? `Print ${settings.copies} copies` : "Print"}
              </Button>
              {selected && (
                <p className="hint center">
                  {settings.copies > 1 ? `${settings.copies} copies, ${plural(pages.length, "page")} each, on ` : `${plural(pages.length, "page")} on `}
                  {plural(sheets, "sheet")}{settings.paper_size ? ` of ${settings.paper_size}` : ""}
                </p>
              )}
            </div>
          </>
        )}
      </motion.section>
    </motion.div>
  );
}

/** Numbers and text stay as typed. Everything else shows what the printer will really do. */
const asTyped = (settings: PrintSettings, choices: PrintSettings) => ({
  ...settings,
  copies: choices.copies,
  scale_percent: choices.scale_percent,
  page_range: choices.page_range,
});

/** `crypto.randomUUID` does not exist on pages without HTTPS. */
const randomKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

function usePictures(open: OpenFile, wanted: number[]): Map<number, PagePicture> {
  const [pictures, setPictures] = useState(new Map<number, PagePicture>());
  const list = [...new Set(wanted)].join();
  useEffect(() => {
    let stopped = false;
    for (const page of list.split(",").map(Number)) {
      open.page(page).then(
        (picture) => stopped || setPictures((old) => (old.get(page) === picture ? old : new Map(old).set(page, picture))),
        () => undefined, // The page stays white. The printer may still print it.
      );
    }
    return () => {
      stopped = true;
    };
  }, [open, list]);
  return pictures;
}

function NoPrinter({ any }: { any: boolean }) {
  return (
    <div className="message">
      <h2>{any ? "Your printers are switched off" : "Connect a printer first"}</h2>
      <p className="muted">
        {any ? "Switch on the one that you want to use. Your file stays open here." : "Install one small program on the PC that has the printer. Your file stays open here."}
      </p>
      {any ? <ButtonLink href="/printers">See printers</ButtonLink> : <ButtonLink href="/connect">Add a printer PC</ButtonLink>}
    </div>
  );
}
