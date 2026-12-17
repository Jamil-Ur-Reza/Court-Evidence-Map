"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { dateKey, longDate, type CaseSummary } from "@/lib/api";

type Sort = "newest" | "oldest" | "name";

export function CaseBrowser({ cases }: { cases: CaseSummary[] }) {
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("newest");

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const hit = needle
      ? cases.filter((c) =>
          `${c.case_name} ${c.docket} ${c.question} ${c.petitioner} ${c.respondent}`
            .toLowerCase()
            .includes(needle),
        )
      : cases;
    return [...hit].sort((a, b) =>
      sort === "name"
        ? a.case_name.localeCompare(b.case_name)
        : (dateKey(b.argued) - dateKey(a.argued)) * (sort === "newest" ? 1 : -1),
    );
  }, [cases, q, sort]);

  return (
    <>
      <div className="toolbar">
        <input
          type="search"
          placeholder="Search by case name, party or topic (e.g. “firearms”, “Texas”)"
          aria-label="Search cases"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Sort cases">
          <option value="newest">Newest argued first</option>
          <option value="oldest">Oldest argued first</option>
          <option value="name">Case name A–Z</option>
        </select>
        <span className="count" aria-live="polite">
          {shown.length === cases.length ? `${cases.length} cases` : `${shown.length} of ${cases.length} cases`}
        </span>
      </div>
      {shown.length === 0 ? (
        <div className="empty">
          No case matches “{q}”. Try a party name, or a word from the question the Court took up.
        </div>
      ) : (
        <ul className="case-grid">
          {shown.map((c) => (
            <li key={c.docket}>
              <Link className="case-card" href={`/cases/${c.docket}`}>
                <span className="date">Argued {longDate(c.argued)}</span>
                <h3>{c.case_name}</h3>
                <p className="q">{c.question}</p>
                <span className="foot">
                  <span>{c.claims_published} quoted points</span>
                  <span>No. {c.docket}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
