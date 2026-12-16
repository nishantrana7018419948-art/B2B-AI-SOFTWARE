"use client";
import React, { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";

interface DashboardSummary {
  total_monitored_spend: string;
  potential_financial_leakage: string;
  verified_approved_recovery: string;
  disputed_recovery: string;
  confirmed_recovered_money: string;
  active_contracts: number;
  pending_approvals: number;
}

export default function ExecutiveDashboard() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = typeof window !== "undefined" ? localStorage.getItem("marginpact_token") || "" : "";
    if (!token) return;
    apiFetch<DashboardSummary>("/api/v1/dashboard/summary", token)
      .then(setSummary)
      .catch((e) => setError(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Executive Financial Recovery Dashboard</h1>
      {error && <div className="rounded border border-red-700 bg-red-950 p-3 text-sm text-red-200">{error}</div>}
      {!summary ? (
        <div className="rounded border border-slate-800 bg-slate-900 p-6 text-slate-400">
          Sign in or run the local demonstration workflow (`python3 demo/run_demo.py`) to populate live tenant KPIs.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <div className="rounded border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Total Monitored Spend</div>
            <div className="mt-1 text-2xl font-bold">{summary.total_monitored_spend}</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Potential Financial Leakage</div>
            <div className="mt-1 text-2xl font-bold text-amber-400">{summary.potential_financial_leakage}</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900 p-4">
            <div className="text-xs text-slate-400">Confirmed Recovered Money</div>
            <div className="mt-1 text-2xl font-bold text-emerald-400">{summary.confirmed_recovered_money}</div>
          </div>
        </div>
      )}
    </div>
  );
}
