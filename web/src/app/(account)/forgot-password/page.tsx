"use client";

import Link from "next/link";
import { useState } from "react";
import { AccountForm, emailRules } from "@/components/account-form";
import { Field } from "@/components/ui";
import { api } from "@/lib/api";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const footer = <>Remembered it? <Link href="/login">Sign in</Link></>;
  const send = (address: string) => api("POST", "/auth/forgot-password", { email: address });
  if (email) {
    return (
      <AccountForm
        key="sent"
        title="Check your email"
        intro={<>If <b>{email}</b> has an account, a link is on its way. It works for 1 hour.</>}
        action="Send the link again"
        onSubmit={() => send(email)}
        footer={footer}
      />
    );
  }
  return (
    <AccountForm
      key="ask"
      title="Reset your password"
      intro="Enter your email and we'll send you a link to choose a new one."
      action="Send reset link"
      onSubmit={async (values) => {
        await send(values.email!);
        setEmail(values.email!);
      }}
      footer={footer}
    >
      <Field label="Email" {...emailRules} />
    </AccountForm>
  );
}
