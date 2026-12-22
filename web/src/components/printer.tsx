import type { CSSProperties, ReactNode } from "react";

export type Light = "off" | "active" | "warning" | "error" | "success";

/**
 * The drawn printer. `progress` runs from 0, nothing printed, to 1, the page is out. The paper
 * takes its time to get there, and goes on from where it is when the progress changes.
 */
export function PrinterDrawing({
  progress, light, empty = false, children,
}: { progress: number; light: Light; empty?: boolean; children?: ReactNode }) {
  return (
    <div
      className="printer"
      data-light={light}
      data-empty={empty}
      style={{ "--progress": progress } as CSSProperties}
      aria-hidden
    >
      <div className="printer-inner">
        <div className="printer-tray" />
        <div className="printer-body" />
        <div className="printer-slot" />
        <div className="printer-light" />
        <div className="printer-out">
          <div className="printer-paper">{children}</div>
        </div>
      </div>
    </div>
  );
}
