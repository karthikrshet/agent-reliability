"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [
  { href: "/runs", name: "Runs" },
  { href: "/runs/new", name: "Test an agent" },
  { href: "/scenarios", name: "Situations" },
  { href: "/compare", name: "Compare" },
];

export function Sidebar() {
  const path = usePathname();
  const here = (href: string) =>
    href === "/runs" ? path.startsWith("/runs") && path !== "/runs/new" : path === href;
  return (
    <aside className="sidebar">
      <Link href="/runs" className="brand">
        Agent Reliability Lab
      </Link>
      <nav aria-label="Pages">
        {PAGES.map((page) => (
          <Link key={page.href} href={page.href} aria-current={here(page.href) ? "page" : undefined}>
            {page.name}
          </Link>
        ))}
      </nav>
    </aside>
  );
}
