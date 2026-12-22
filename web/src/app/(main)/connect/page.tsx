"use client";

import { AnimatePresence, motion } from "motion/react";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, type ReactNode, Suspense, useEffect, useState } from "react";
import { PrinterDrawing } from "@/components/printer";
import { PrinterRow } from "@/components/printer-row";
import { SampleSheet } from "@/components/sheet";
import { Button, ButtonLink, Field, Loading, Problem, Status } from "@/components/ui";
import { api, get, messageOf } from "@/lib/api";
import { useJob, usePrinters } from "@/lib/data";
import { jobLabel } from "@/lib/format";
import type { Job, Printer } from "@/lib/types";

// The web server has the program of its own version, made for this address.
const DOWNLOAD = "/download/CloudPrintingSetup.exe";

type Step =
  | { name: "code" }
  | { name: "approve"; code: string; pc: string }
  | { name: "choose"; agentId: string; pc: string };

export default function Page() {
  return <Suspense><Connect /></Suspense>;
}

function Connect() {
  const router = useRouter();
  // The setup window opens this page with the code already in the address.
  const given = useSearchParams().get("code") ?? "";
  const [step, setStep] = useState<Step>({ name: "code" });
  const [checking, setChecking] = useState(Boolean(given));
  const [problem, setProblem] = useState("");

  async function look(text: string) {
    const code = text.replace(/[^a-z0-9]/gi, "").toUpperCase();
    setProblem("");
    if (code.length !== 8) {
      setProblem("The code has eight letters and numbers.");
      return;
    }
    try {
      const { machine_name } = await get<{ machine_name: string }>(`/pairings/${code}`);
      setStep({ name: "approve", code: `${code.slice(0, 4)}-${code.slice(4)}`, pc: machine_name });
    } catch (error) {
      setProblem(messageOf(error));
    }
  }

  useEffect(() => {
    if (given) void look(given).finally(() => setChecking(false));
  }, [given]);

  let content: ReactNode;
  if (checking) content = <main className="page narrow"><Loading /></main>;
  else if (step.name === "code") content = <EnterCode given={given} problem={problem} onCode={look} />;
  else if (step.name === "approve") {
    content = (
      <Approve
        {...step}
        onApproved={(agentId) => setStep({ name: "choose", agentId, pc: step.pc })}
        onRefused={() => {
          setStep({ name: "code" });
          router.replace("/connect");
        }}
      />
    );
  } else content = <ChoosePrinters {...step} />;

  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.div
        key={checking ? "checking" : step.name} className="connect"
        initial={{ opacity: 0, x: 24 }} animate={{ opacity: 1, x: 0 }}
        exit={{ opacity: 0, x: -16, transition: { duration: 0.15 } }}
      >
        <title>Add a printer PC</title>
        {content}
      </motion.div>
    </AnimatePresence>
  );
}

function EnterCode({ given, problem, onCode }: { given: string; problem: string; onCode: (code: string) => Promise<void> }) {
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    await onCode(String(new FormData(event.currentTarget).get("code")));
    setBusy(false);
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(window.location.origin + DOWNLOAD);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Only happens without HTTPS. The download button still works.
    }
  }
  return (
    <main className="page narrow">
      <h1>Add a printer PC</h1>
      <ol className="guide">
        <li>
          <h2>Install the program on that PC</h2>
          <p className="muted">Windows 10 or 11, with the printer already added in Windows. If Windows shows a warning, choose &ldquo;More info&rdquo;, then &ldquo;Run anyway&rdquo;.</p>
          <div className="buttons">
            <a className="button primary" href={DOWNLOAD} download>Download for Windows</a>
            <Button kind="outline" onClick={copy}>{copied ? "Copied" : "Copy link"}</Button>
          </div>
        </li>
        <li>
          <h2>Enter the code it shows</h2>
          <p className="muted">The program shows an eight-character code when setup ends.</p>
          <form onSubmit={submit}>
            <Field label="Code" name="code" defaultValue={given} error={problem} required maxLength={20} placeholder="ABCD-1234" autoComplete="off" autoCapitalize="characters" spellCheck={false} className="code-input" />
            <Button type="submit" busy={busy}>Continue</Button>
          </form>
        </li>
      </ol>
    </main>
  );
}

function Approve({ code, pc, onApproved, onRefused }: { code: string; pc: string; onApproved: (id: string) => void; onRefused: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function approve() {
    setBusy(true);
    setProblem("");
    try {
      const { id } = await api<{ id: string }>("POST", `/pairings/${code}/approve`);
      onApproved(id);
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }
  return (
    <main className="work alone">
      <section className="stage first">
        <div className="message">
          <h1 className="large">Connect {pc}?</h1>
          <p>Check that the PC shows this code.</p>
          <p className="code">{code}</p>
          {problem && <Problem>{problem}</Problem>}
          <div className="buttons">
            <Button busy={busy} onClick={approve}>Connect this PC</Button>
            <Button kind="quiet" onClick={onRefused}>Not my PC</Button>
          </div>
        </div>
        <PrinterDrawing progress={busy ? 0.5 : 0.1} light="active"><SampleSheet /></PrinterDrawing>
      </section>
    </main>
  );
}

function ChoosePrinters({ agentId, pc }: { agentId: string; pc: string }) {
  const { data, mutate } = usePrinters();
  const printers = data?.filter((p) => p.agent_id === agentId) ?? [];
  const [late, setLate] = useState(false);
  const found = printers.length > 0;
  useEffect(() => {
    if (found) return;
    // The PC sends its list a few seconds after it was approved.
    const again = setInterval(() => void mutate(), 2000);
    const timer = setTimeout(() => setLate(true), 40_000);
    return () => {
      clearInterval(again);
      clearTimeout(timer);
    };
  }, [found, mutate]);

  return (
    <main className="page narrow">
      <Status tone="success" text={`${pc} is connected`} />
      <h1>{found ? "Which printers should be online?" : "Looking for printers"}</h1>
      <p className="muted">
        {found ? "Each one you switch on prints a test page, so you know it works."
          : late ? "Nothing yet. Check that a printer is added in Windows on that PC. It appears here by itself."
          : "This takes a few seconds."}
      </p>
      {found ? <ul className="list wave">{printers.map((p) => <NewPrinter key={p.id} printer={p} />)}</ul> : <Loading rows={2} />}
      <div><ButtonLink href="/printers">Done</ButtonLink></div>
    </main>
  );
}

function NewPrinter({ printer }: { printer: Printer }) {
  const [testId, setTestId] = useState<string | null>(null);
  const { data: test } = useJob(testId);
  const label = test && printer.enabled ? jobLabel(test) : null;
  if (label?.text === "Printing" || label?.text === "Sending") label.text = "Printing test page";
  if (label?.text === "Sent to printer") label.text = "Test page sent";
  return (
    <PrinterRow
      printer={printer} label={label} link={false}
      onSwitched={async (on) => {
        if (!on || testId) return;
        const job = await api<Job>("POST", `/printers/${printer.id}/test`).catch(() => null);
        setTestId(job?.id ?? null);
      }}
    />
  );
}
