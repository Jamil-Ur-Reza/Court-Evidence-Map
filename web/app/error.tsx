"use client";

export default function Error({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="wrap" style={{ paddingTop: 64 }}>
      <h1>Something went wrong</h1>
      <p className="muted" style={{ margin: "12px 0 24px" }}>
        The page could not be loaded. Please try again in a moment.
      </p>
      <button className="btn" onClick={reset}>
        Try again
      </button>
    </div>
  );
}
