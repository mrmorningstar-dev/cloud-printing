import type { Capabilities, Job, Printer } from "./types.ts";

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

const time = (date: Date) => date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const startOfDay = (date: Date) => new Date(date).setHours(0, 0, 0, 0);

export function dayOf(iso: string): string {
  const date = new Date(iso);
  const days = Math.round((startOfDay(new Date()) - startOfDay(date)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days === -1) return "Tomorrow";
  return date.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
}

export const timeOf = (iso: string) => time(new Date(iso));

/** For example "today at 11:52", in the middle of a sentence. */
export function momentOf(iso: string): string {
  const day = dayOf(iso);
  return `${/day$|row$/.test(day) ? day.toLowerCase() : day} at ${timeOf(iso)}`;
}

export function fileSize(bytes: number): string {
  const kb = bytes / 1024;
  return kb < 1000 ? `${Math.max(1, Math.round(kb))} KB` : `${(kb / 1024).toFixed(1)} MB`;
}

export type Tone = "neutral" | "active" | "warning" | "error" | "success";
export type Label = { tone: Tone; text: string };

export function describe(can: Capabilities): string {
  const papers = can.paper_sizes.slice(0, 2).join(" and ");
  const more = can.paper_sizes.length > 2 ? " and more" : "";
  const text = [
    can.color ? "Colour" : "Black and white",
    can.duplex ? "both sides" : "one side",
    papers && (more ? can.paper_sizes.slice(0, 2).join(", ") + more : papers),
  ];
  return text.filter(Boolean).join(", ");
}

const withoutDot = (text: string) => text.replace(/\.$/, "");
const short = (text: string, otherwise: string) =>
  text && text.length <= 30 ? withoutDot(text) : otherwise;

export function printerLabel(p: Printer): Label {
  if (!p.installed) return { tone: "neutral", text: "Removed from the PC" };
  if (!p.enabled) return { tone: "neutral", text: "Switched off" };
  if (!p.online) return { tone: "neutral", text: "PC offline" };
  if (p.status === "offline") return { tone: "warning", text: "Printer offline" };
  if (p.status === "error") return { tone: "warning", text: short(p.status_message, "Needs attention") };
  return { tone: "success", text: "Ready" };
}

export function jobLabel(job: Job): Label {
  if (job.cancel_requested && job.state === "printing") return { tone: "neutral", text: "Cancelling" };
  switch (job.state) {
    case "awaiting_upload":
    case "processing":
      return { tone: "active", text: "Sending" };
    case "queued":
      return { tone: "neutral", text: "Waiting" };
    case "claimed":
      return { tone: "active", text: "Starting" };
    case "printing":
      return job.message
        ? { tone: "warning", text: short(job.message, "Needs attention") }
        : { tone: "active", text: "Printing" };
    case "completed":
      return { tone: "success", text: "Sent to printer" };
    case "needs_attention":
      return { tone: "warning", text: "Check the printer" };
    case "cancelled":
      return { tone: "neutral", text: "Cancelled" };
    case "expired":
      return { tone: "neutral", text: "Expired" };
    default:
      return { tone: "error", text: "Failed" };
  }
}

export const isActive = (job: Job) =>
  ["awaiting_upload", "processing", "queued", "claimed", "printing"].includes(job.state);

export const pcName = (printer?: Printer) => printer?.agent_name ?? "the printer's PC";

/** "The" in front of a name that starts a sentence. */
export const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** One line about the job, for the list. */
export function jobLine(job: Job, printer?: Printer): string {
  const until = momentOf(job.expires_at).replace(/^(.*) at (.*)$/, "$2 $1");
  switch (job.state) {
    case "queued":
      if (job.message) return job.message;
      return printer && !printer.online
        ? `Waiting for ${pcName(printer)} to come online. Kept until ${until}.`
        : `Waiting for ${job.printer_name}. Kept until ${until}.`;
    case "printing":
      if (job.message) return `${withoutDot(job.message)}. It continues when ${job.printer_name} is ready.`;
      break;
    case "failed":
    case "rejected":
    case "expired":
    case "needs_attention":
    case "cancelled":
      if (job.message) return job.message;
  }
  const pages = job.printed_pages ?? job.page_count;
  return pages ? `${plural(pages, "page")} on ${job.printer_name}` : `On ${job.printer_name}`;
}

/** What to do about a problem that the printer reports while it prints. */
export function problemTitle(message: string): string {
  const known: [RegExp, string][] = [
    [/out of paper|paper in the manual/i, "Add paper to continue"],
    [/jam/i, "Clear the paper jam"],
    [/door|cover/i, "Close the printer's cover"],
    [/toner|ink/i, "Change the toner or ink"],
    [/tray is full/i, "Empty the output tray"],
    [/offline|not available|reached/i, "Switch the printer on"],
    [/paused/i, "The printer is paused"],
  ];
  return known.find(([pattern]) => pattern.test(message))?.[1] ?? "The printer needs attention";
}

/** For example "Chrome on Windows". */
export function deviceName(agent: string): string {
  const browser =
    /Edg/.test(agent) ? "Edge"
    : /OPR/.test(agent) ? "Opera"
    : /Firefox|FxiOS/.test(agent) ? "Firefox"
    : /Chrome|CriOS/.test(agent) ? "Chrome"
    : /Safari/.test(agent) ? "Safari"
    : "Unknown browser";
  const system =
    /Windows/.test(agent) ? "Windows"
    : /iPhone/.test(agent) ? "iPhone"
    : /iPad/.test(agent) ? "iPad"
    : /Android/.test(agent) ? "Android"
    : /Mac OS/.test(agent) ? "Mac"
    : /Linux/.test(agent) ? "Linux"
    : "";
  return system ? `${browser} on ${system}` : browser;
}
