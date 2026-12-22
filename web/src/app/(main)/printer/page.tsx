"use client";

import { ChevronLeft, User } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useState } from "react";
import useSWR from "swr";
import { Dialog } from "@/components/dialog";
import { changePrinter } from "@/components/printer-row";
import { Button, ButtonLink, Field, Loading, Problem, Select, Status, Switch } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { usePrinters } from "@/lib/data";
import { describe, plural, printerLabel } from "@/lib/format";
import type { Job, Printer, Share } from "@/lib/types";

export default function Page() {
  return <Suspense><PrinterPage /></Suspense>;
}

function PrinterPage() {
  const id = useSearchParams().get("id");
  const { data, error } = usePrinters();
  const printer = data?.find((p) => p.id === id);
  return (
    <main className="page narrow">
      <Link className="back" href="/printers"><ChevronLeft aria-hidden /> Printers</Link>
      {!data && (error ? <Problem>{messageOf(error)}</Problem> : <Loading />)}
      {data && !printer && (
        <div className="message"><h1>Printer not found</h1><p className="muted">Its PC was disconnected, or it is no longer shared with you.</p></div>
      )}
      {printer && <Details key={printer.id} printer={printer} />}
    </main>
  );
}

function Details({ printer }: { printer: Printer }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [problem, setProblem] = useState("");
  const manages = printer.role !== "print";
  const can = printer.capabilities;

  async function run(action: () => Promise<unknown>) {
    setProblem("");
    setBusy(true);
    try {
      await action();
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }

  return (
    <div className="sections rise">
      <title>{printer.name}</title>
      <header>
        <div className="page-top"><h1>{printer.name}</h1><Status {...printerLabel(printer)} /></div>
        <p className="muted">
          {printer.agent_name ?? `Shared by ${printer.owner_name}`}. {describe(can)}
          {can.trays.length > 1 && `, ${plural(can.trays.length, "tray")}`}.
          {printer.status === "ready" && printer.status_message && ` ${printer.status_message}`}
        </p>
        {!manages && printer.max_pages_per_job && <p className="muted">Up to {printer.max_pages_per_job} pages in one job.</p>}
        {!manages && printer.daily_page_limit && <p className="muted">Up to {printer.daily_page_limit} pages a day.</p>}
      </header>

      {manages && printer.installed && (
        <div className="box">
          <span className="two-lines"><b>Online</b><small>{printer.role === "owner" ? "You and people you share it with can print." : "Everyone who may use it can print."}</small></span>
          <Switch label="Online" checked={printer.enabled} onChange={(enabled) => run(() => changePrinter(printer, { enabled }))} />
        </div>
      )}
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        {!manages && <ButtonLink href="/">Print a file</ButtonLink>}
        {manages && (
          <>
            <Button
              kind="outline" busy={busy} disabled={!printer.enabled || !printer.installed}
              onClick={() => run(async () => router.push(`/job?id=${(await api<Job>("POST", `/printers/${printer.id}/test`)).id}`))}
            >
              Print test page
            </Button>
            <Button kind="outline" onClick={() => setRenaming(true)}>Rename</Button>
          </>
        )}
      </div>

      {printer.role === "owner" && <Sharing printer={printer} />}
      {manages && <Limits printer={printer} />}

      <Dialog open={renaming} onClose={() => setRenaming(false)} title="Rename this printer">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const name = String(new FormData(e.currentTarget).get("name")).trim();
            setRenaming(false);
            if (name && name !== printer.name) void run(() => changePrinter(printer, { name }));
          }}
        >
          <h2>Rename this printer</h2>
          <Field label="Name" name="name" defaultValue={printer.name} required maxLength={100} hint={printer.local_name && `Windows calls it ${printer.local_name}.`} />
          <div className="dialog-end">
            <Button kind="outline" onClick={() => setRenaming(false)}>Cancel</Button>
            <Button type="submit">Save</Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}

function Sharing({ printer }: { printer: Printer }) {
  const path = `/printers/${printer.id}/shares`;
  const { data: shares, mutate } = useSWR<Share[]>(path);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function share(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setProblem("");
    try {
      await api("POST", path, Object.fromEntries(new FormData(form)));
      await mutate();
      form.reset();
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }

  async function remove(gone: Share) {
    setProblem("");
    try {
      await mutate(
        async () => {
          await api("DELETE", `${path}/${gone.id}`);
          return shares?.filter((s) => s.id !== gone.id);
        },
        { optimisticData: shares?.filter((s) => s.id !== gone.id), rollbackOnError: true, revalidate: false },
      );
    } catch (error) {
      setProblem(messageOf(error));
    }
  }

  return (
    <section>
      <h2>Shared with</h2>
      {shares?.length === 0 && <p className="muted">Only you. People need an account with the email that you enter here.</p>}
      <ul className="list">
        {shares?.map((s) => (
          <li key={s.id} className="item keep-row">
            <span className="item-icon" aria-hidden><User /></span>
            <span className="two-lines"><b>{s.email}</b><small>{s.role === "print" ? "Can print" : "Can print and manage"}</small></span>
            <span className="item-end"><Button kind="quiet" aria-label={`Remove ${s.email}`} onClick={() => remove(s)}>Remove</Button></span>
          </li>
        ))}
      </ul>
      {problem && <Problem>{problem}</Problem>}
      <form className="share-form" onSubmit={share}>
        <Field label="Email" type="email" name="email" required maxLength={320} placeholder="name@example.com" autoComplete="off" />
        <Select label="They can" name="role" options={[["print", "Print"], ["manage", "Print and manage"]]} />
        <Button type="submit" busy={busy}>Share</Button>
      </form>
    </section>
  );
}

const LIMITS = [
  ["max_pages_per_job", "Pages per job"],
  ["daily_page_limit", "Pages per person each day"],
] as const;

function Limits({ printer }: { printer: Printer }) {
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const number = (name: string) => (form.get(name) ? Number(form.get(name)) : null);
    setBusy(true);
    setNote("");
    setProblem("");
    try {
      await changePrinter(printer, {
        max_pages_per_job: number("max_pages_per_job"),
        daily_page_limit: number("daily_page_limit"),
      });
      setNote("Saved");
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }

  return (
    <section>
      <h2>Limits</h2>
      <p className="muted">For people it is shared with, not for its owner. Leave empty for no limit.</p>
      <form className="limits-form" onSubmit={save} onChange={() => setNote("")}>
        {LIMITS.map(([name, label]) => (
          <Field key={name} label={label} name={name} type="number" min={1} max={100000} placeholder="No limit" defaultValue={printer[name] ?? ""} />
        ))}
        <Button type="submit" kind="outline" busy={busy}>Save limits</Button>
        <span role="status" className="saved">{note}</span>
      </form>
      {problem && <Problem>{problem}</Problem>}
    </section>
  );
}
