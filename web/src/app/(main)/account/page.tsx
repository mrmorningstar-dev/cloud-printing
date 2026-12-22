"use client";

import { Monitor, Smartphone } from "lucide-react";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import useSWR from "swr";
import { Button, Field, Problem } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { forget, useUser } from "@/lib/data";
import { deviceName, momentOf } from "@/lib/format";
import { draft } from "@/lib/send";
import type { Session } from "@/lib/types";

export default function AccountPage() {
  const router = useRouter();
  const user = useUser();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function signOut() {
    setBusy(true);
    try {
      await api("POST", "/auth/logout");
      draft.open?.close();
      draft.open = null;
      localStorage.clear();
      router.replace("/login");
      await forget();
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <main className="page narrow">
      <title>Account, Cloud Printing</title>
      <h1>Account</h1>
      <div className="sections">
        <section>
          <h2>Your details</h2>
          <dl className="details">
            <div><dt>Name</dt><dd>{user.name}</dd></div>
            <div><dt>Email</dt><dd>{user.email}</dd></div>
          </dl>
        </section>
        <Password />
        <Sessions />
        {problem && <Problem>{problem}</Problem>}
        <div><Button kind="danger" busy={busy} onClick={signOut}>Sign out</Button></div>
      </div>
    </main>
  );
}

function Password() {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [problem, setProblem] = useState("");
  async function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setDone(false);
    setProblem("");
    try {
      await api("POST", "/auth/change-password", Object.fromEntries(new FormData(form)));
      form.reset();
      setDone(true);
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }
  return (
    <section>
      <h2>Password</h2>
      <form className="password-form" onSubmit={change}>
        <Field label="Current password" type="password" name="current_password" required maxLength={128} autoComplete="current-password" />
        <Field label="New password" type="password" name="new_password" required minLength={10} maxLength={128} autoComplete="new-password" hint="At least 10 characters. This signs you out on your other devices." />
        {problem && <Problem>{problem}</Problem>}
        <div className="buttons">
          <Button type="submit" kind="outline" busy={busy}>Change password</Button>
          <span role="status" className="saved">{done && "Changed"}</span>
        </div>
      </form>
    </section>
  );
}

function Sessions() {
  const { data, mutate } = useSWR<Session[]>("/auth/sessions");
  const [problem, setProblem] = useState("");
  async function end(gone: Session) {
    setProblem("");
    try {
      await api("DELETE", `/auth/sessions/${gone.id}`);
    } catch (error) {
      setProblem(messageOf(error));
    }
    await mutate();
  }
  return (
    <section>
      <h2>Where you&apos;re signed in</h2>
      <ul className="list">
        {data?.map((s) => {
          const Icon = /iPhone|Android/.test(s.user_agent) ? Smartphone : Monitor;
          return (
            <li key={s.id} className="item keep-row">
              <span className="item-icon" aria-hidden><Icon /></span>
              <span className="two-lines"><b>{deviceName(s.user_agent)}</b><small>{s.current ? "This device" : `Used ${momentOf(s.last_used_at)}`}</small></span>
              {!s.current && <span className="item-end"><Button kind="quiet" onClick={() => end(s)}>Sign out</Button></span>}
            </li>
          );
        })}
      </ul>
      {problem && <Problem>{problem}</Problem>}
    </section>
  );
}
