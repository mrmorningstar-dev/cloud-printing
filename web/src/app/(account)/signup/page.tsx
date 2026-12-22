"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { AccountForm, emailRules, passwordRules } from "@/components/account-form";
import { Field } from "@/components/ui";
import { api } from "@/lib/api";

export default function SignUp() {
  const router = useRouter();
  return (
    <AccountForm
      title="Print from anywhere"
      intro="Send a file from your phone or laptop to the printer at home or work."
      action="Create account"
      onSubmit={async (values) => {
        await api("POST", "/auth/register", values);
        router.push(`/check-email?email=${encodeURIComponent(values.email!)}`);
      }}
      footer={<>Already have an account? <Link href="/login">Sign in</Link></>}
    >
      <Field label="Your name" name="name" required maxLength={100} autoComplete="name" />
      <Field label="Email" {...emailRules} />
      <Field label="Password" hint="At least 10 characters" {...passwordRules} />
    </AccountForm>
  );
}
