import Link from "next/link";

export default function NotFound() {
  return (
    <div className="wrap" style={{ paddingTop: 64 }}>
      <h1>Page not found</h1>
      <p className="muted" style={{ margin: "12px 0 24px" }}>
        This site covers the 50 cases argued in the October 2024 term. The case you are looking for
        may not be one of them.
      </p>
      <Link className="btn" href="/#cases">
        See all cases
      </Link>
    </div>
  );
}
