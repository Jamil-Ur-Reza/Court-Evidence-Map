import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "SCOTUS Evidence Map",
  description:
    "What the justices and lawyers said at Supreme Court oral arguments, with every claim backed by an exact quote from the official transcript.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="site-header">
          <div className="wrap">
            <Link href="/" className="brand" aria-label="SCOTUS Evidence Map, home">
              <span className="brand-mark" aria-hidden>
                <svg viewBox="0 0 16 16" width="15" height="15">
                  <path
                    fill="currentColor"
                    d="M2 9.5C2 6.4 3.6 4.3 6.3 3.5l.5 1.2C5.3 5.3 4.6 6.4 4.5 7.6H7V13H2V9.5Zm7 0c0-3.1 1.6-5.2 4.3-6l.5 1.2c-1.5.6-2.2 1.7-2.3 2.9H14V13H9V9.5Z"
                  />
                </svg>
              </span>
              <span>
                <span className="full">SCOTUS </span>Evidence Map
              </span>
            </Link>
            <nav className="site-nav" aria-label="Main">
              <Link href="/#cases">Cases</Link>
              <Link href="/about">How it works</Link>
            </nav>
          </div>
        </header>
        <main>{children}</main>
        <footer className="site-footer">
          <div className="wrap">
            <div>
              <strong>SCOTUS Evidence Map</strong>
              Summaries of Supreme Court oral arguments in which every claim quotes the transcript
              it rests on. A research demo, not legal advice.
            </div>
            <div>
              <strong>Sources</strong>
              Official transcripts from supremecourt.gov. Speaker turns and timing from Oyez. Final
              votes from the Supreme Court Database (2026 Release 01).
            </div>
            <div>
              <strong>How it is made</strong>
              Claims are drafted by an AI model, checked word for word against the transcript by
              code, and reviewed by a second AI check. <Link href="/about">Read the method and its
              limits</Link>.
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
