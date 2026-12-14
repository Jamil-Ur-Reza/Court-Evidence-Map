import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "SCOTUS Evidence Map",
  description:
    "Position maps of Supreme Court oral arguments. Every claim quotes the transcript turn it rests on, or it is not shown.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="site">
          <Link href="/" className="brand">
            SCOTUS Evidence Map
          </Link>
          <span className="tagline">Every claim quotes the transcript, or it is not shown.</span>
        </header>
        <main>{children}</main>
        <footer className="site">
          Transcripts: supremecourt.gov. Speaker turns: Oyez. Votes: Supreme Court Database (SCDB),
          2026 Release 01. Claims are extracted and verified by an LLM (Gemma 4 26B); quotes are
          checked by code. Not legal advice.
        </footer>
      </body>
    </html>
  );
}
