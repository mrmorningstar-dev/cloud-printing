import type { Capabilities, PrintSettings } from "./types";

export const DEFAULTS: PrintSettings = {
  copies: 1,
  color: true,
  duplex: "none",
  paper_size: null,
  orientation: "auto",
  page_range: null,
  scale: "shrink",
  scale_percent: 100,
  pages_per_sheet: 1,
  collate: true,
  quality: "normal",
  tray: null,
};

/** What this printer can do of the user's choices. The choices stay for when they change back. */
export function supported(s: PrintSettings, can: Capabilities): PrintSettings {
  return {
    ...s,
    copies: Math.max(1, s.copies),
    scale_percent: Math.max(10, s.scale_percent),
    page_range: s.page_range?.replace(/\s/g, "") || null,
    color: s.color && can.color,
    duplex: can.duplex ? s.duplex : "none",
    paper_size: s.paper_size && can.paper_sizes.includes(s.paper_size) ? s.paper_size : null,
    tray: s.tray && can.trays.includes(s.tray) ? s.tray : null,
  };
}
