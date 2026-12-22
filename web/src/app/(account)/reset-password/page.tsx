"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AccountForm, passwordRules } from "@/components/account-form";
import { Field } from "@/components/ui";
import { api } from "@/lib/api";

function ResetPassword() {
  const router = useRouter();
  const token = useSearchParams().get("token") ?? "";
  return (
    <AccountForm
      title="Choose a new password"
      action="Save password"
      onSubmit={async (values) => {
        await api("POST", "/auth/reset-password", { token, password: values.password });
        router.replace("/login");
      }}
      footer={<>Link too old? <Link href="/forgot-password">Send a new one</Link></>}
    >
      <Field label="New password" hint="At least 10 characters. This signs you out on your other devices." {...passwordRules} />
    </AccountForm>
  );
}

export default function Page() {
  return <Suspense><ResetPassword /></Suspense>;
}
