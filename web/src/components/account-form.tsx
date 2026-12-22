"use client";

import { type FormEvent, type ReactNode, useState } from "react";
import { messageOf } from "@/lib/api";
import { Button, Problem } from "./ui";

/** A form with one action. It shows what went wrong above the button. */
export function AccountForm({
  title, intro, action, onSubmit, children, footer,
}: {
  title: string;
  intro?: ReactNode;
  action: string;
  onSubmit: (values: Record<string, string>) => Promise<unknown>;
  children?: ReactNode;
  footer?: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setProblem("");
    try {
      await onSubmit(Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>);
    } catch (error) {
      setProblem(messageOf(error));
    }
    setBusy(false);
  }

  return (
    <form className="account-form rise" onSubmit={submit}>
      <h1 className="large">{title}</h1>
      {intro && <p className="muted">{intro}</p>}
      {children}
      {problem && <Problem>{problem}</Problem>}
      <Button type="submit" wide busy={busy}>{action}</Button>
      {footer && <p className="muted">{footer}</p>}
    </form>
  );
}

export const passwordRules = { type: "password", name: "password", required: true, minLength: 10, maxLength: 128, autoComplete: "new-password" } as const;
export const emailRules = { type: "email", name: "email", required: true, maxLength: 320, autoComplete: "email" } as const;
