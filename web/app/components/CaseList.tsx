"use client";

import Link from "next/link";
import { useState } from "react";
import type { CaseSummary } from "@/lib/api";

export function CaseList({ cases }: { cases: CaseSummary[] }) {
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const shown = needle
    ? cases.filter((c) =>
        `${c.case_name} ${c.docket} ${c.question}`.toLowerCase().includes(needle),
      )
    : cases;
  return (
    <>
      <input
        className="search"
        type="search"
        placeholder="Filter by case name, docket or topic"
        aria-label="Filter cases"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      <p className="muted">
        {shown.length} of {cases.length} cases
      </p>
      <ul className="case-list">
        {shown.map((c) => (
          <li key={c.docket}>
            <Link className="title" href={`/cases/${c.docket}`}>
              {c.case_name}
            </Link>{" "}
            <span className="muted">
              No. {c.docket} · argued {c.argued} · {c.claims_published} quoted claims
            </span>
            <p>{c.question}</p>
          </li>
        ))}
      </ul>
    </>
  );
}
