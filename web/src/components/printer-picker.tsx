"use client";

import { Check, ChevronDown, Printer as Icon } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { printerLabel } from "@/lib/format";
import type { Printer } from "@/lib/types";
import { Status } from "./ui";

const place = (p: Printer) => p.agent_name ?? `Shared by ${p.owner_name}`;

export function PrinterPicker({
  printers, value, onChange,
}: { printers: Printer[]; value: Printer; onChange: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const outside = (e: Event) => box.current?.contains(e.target as Node) || setOpen(false);
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div className="picker" ref={box}>
      <button
        ref={button} type="button" className="picker-button" aria-expanded={open}
        aria-label={`Printer: ${value.name}, ${printerLabel(value).text}`} onClick={() => setOpen(!open)}
      >
        <Icon aria-hidden />
        <span className="two-lines"><b>{value.name}</b><small>{place(value)}</small></span>
        <Status {...printerLabel(value)} />
        <ChevronDown aria-hidden className="chevron" />
      </button>
      <AnimatePresence>
        {open && (
          <motion.ul
            className="picker-list"
            initial={{ opacity: 0, scale: 0.97, y: -4 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.98, transition: { duration: 0.12 } }}
            transition={{ duration: 0.18, ease: [0.23, 1, 0.32, 1] }}
          >
            {printers.map((p) => (
              <li key={p.id}>
                <button
                  type="button" aria-pressed={p.id === value.id}
                  onClick={() => {
                    onChange(p.id);
                    setOpen(false);
                    button.current?.focus();
                  }}
                >
                  <span className="two-lines"><b>{p.name}</b><small>{place(p)}</small></span>
                  <Status {...printerLabel(p)} />
                  <Check aria-hidden style={{ visibility: p.id === value.id ? "visible" : "hidden" }} />
                </button>
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}
