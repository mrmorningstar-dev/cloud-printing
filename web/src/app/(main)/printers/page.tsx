"use client";

import { Monitor } from "lucide-react";
import { useState } from "react";
import { mutate } from "swr";
import { Dialog } from "@/components/dialog";
import { PrinterDrawing } from "@/components/printer";
import { PrinterRow } from "@/components/printer-row";
import { Button, ButtonLink, Loading, Problem } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { useAgents, usePrinters } from "@/lib/data";
import { momentOf } from "@/lib/format";
import type { Agent } from "@/lib/types";

export default function PrintersPage() {
  const { data: printers, error } = usePrinters();
  const { data: agents } = useAgents();
  const [leaving, setLeaving] = useState<Agent | null>(null);
  const loaded = printers && agents;

  if (loaded && printers.length === 0 && agents.length === 0) {
    return (
      <main className="work alone">
        <title>Printers, Cloud Printing</title>
        <section className="stage first">
          <div className="message rise">
            <h1 className="large">Connect your first printer</h1>
            <p>Install one small program on the PC that has the printer. You only do it once. After that it runs quietly by itself.</p>
            <ButtonLink href="/connect">Add a printer PC</ButtonLink>
          </div>
          <PrinterDrawing progress={0} light="off" />
        </section>
      </main>
    );
  }
  const shared = printers?.filter((p) => p.role !== "owner") ?? [];
  return (
    <main className="page">
      <title>Printers, Cloud Printing</title>
      <div className="page-top">
        <h1>Printers</h1>
        <ButtonLink href="/connect">Add a printer PC</ButtonLink>
      </div>
      {error && !printers && <Problem>{messageOf(error)}</Problem>}
      {!loaded && !error && <Loading rows={4} />}
      {loaded && (
        <div className="wave">
          {agents.map((agent) => {
            const own = printers.filter((p) => p.agent_id === agent.id);
            return (
              <section key={agent.id}>
                <div className="group-top">
                  <Monitor aria-hidden />
                  <h2>{agent.name}</h2>
                  <span className="hint">{agent.online ? "Online" : agent.last_seen_at ? `Last seen ${momentOf(agent.last_seen_at)}` : "Not seen yet"}</span>
                  <button type="button" className="text-button" onClick={() => setLeaving(agent)}>Disconnect</button>
                </div>
                {own.length > 0 ? (
                  <ul className="list">{own.map((p) => <PrinterRow key={p.id} printer={p} />)}</ul>
                ) : (
                  <p className="muted">No printers found. Add a printer in Windows on this PC, and it appears here within a minute.</p>
                )}
              </section>
            );
          })}
          {shared.length > 0 && (
            <section>
              <div className="group-top"><h2>Shared with you</h2></div>
              <ul className="list">{shared.map((p) => <PrinterRow key={p.id} printer={p} />)}</ul>
            </section>
          )}
        </div>
      )}
      <Disconnect agent={leaving} onClose={() => setLeaving(null)} />
    </main>
  );
}

function Disconnect({ agent, onClose }: { agent: Agent | null; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const close = () => {
    setProblem("");
    onClose();
  };
  async function disconnect() {
    setBusy(true);
    try {
      await api("DELETE", `/agents/${agent!.id}`);
      await Promise.all([mutate("/agents"), mutate("/printers")]);
      close();
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }
  return (
    <Dialog open={agent !== null} onClose={close} title="Disconnect this PC">
      <h2>Disconnect {agent?.name}?</h2>
      <p className="muted">Its printers disappear for you and everyone you share them with, and waiting jobs are cancelled. To use it again, connect it with a new code.</p>
      {problem && <Problem>{problem}</Problem>}
      <div className="dialog-end">
        <Button kind="outline" onClick={close}>Keep it</Button>
        <Button kind="danger" busy={busy} onClick={disconnect}>Disconnect</Button>
      </div>
    </Dialog>
  );
}
