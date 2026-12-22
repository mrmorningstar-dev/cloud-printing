"use client";

import { Check, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { PrinterDrawing, type Light } from "@/components/printer";
import { PlainSheet, Sheet } from "@/components/sheet";
import { Button, ButtonLink, Loading, Problem, Status } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { useJob, usePrinters } from "@/lib/data";
import { capital, isActive, jobLabel, jobLine, pcName, plural, problemTitle } from "@/lib/format";
import { cancelJob, printAgain, useSending } from "@/lib/send";
import type { Job, Printer } from "@/lib/types";

const SLOW = { duration: 0.5, ease: [0.32, 0.72, 0, 1] } as const;

export default function Page() {
  return <Suspense><JobPage /></Suspense>;
}

function JobPage() {
  const id = useSearchParams().get("id");
  const { data: job, error } = useJob(id);
  const { data: printers } = usePrinters();
  if (!job) {
    return (
      <main className="page narrow">
        {error || !id ? (
          <div className="message"><h1>This job can&apos;t be shown</h1><p className="muted">{error ? messageOf(error) : "The link is not complete."}</p><ButtonLink href="/jobs">Back to jobs</ButtonLink></div>
        ) : <Loading />}
      </main>
    );
  }
  return <Progress key={job.id} job={job} printer={printers?.find((p) => p.id === job.printer_id)} />;
}

/** Which of the four steps the job has reached, and how far the paper is out of the printer. */
function stepOf(job: Job, part: number): { step: number; paper: number } {
  switch (job.state) {
    case "awaiting_upload": return { step: 0, paper: 0.04 * part };
    case "processing": return { step: 0, paper: 0.05 };
    case "queued": return { step: 1, paper: 0.07 };
    case "claimed": return { step: 1, paper: 0.1 };
    case "printing": return { step: 2, paper: job.message ? 0.3 : 0.6 };
    case "needs_attention": return { step: 2, paper: 0.45 };
    case "completed": return { step: 4, paper: 1 };
    default: return { step: -1, paper: 0 };
  }
}

const LIGHTS: Record<string, Light> = { neutral: "off", active: "active", warning: "warning", error: "error", success: "success" };

function Progress({ job, printer }: { job: Job; printer?: Printer }) {
  const router = useRouter();
  const sending = useSending(job.id);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const label = sending?.error ? { tone: "error", text: "Not sent" } as const : jobLabel(job);
  const { step, paper } = stepOf(job, sending?.part ?? 0);
  const { title, text } = explain(job, printer, sending?.error ?? "");
  const waiting = job.state === "printing" && job.message !== "";
  const empty = waiting && /out of paper/i.test(job.message);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setProblem("");
    try {
      await action();
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }

  const steps = [
    job.state === "awaiting_upload" && sending ? `Sending, ${Math.round(sending.part * 100)}%` : "Sent from your browser",
    `${capital(pcName(printer))} has it`,
    waiting ? "Waiting for the printer" : job.state === "needs_attention" ? "Stopped while printing" : "Printing",
    "Sent to printer",
  ];

  return (
    <main className="work">
      <title>{`${label.text}: ${job.filename}`}</title>
      <div className="work-inner">
        <section className="stage printing" aria-hidden>
          <motion.div className="printer-place" initial={{ y: -60, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={SLOW}>
            <PrinterDrawing progress={paper} light={LIGHTS[label.tone]!} empty={empty}>
              {sending?.sheet ? <Sheet {...sending.sheet} /> : <PlainSheet />}
            </PrinterDrawing>
          </motion.div>
        </section>
        <motion.section className="panel" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={SLOW}>
          <div role="status" className="message">
            <Status {...label} />
            <div key={title} className="message swap">
              <h1>{title}</h1>
              <p className="muted">{text}</p>
            </div>
          </div>
          {step >= 0 && (
            <ol className="steps">
              {steps.map((name, i) => {
                const state = i < step ? "done" : i > step ? "next" : waiting || job.state === "needs_attention" ? "warning" : "now";
                return (
                  <li key={i} data-state={state} aria-current={i === step ? "step" : undefined}>
                    <i aria-hidden>{state === "done" ? <Check /> : state === "warning" ? <TriangleAlert /> : null}</i>
                    {name}
                  </li>
                );
              })}
            </ol>
          )}
          {problem && <Problem>{problem}</Problem>}
          <div className="stack">
            {isActive(job) && !job.cancel_requested && (
              <Button kind="outline" wide busy={busy} onClick={() => run(() => cancelJob(job.id))}>Cancel</Button>
            )}
            {job.can_retry && (
              <Button wide busy={busy} onClick={() => run(async () => router.replace(`/job?id=${(await printAgain(job.id)).id}`))}>Print again</Button>
            )}
            {!isActive(job) && (
              <>
                {!job.can_retry && <ButtonLink href="/" wide>Print another file</ButtonLink>}
                <ButtonLink href="/jobs" kind="quiet" wide>See all jobs</ButtonLink>
              </>
            )}
          </div>
        </motion.section>
      </div>
    </main>
  );
}

function explain(job: Job, printer: Printer | undefined, sendError: string): { title: string; text: string } {
  if (sendError) return { title: "The file was not sent", text: sendError };
  const pc = pcName(printer);
  const count = job.printed_pages ?? job.page_count;
  const what = [job.filename, count && plural(count, "page")].filter(Boolean).join(", ");
  if (job.cancel_requested && job.state === "printing") {
    return { title: "Cancelling", text: `${capital(pc)} takes the job out of the printer. A page that already started may still come out.` };
  }
  switch (job.state) {
    case "awaiting_upload":
      return { title: `Sending to ${pc}`, text: `${what}, on ${job.printer_name}. Keep this page open until it is sent.` };
    case "processing":
      return { title: `Sending to ${pc}`, text: `${what}, on ${job.printer_name}.` };
    case "queued":
      return printer && !printer.online
        ? { title: `${capital(pc)} is offline`, text: `${jobLine(job, printer)} It prints by itself, so you can close this page.` }
        : { title: "Waiting for its turn", text: `${what}, on ${job.printer_name}. You can close this page.` };
    case "claimed":
      return { title: "Starting to print", text: `${what}, on ${job.printer_name}. You can close this page.` };
    case "printing":
      return job.message
        ? { title: problemTitle(job.message), text: `${job.printer_name} says: ${job.message} Printing continues by itself after that.` }
        : { title: "Printing now", text: `${what}, on ${job.printer_name}. You can close this page.` };
    case "completed":
      return {
        title: "Ready to pick up",
        text: `${count ? `${capital(plural(count, "page"))} ${count === 1 ? "is" : "are"}` : "Your pages are"} at ${job.printer_name}. Your file is deleted now.`,
      };
    case "needs_attention":
      return { title: "Some pages may be missing", text: `${job.message} Check the pages at the printer first, so that nothing prints twice.` };
    case "cancelled":
      return { title: "Cancelled", text: job.message && job.message !== "Cancelled by you." ? job.message : "Your file is deleted now." };
    case "expired":
      return { title: "It waited too long", text: `${capital(pc)} was offline for too long, so the file was deleted.` };
    default:
      return { title: "It could not be printed", text: job.message || "The printer's PC gave no reason." };
  }
}
