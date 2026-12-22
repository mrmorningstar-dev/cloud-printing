"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AccountForm } from "@/components/account-form";
import { api } from "@/lib/api";

/** Waits for a click, because some mail programs open every link by themselves. */
function VerifyEmail() {
  const router = useRouter();
  const token = useSearchParams().get("token") ?? "";
  return (
    <AccountForm
      title="Confirm your email"
      intro="One last step, then your account is ready."
      action="Confirm"
      onSubmit={async () => {
        await api("POST", "/auth/verify-email", { token });
        router.replace("/login");
      }}
      footer={<>Already done? <Link href="/login">Sign in</Link></>}
    />
  );
}

export default function Page() {
  return <Suspense><VerifyEmail /></Suspense>;
}
