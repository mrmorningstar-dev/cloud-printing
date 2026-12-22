"use client";

import { FileText, List, Printer, User } from "lucide-react";
import { MotionConfig, motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect } from "react";
import { SignedIn } from "@/lib/data";
import { isUploading } from "@/lib/send";

const PAGES = [
  { href: "/", text: "Print", icon: FileText, also: [] },
  { href: "/jobs", text: "Jobs", icon: List, also: ["/job"] },
  { href: "/printers", text: "Printers", icon: Printer, also: ["/printer", "/connect"] },
  { href: "/account", text: "Account", icon: User, also: [] },
];

export default function MainLayout({ children }: { children: ReactNode }) {
  const path = usePathname();

  useEffect(() => {
    // Closing the page now would stop the upload.
    const warn = (event: BeforeUnloadEvent) => isUploading() && event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  return (
    <MotionConfig reducedMotion="user" transition={{ duration: 0.25, ease: [0.23, 1, 0.32, 1] }}>
      <SignedIn>
        <header className="top">
          <Link href="/" className="brand">Cloud Printing</Link>
          <nav aria-label="Main">
            {PAGES.map(({ href, text, icon: Icon, also }) => {
              const here = path === href || also.includes(path);
              return (
                <Link key={href} href={href} aria-current={here ? "page" : undefined} className={href === "/account" ? "nav-account" : ""}>
                  {here && <motion.i layoutId="nav" className="nav-pill" aria-hidden />}
                  <Icon aria-hidden />
                  <span>{text}</span>
                </Link>
              );
            })}
          </nav>
        </header>
        {children}
      </SignedIn>
    </MotionConfig>
  );
}
