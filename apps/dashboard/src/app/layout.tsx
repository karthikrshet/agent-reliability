import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

const text = localFont({
  src: "./fonts/schibsted-grotesk.woff2",
  variable: "--font-text",
  weight: "400 900",
});
const mono = localFont({
  src: "./fonts/sometype-mono.woff2",
  variable: "--font-mono",
  weight: "400 700",
});

export const metadata: Metadata = {
  title: { default: "Agent Reliability Lab", template: "%s · Agent Reliability Lab" },
  description: "Test runs of your AI agent, step by step.",
  icons: { icon: "/logo.png" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3f4f0" },
    { media: "(prefers-color-scheme: dark)", color: "#111613" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${text.variable} ${mono.variable}`}>
      <body className="font-text">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
