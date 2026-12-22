import "@fontsource-variable/schibsted-grotesk";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Data } from "@/lib/data";

export const metadata: Metadata = {
  title: { default: "Cloud Printing", template: "%s, Cloud Printing" },
  description: "Send a file from your phone or laptop to the printer at home or work.",
  // The links in emails hold a secret, so no other website may see them.
  referrer: "same-origin",
};

export const viewport: Viewport = { themeColor: "#ffffff", viewportFit: "cover" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Data>{children}</Data>
      </body>
    </html>
  );
}
