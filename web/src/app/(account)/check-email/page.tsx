"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AccountForm } from "@/components/account-form";
import { api } from "@/lib/api";

function CheckEmail() {
  const email = useSearchParams().get("email") ?? "";
  const [sent, setSent] = useState(false);
  return (
    <AccountForm
      title="Check your email"
      intro={<>We sent a link to <b>{email || "your address"}</b>. Open it to finish creating your account. It works for 24 hours.</>}
      action={sent ? "Sent. Send it once more" : "Send the link again"}
      onSubmit={async () => {
        await api("POST", "/auth/resend-verification", { email });
        setSent(true);
      }}
      footer={<>Wrong address? <Link href="/signup">Start again</Link></>}
    />
  );
}

export default function Page() {
  return <Suspense><CheckEmail /></Suspense>;
}
