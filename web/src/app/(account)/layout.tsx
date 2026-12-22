"use client";

import { type ReactNode, useEffect, useState } from "react";
import { PrinterDrawing } from "@/components/printer";
import { SampleSheet } from "@/components/sheet";

export default function AccountLayout({ children }: { children: ReactNode }) {
  const [printed, setPrinted] = useState(false);
  useEffect(() => setPrinted(true), []);
  return (
    <div className="split">
      <div className="split-form">
        <p className="brand">Cloud Printing</p>
        <main>{children}</main>
        <p className="hint">Your files are deleted after they print.</p>
      </div>
      <div className="split-stage">
        <PrinterDrawing progress={printed ? 1 : 0} light={printed ? "success" : "active"}>
          <SampleSheet />
        </PrinterDrawing>
      </div>
    </div>
  );
}
