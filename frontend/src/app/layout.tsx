import type { Metadata } from "next";
import React from "react";

export const metadata: Metadata = {
  title: "MarginPact AI — Commercial Enforcement & Margin Recovery",
  description: "AI understands the contract. Deterministic software calculates the financial impact.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-950 text-slate-100 antialiased">
        <div className="flex min-h-screen">
          <aside className="w-64 border-r border-slate-800 bg-slate-900 p-5 space-y-4">
            <div className="text-lg font-semibold tracking-tight text-blue-400">MarginPact AI</div>
            <nav className="flex flex-col gap-2 text-sm text-slate-300">
              <a href="/" className="hover:text-white">Executive Dashboard</a>
              <a href="/contracts" className="hover:text-white">Contracts &amp; Clauses</a>
              <a href="/discrepancies" className="hover:text-white">Discrepancies &amp; Recovery</a>
              <a href="/saas" className="hover:text-white">SaaS Waste &amp; Renewals</a>
              <a href="/simulation" className="hover:text-white">Financial Digital Twin</a>
              <a href="/copilot" className="hover:text-white">CFO AI Copilot</a>
            </nav>
          </aside>
          <main className="flex-1 p-8">{children}</main>
        </div>
      </body>
    </html>
  );
}
