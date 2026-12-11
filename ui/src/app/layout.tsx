import Link from "next/link";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "AI Tech Consultant",
  description: "Knowledge Brain, Inbox Agent, and Meeting-to-Scope Unified Console",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <div className="brand">AI Tech Consultant</div>
          <nav className="nav">
            <Link href="/">Overview</Link>
            <Link href="/knowledge">1. Knowledge Brain</Link>
            <Link href="/inbox">2. Inbox Agent</Link>
            <Link href="/scope">3. Meeting to Scope</Link>
          </nav>
        </header>
        <main className="container">{children}</main>
      </body>
    </html>
  );
}
