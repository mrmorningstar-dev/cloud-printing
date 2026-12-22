import { useSyncExternalStore } from "react";
import { api, messageOf, upload, type UploadLink } from "./api";
import type { SheetContent } from "@/components/sheet";
import type { OpenFile } from "./document";
import type { Job, PrintSettings } from "./types";

/** What this browser knows about a job that it sent, while the page stays open. */
export type Sending = {
  part: number; // 0 to 1
  error: string;
  /** The first printed side, for the paper that comes out of the printer. */
  sheet: SheetContent | null;
};

const sendings = new Map<string, Sending>();
const uploads = new Map<string, AbortController>();
const listeners = new Set<() => void>();

function change(id: string, changes: Partial<Sending>) {
  sendings.set(id, { part: 0, error: "", sheet: null, ...sendings.get(id), ...changes });
  for (const listener of listeners) listener();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

export const useSending = (id: string | null) =>
  useSyncExternalStore(subscribe, () => (id ? sendings.get(id) : undefined), () => undefined);

export async function createJob(
  open: OpenFile, printerId: string, settings: PrintSettings, key: string, sheet: Sending["sheet"],
): Promise<Job> {
  const body = {
    printer_id: printerId,
    filename: open.file.name.slice(-255),
    content_type: open.type,
    size_bytes: open.file.size,
    settings,
  };
  const { job, upload: link } = await api<{ job: Job; upload: UploadLink | null }>(
    "POST", "/jobs", body, { "Idempotency-Key": key },
  );
  change(job.id, { sheet });
  if (link) void sendFile(job.id, link, open.file);
  return job;
}

/** Goes on in the background while the progress page is shown. */
async function sendFile(id: string, link: UploadLink, file: File) {
  const control = new AbortController();
  uploads.set(id, control);
  try {
    await upload(link, file, (part) => change(id, { part }), control.signal);
    await api("POST", `/jobs/${id}/uploaded`);
    change(id, { part: 1 });
  } catch (error) {
    if (control.signal.aborted) return;
    change(id, { error: messageOf(error) });
    // Without its file the job can never print.
    await api("POST", `/jobs/${id}/cancel`).catch(() => undefined);
  } finally {
    uploads.delete(id);
  }
}

export async function cancelJob(id: string): Promise<Job> {
  uploads.get(id)?.abort();
  return api<Job>("POST", `/jobs/${id}/cancel`);
}

/** The same file as a new job. The API keeps the file of a job that did not finish. */
export async function printAgain(id: string): Promise<Job> {
  // One key for each job, so that a second press does not print it once more.
  const { job } = await api<{ job: Job }>("POST", `/jobs/${id}/retry`, undefined, { "Idempotency-Key": `again-${id}` });
  change(job.id, { part: 1, sheet: sendings.get(id)?.sheet ?? null });
  return job;
}

export const isUploading = () => uploads.size > 0;

/** The file that is open on the Print page. It survives a visit to another page. */
export const draft: { open: OpenFile | null } = { open: null };
