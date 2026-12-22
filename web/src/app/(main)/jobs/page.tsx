"use client";

import { FileText, Image as Picture } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import useSWRInfinite from "swr/infinite";
import { PrinterDrawing } from "@/components/printer";
import { PlainSheet } from "@/components/sheet";
import { Button, ButtonLink, Loading, Problem, Status } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { usePrinters } from "@/lib/data";
import { dayOf, jobLabel, jobLine, timeOf } from "@/lib/format";
import { cancelJob, printAgain } from "@/lib/send";
import type { Job, Printer } from "@/lib/types";

type Answer = { jobs: Job[]; next_before: string | null };

export default function JobsPage() {
  const { data: printers } = usePrinters();
  const { data, error, size, setSize, isValidating, mutate } = useSWRInfinite<Answer>(
    (index, previous: Answer | null) => {
      if (index === 0) return "/jobs";
      return previous?.next_before ? `/jobs?before=${encodeURIComponent(previous.next_before)}` : null;
    },
    { refreshInterval: 15_000, revalidateFirstPage: true },
  );
  // A job that arrives between two pages can be in both.
  const jobs = [...new Map(data?.flatMap((d) => d.jobs).map((j) => [j.id, j])).values()];
  const more = data?.at(-1)?.next_before;
  const days = groupByDay(jobs);

  if (data && jobs.length === 0) {
    return (
      <main className="work alone">
        <title>Jobs, Cloud Printing</title>
        <section className="stage first">
          <div className="message rise">
            <h1 className="large">Nothing printed yet</h1>
            <p>Files you send appear here, with live progress until the pages are out.</p>
            <ButtonLink href="/">Print a file</ButtonLink>
          </div>
          <PrinterDrawing progress={0.18} light="off"><PlainSheet /></PrinterDrawing>
        </section>
      </main>
    );
  }
  return (
    <main className="page">
      <title>Jobs, Cloud Printing</title>
      <div className="page-top">
        <h1>Jobs</h1>
        <ButtonLink href="/">Print a file</ButtonLink>
      </div>
      {error && !data && <Problem>{messageOf(error)}</Problem>}
      {!data && !error && <Loading rows={5} />}
      <div className="wave">
        {[...days].map(([day, list]) => (
          <section key={day}>
            <h2 className="day">{day}</h2>
            <ul className="list">
              {list.map((job) => (
                <JobRow key={job.id} job={job} printer={printers?.find((p) => p.id === job.printer_id)} onChange={() => mutate()} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      {more && <Button kind="outline" busy={isValidating} onClick={() => setSize(size + 1)}>Show older jobs</Button>}
    </main>
  );
}

function groupByDay(jobs: Job[]) {
  const days = new Map<string, Job[]>();
  for (const job of jobs) {
    const day = dayOf(job.created_at);
    days.set(day, [...(days.get(day) ?? []), job]);
  }
  return days;
}

function JobRow({ job, printer, onChange }: { job: Job; printer?: Printer; onChange: () => void }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const Icon = /\.(jpe?g|png)$/i.test(job.filename) ? Picture : FileText;

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setProblem("");
    try {
      await action();
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
    onChange();
  }

  return (
    <li className="item">
      <span className="item-icon" aria-hidden><Icon /></span>
      <span className="two-lines">
        <Link href={`/job?id=${job.id}`} className="item-link">{job.filename}</Link>
        <small>{problem || jobLine(job, printer)}</small>
      </span>
      <span className="item-end">
        {job.can_retry && (
          <Button kind="outline" busy={busy} onClick={() => run(async () => router.push(`/job?id=${(await printAgain(job.id)).id}`))}>Print again</Button>
        )}
        {job.can_cancel && (job.state === "queued" || job.message) && (
          <Button kind="outline" busy={busy} onClick={() => run(() => cancelJob(job.id))}>Cancel</Button>
        )}
        <Status {...jobLabel(job)} />
        <time dateTime={job.created_at}>{timeOf(job.created_at)}</time>
      </span>
    </li>
  );
}
