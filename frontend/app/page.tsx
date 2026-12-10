"use client";

import dynamic from "next/dynamic";

const Dashboard = dynamic(() => import("../src/App"), {
  // The existing dashboard reads browser storage during initialization.
  ssr: false,
  loading: () => (
    <main className="app-shell app-loading-shell" aria-busy="true" role="status">
      <div className="app-loading-card">
        <span className="app-loading-indicator" aria-hidden="true" />
        <span>Loading AI Ecosystem workspace…</span>
      </div>
    </main>
  ),
});

export default function HomePage() {
  return <Dashboard />;
}
