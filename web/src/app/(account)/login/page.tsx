"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { AccountForm, emailRules, passwordRules } from "@/components/account-form";
import { Field } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { forget } from "@/lib/data";

/** Only pages of this website, so that a link cannot send someone to another one. */
function nextPage(): string {
  const next = new URLSearchParams(window.location.search).get("next") ?? "/";
  const url = new URL(next, window.location.origin);
  return url.origin === window.location.origin ? url.pathname + url.search : "/";
}

export default function SignIn() {
  const router = useRouter();
  return (
    <AccountForm
      title="Welcome back"
      action="Sign in"
      onSubmit={async (values) => {
        try {
          await api("POST", "/auth/login", values);
        } catch (error) {
          if (error instanceof ApiError && error.code === "email_not_verified") {
            router.push(`/check-email?email=${encodeURIComponent(values.email!)}`);
            return;
          }
          throw error;
        }
        await forget();
        router.replace(nextPage());
      }}
      footer={<>New here? <Link href="/signup">Create an account</Link></>}
    >
      <Field label="Email" {...emailRules} />
      <Field label="Password" {...passwordRules} minLength={1} autoComplete="current-password" />
      <Link className="small-link" href="/forgot-password">Forgot your password?</Link>
    </AccountForm>
  );
}
