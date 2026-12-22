"use client";

import { ChevronRight, Printer as Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { mutate } from "swr";
import { api, messageOf } from "@/lib/api";
import { describe, type Label, printerLabel } from "@/lib/format";
import type { Printer } from "@/lib/types";
import { Status, Switch } from "./ui";

/** Changes a printer. The page shows the change at once, and takes it back when it fails. */
export async function changePrinter(printer: Printer, changes: Partial<Printer>) {
  await mutate<Printer[]>(
    "/printers",
    async (list) => {
      const saved = await api<Printer>("PATCH", `/printers/${printer.id}`, changes);
      return list?.map((p) => (p.id === printer.id ? saved : p));
    },
    {
      optimisticData: (list) => list?.map((p) => (p.id === printer.id ? { ...p, ...changes } : p)) ?? [],
      rollbackOnError: true,
      revalidate: true,
    },
  );
}

export function PrinterRow({
  printer, label = printerLabel(printer), link = true, onSwitched,
}: { printer: Printer; label?: Label | null; link?: boolean; onSwitched?: (on: boolean) => void }) {
  const [problem, setProblem] = useState("");
  const href = `/printer?id=${printer.id}`;
  const line = [
    printer.role !== "owner" && `Shared by ${printer.owner_name}`,
    printer.role !== "owner" && printer.daily_page_limit ? `up to ${printer.daily_page_limit} pages a day` : null,
    printer.role === "owner" && describe(printer.capabilities),
  ];
  return (
    <li className="item">
      <span className="item-icon" aria-hidden><Icon /></span>
      <span className="two-lines">
        {link ? <Link href={href} className="item-link">{printer.name}</Link> : <b>{printer.name}</b>}
        <small>{problem || line.filter(Boolean).join(", ")}</small>
      </span>
      <span className="item-end">
        {label && <Status {...label} />}
        {printer.role !== "print" && printer.installed && (
          <Switch
            label={`${printer.name} online`} checked={printer.enabled}
            onChange={async (enabled) => {
              setProblem("");
              try {
                await changePrinter(printer, { enabled });
                onSwitched?.(enabled);
              } catch (error) {
                setProblem(messageOf(error));
              }
            }}
          />
        )}
        {link && <ChevronRight aria-hidden className="item-arrow" />}
      </span>
    </li>
  );
}
