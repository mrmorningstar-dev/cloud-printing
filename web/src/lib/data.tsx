"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect } from "react";
import useSWR, { mutate, SWRConfig } from "swr";
import { ApiError, get } from "./api";
import type { Agent, Job, Printer, User } from "./types";

export const usePrinters = () => useSWR<Printer[]>("/printers", { refreshInterval: 10_000 });
export const useAgents = () => useSWR<Agent[]>("/agents", { refreshInterval: 10_000 });
/** The server reports changes at once. Where that connection can't be made, ask more often. */
let live = false;
export const useJob = (id: string | null) =>
  useSWR<Job>(id && `/jobs/${id}`, {
    refreshInterval: (job) => (job && !job.finished_at ? (live ? 10_000 : 2000) : 0),
  });

const refreshJobs = () => mutate((key) => typeof key === "string" && key.startsWith("/jobs"));

const UserContext = createContext<User | null>(null);
export const useUser = () => useContext(UserContext)!;

/** Everything behind the sign-in: loads the user, and sends visitors to the sign-in page. */
export function SignedIn({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data: user, error } = useSWR<User>("/auth/me");
  const signedOut = error instanceof ApiError && error.status === 401;

  useEffect(() => {
    if (!signedOut) return;
    const here = window.location.pathname + window.location.search;
    router.replace(here === "/" ? "/login" : `/login?next=${encodeURIComponent(here)}`);
  }, [signedOut, router]);

  useLiveJobs(Boolean(user) && !signedOut);
  if (signedOut) return null;
  if (!user) {
    return error ? (
      <main className="page narrow">
        <h1>Can&apos;t reach the server</h1>
        <p className="muted">Check your internet connection. This page tries again by itself.</p>
      </main>
    ) : null;
  }
  return <UserContext value={user}>{children}</UserContext>;
}

/** The server says when a job changes. After every reconnect the page loads everything again. */
function useLiveJobs(on: boolean) {
  useEffect(() => {
    if (!on) return;
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let wait = 1000;
    let stopped = false;
    const connect = () => {
      socket = new WebSocket(`${window.location.origin.replace("http", "ws")}/v1/live`);
      socket.onopen = () => {
        live = true;
      };
      socket.onmessage = () => {
        wait = 1000;
        void refreshJobs();
      };
      socket.onclose = (event) => {
        live = false;
        if (stopped) return;
        if (event.code === 4401) void mutate("/auth/me");
        timer = setTimeout(connect, wait);
        wait = Math.min(wait * 2, 30_000);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [on]);
}

/** Forgets everything about the user who was signed in. */
export const forget = () => mutate(() => true, undefined, { revalidate: false });

export function Data({ children }: { children: ReactNode }) {
  const path = usePathname();
  return (
    <SWRConfig
      value={{
        fetcher: get,
        onError: (error) => {
          // The session ended while a page was open.
          if (error instanceof ApiError && error.status === 401 && path !== "/login") void mutate("/auth/me");
        },
        shouldRetryOnError: (error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      }}
    >
      {children}
    </SWRConfig>
  );
}
