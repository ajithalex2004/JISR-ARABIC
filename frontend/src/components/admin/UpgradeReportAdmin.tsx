import React, { useEffect, useState } from 'react';
import { api } from '../../services/api';

type Row = {
  source: string;
  label: string;
  shown: number;
  clicked: number;
  checkout_started: number;
  payments: number;
  revenue: Record<string, number>;
  revenue_usd: number;
  click_rate_pct: number | null;
  payment_rate_pct: number | null;
};
type Report = {
  days: number;
  sources: Row[];
  totals: { shown: number; clicked: number; checkout_started: number; payments: number; revenue_usd: number };
  unattributed: { payments: number; revenue: Record<string, number>; revenue_usd: number };
};

const money = (r: Record<string, number>) =>
  Object.entries(r).map(([c, n]) => `${c} ${n.toFixed(2)}`).join(' + ') || '—';
const pct = (n: number | null) => (n === null ? '—' : `${n}%`);

/** Which upgrade prompts are seen, clicked and lead to payments. */
export function UpgradeReportAdmin() {
  const [days, setDays] = useState(30);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    setError('');
    api.adminUpgradeReport(days)
      .then((r: Report) => { if (!cancelled) setReport(r); })
      .catch((e: Error) => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [days]);

  return <section className="border border-slate-300 bg-white p-4 space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h2 className="font-bold text-emerald-950">Upgrade prompts</h2>
        <p className="text-sm text-slate-600">Which prompts parents and students see and click, and which lead to payments.</p>
      </div>
      <label className="text-sm flex items-center gap-2">Period
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="border border-slate-400 px-2 py-1">
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
          <option value={365}>Last 12 months</option>
        </select>
      </label>
    </div>
    {error && <p role="alert" className="text-red-700 text-sm">{error}</p>}
    {report && <>
      <div className="grid gap-2 grid-cols-2 sm:grid-cols-5 text-sm">
        {([['Shown', report.totals.shown], ['Clicked', report.totals.clicked], ['Checkouts started', report.totals.checkout_started],
          ['Payments from prompts', report.totals.payments], ['Revenue from prompts (USD)', `$${report.totals.revenue_usd.toFixed(2)}`]] as const)
          .map(([label, value]) => <div key={label} className="border border-slate-200 bg-slate-50 p-3">
            <div className="text-xs text-slate-500">{label}</div><div className="text-lg font-bold">{value}</div>
          </div>)}
      </div>
      {report.sources.length === 0 ? <p className="text-sm text-slate-500">No upgrade prompts recorded in this period yet.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-slate-500 border-b">
              <th className="py-2 pr-3">Prompt</th><th className="py-2 pr-3 text-right">Shown</th><th className="py-2 pr-3 text-right">Clicked</th>
              <th className="py-2 pr-3 text-right">Click rate</th><th className="py-2 pr-3 text-right">Checkouts</th>
              <th className="py-2 pr-3 text-right">Payments</th><th className="py-2 pr-3 text-right">Paid / clicked</th><th className="py-2 pr-3">Revenue</th>
            </tr></thead>
            <tbody>
              {report.sources.map((r) => <tr key={r.source} className="border-b border-slate-100">
                <td className="py-2 pr-3 font-semibold text-slate-900" title={r.source}>{r.label}</td>
                <td className="py-2 pr-3 text-right font-mono">{r.shown}</td>
                <td className="py-2 pr-3 text-right font-mono">{r.clicked}</td>
                <td className="py-2 pr-3 text-right font-mono">{pct(r.click_rate_pct)}</td>
                <td className="py-2 pr-3 text-right font-mono">{r.checkout_started}</td>
                <td className="py-2 pr-3 text-right font-mono font-bold">{r.payments}</td>
                <td className="py-2 pr-3 text-right font-mono">{pct(r.payment_rate_pct)}</td>
                <td className="py-2 pr-3 font-mono">{money(r.revenue)}</td>
              </tr>)}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-slate-500">
        Payments not from a prompt (e.g. straight from the plans page): {report.unattributed.payments}, {money(report.unattributed.revenue)}.
        A click is credited for 7 days, so a parent who signs up first and pays later still counts. Renewals of a
        subscription are not counted again. Cards and some buttons only count "Clicked" (buttons have no "Shown").
      </p>
    </>}
  </section>;
}
