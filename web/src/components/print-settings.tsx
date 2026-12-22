"use client";

import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { type ReactNode, useState } from "react";
import type { Capabilities, PrintSettings } from "@/lib/types";
import { Dialog } from "./dialog";
import { Button, Choice, Field, Select, Stepper, Switch } from "./ui";

type Props = {
  value: PrintSettings;
  can: Capabilities;
  pageCount: number;
  rangeError: string;
  phone: boolean;
  onChange: (changes: Partial<PrintSettings>) => void;
};

const PER_SHEET = [1, 2, 4, 6, 9, 16] as const;
const SCALES = { shrink: "Auto", fit: "Fill page", actual: "Actual", custom: "Custom" } as const;
const SCALE_HINTS = {
  shrink: "Full size, but smaller when a page would not fit.",
  fit: "As large as the paper allows.",
  actual: "Exactly 100%. The edges can be cut off.",
  custom: "",
} as const;

export function PrintSettingsForm(props: Props) {
  const { value: s, can, phone, onChange } = props;
  const [open, setOpen] = useState(false);

  const basic = (
    <>
      <Row label="Copies">
        <Stepper label="Copies" value={s.copies} min={1} max={99} onChange={(copies) => onChange({ copies })} />
      </Row>
      <Reveal show={s.copies > 1}>
        <Row label="Keep each copy together">
          <Switch label="Keep each copy together" checked={s.collate} onChange={(collate) => onChange({ collate })} />
        </Row>
      </Reveal>
      {can.color ? (
        <Choice
          label="Colour" hideLabel={phone} value={s.color ? "yes" : "no"}
          options={[["yes", "Colour"], ["no", "Black and white"]]}
          onChange={(v) => onChange({ color: v === "yes" })}
        />
      ) : (
        <p className="hint">This printer prints in black and white.</p>
      )}
      {can.duplex && (
        <div>
          <Choice
            label="Sides" hideLabel={phone} value={s.duplex === "none" ? "one" : "both"}
            options={[["one", "One side"], ["both", "Both sides"]]}
            onChange={(v) => onChange({ duplex: v === "one" ? "none" : "long_edge" })}
          />
          <Reveal show={s.duplex !== "none"}>
            <div className="below">
              <Choice
                label="Flip the paper on" hideLabel value={s.duplex}
                options={[["long_edge", "Flip on long edge"], ["short_edge", "Flip on short edge"]]}
                onChange={(duplex) => onChange({ duplex })}
              />
            </div>
          </Reveal>
        </div>
      )}
    </>
  );

  const scale = (
    <>
      <div>
        <Choice
          label="Scale" value={s.scale}
          options={Object.entries(SCALES) as [PrintSettings["scale"], string][]}
          onChange={(v) => onChange({ scale: v })}
        />
        {s.scale === "custom" ? (
          <div className="below">
            <Stepper
              label="Percent" value={s.scale_percent} min={10} max={400} step={5} suffix="%"
              onChange={(scale_percent) => onChange({ scale_percent })}
            >
              <span className="hint">10% to 400%</span>
            </Stepper>
          </div>
        ) : (
          <p className="hint">{SCALE_HINTS[s.scale]}</p>
        )}
      </div>
      <fieldset className="per-sheet">
        <legend>Pages per sheet</legend>
        <div>
          {PER_SHEET.map((n) => (
            <label key={n}>
              <input
                type="radio" name="per-sheet" checked={s.pages_per_sheet === n}
                onChange={() => onChange({ pages_per_sheet: n })}
              />
              <span>
                <i data-count={n} aria-hidden>{Array.from({ length: n }, (_, i) => <b key={i} />)}</i>
                {n}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
    </>
  );

  const more = (
    <>
      {can.paper_sizes.length > 0 && (
        <Select
          label="Paper size" value={s.paper_size ?? ""}
          options={[["", "Printer's own size"], ...can.paper_sizes.map((p): [string, string] => [p, p])]}
          onChange={(e) => onChange({ paper_size: e.target.value || null })}
        />
      )}
      <Choice
        label="Direction" value={s.orientation}
        options={[["auto", "Auto"], ["portrait", "Portrait"], ["landscape", "Landscape"]]}
        onChange={(orientation) => onChange({ orientation })}
      />
      <Field
        label="Pages" placeholder="All pages" value={s.page_range ?? ""} maxLength={200}
        hint={`For example 1-3, 5. This file has ${props.pageCount}.`} error={props.rangeError}
        onChange={(e) => onChange({ page_range: e.target.value || null })}
      />
      {can.trays.length > 1 && (
        <Select
          label="Paper tray" value={s.tray ?? ""}
          options={[["", "Automatic"], ...can.trays.map((t): [string, string] => [t, t])]}
          onChange={(e) => onChange({ tray: e.target.value || null })}
        />
      )}
      <Choice
        label="Quality" value={s.quality}
        options={[["draft", "Draft"], ["normal", "Normal"], ["high", "High"]]}
        onChange={(quality) => onChange({ quality })}
      />
    </>
  );

  if (phone) {
    const summary = [
      s.scale === "custom" ? `${s.scale_percent}%` : SCALES[s.scale],
      `${s.pages_per_sheet} per sheet`,
      s.paper_size,
    ];
    return (
      <>
        {basic}
        <button type="button" className="more-row" onClick={() => setOpen(true)}>
          <b>Scale and more</b>
          <span>{summary.filter(Boolean).join(", ")}</span>
          <ChevronRight aria-hidden />
        </button>
        <Dialog open={open} onClose={() => setOpen(false)} title="Scale and more" className="full">
          <div className="dialog-top">
            <button type="button" className="round" aria-label="Back" onClick={() => setOpen(false)}><ChevronLeft aria-hidden /></button>
            <b>Scale and more</b>
          </div>
          <div className="settings">{scale}{more}</div>
          <Button wide onClick={() => setOpen(false)}>Done</Button>
        </Dialog>
      </>
    );
  }
  return (
    <>
      {basic}
      {scale}
      <div>
        <button type="button" className="more-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          More settings <ChevronDown aria-hidden />
        </button>
        <Reveal show={open || Boolean(props.rangeError)}>
          <div className="settings below">{more}</div>
        </Reveal>
      </div>
    </>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="row"><span className="label">{label}</span>{children}</div>;
}

/** Makes room, then shows. Closing is quicker. */
export function Reveal({ show, children }: { show: boolean; children: ReactNode }) {
  return (
    <AnimatePresence initial={false}>
      {show && (
        <motion.div
          className="reveal"
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: "auto", opacity: 1, transitionEnd: { overflow: "visible" } }}
          exit={{ height: 0, opacity: 0, overflow: "hidden", transition: { duration: 0.16 } }}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
