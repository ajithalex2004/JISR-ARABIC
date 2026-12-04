import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../services/api';

type Item = {
  id: string;
  comment: string;
  category: string;
  page: string | null;
  grade: number | null;
  contact_email: string | null;
  status: 'new' | 'fixed';
  created_at: string | null;
  resolved_at: string | null;
};

const KIND: Record<string, string> = {
  bug: 'Something is wrong',
  curriculum: 'Word, page or translation',
  feature: 'Idea',
  general: 'Other',
};

const when = (iso: string | null) => (iso ? new Date(iso + (iso.endsWith('Z') ? '' : 'Z')).toLocaleString() : '');

/** Feedback sent with the app's Feedback button: newest first, marked fixed when dealt with. */
export function FeedbackAdmin() {
  const [show, setShow] = useState<'new' | 'fixed' | ''>('new');
  const [items, setItems] = useState<Item[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');

  const load = useCallback(() => {
    setError('');
    api.adminFeedback(show).then(setItems).catch((e: Error) => setError(e.message));
  }, [show]);
  useEffect(load, [load]);

  const mark = async (item: Item, status: 'new' | 'fixed') => {
    setBusy(item.id);
    try {
      await api.adminFeedbackStatus(item.id, status);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not update');
    } finally {
      setBusy('');
    }
  };

  return <section className="border border-slate-300 bg-white p-4 space-y-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="font-bold text-emerald-950">Feedback</h2>
        <p className="text-sm text-slate-600">What parents and learners sent with the Feedback button, newest first.</p>
      </div>
      <label className="text-sm flex flex-col gap-1">Show
        <select value={show} onChange={(e) => setShow(e.target.value as typeof show)} className="border border-slate-400 px-2 py-1">
          <option value="new">New</option>
          <option value="fixed">Fixed</option>
          <option value="">All</option>
        </select>
      </label>
    </div>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {items.length === 0 && !error && <p className="text-sm text-slate-500">No feedback here yet.</p>}
    <ul className="space-y-3">
      {items.map((f) => <li key={f.id} className="border border-slate-200 p-3 space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className={`px-2 py-0.5 font-bold ${f.status === 'fixed' ? 'bg-emerald-100 text-emerald-900' : 'bg-amber-100 text-amber-900'}`}>
            {f.status === 'fixed' ? 'Fixed' : 'New'}
          </span>
          <span className="px-2 py-0.5 bg-slate-100 text-slate-700 font-semibold">{KIND[f.category] || f.category}</span>
          <span className="text-slate-500">{when(f.created_at)}</span>
          {f.page && <span className="text-slate-500">· screen: {f.page}</span>}
          {f.grade && <span className="text-slate-500">· Class {f.grade}</span>}
        </div>
        <p className="text-sm text-slate-900 whitespace-pre-wrap" dir="auto">{f.comment}</p>
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="text-slate-600">
            {f.contact_email ? <a className="text-emerald-800 underline" href={`mailto:${f.contact_email}`}>{f.contact_email}</a> : 'No email (visitor)'}
          </span>
          {f.status === 'fixed'
            ? <button type="button" disabled={busy === f.id} onClick={() => mark(f, 'new')} className="px-3 py-1 font-bold border border-slate-400 text-slate-700 disabled:opacity-50">Mark as new</button>
            : <button type="button" disabled={busy === f.id} onClick={() => mark(f, 'fixed')} className="px-3 py-1 font-bold bg-emerald-800 text-white disabled:opacity-50">Mark fixed</button>}
        </div>
      </li>)}
    </ul>
  </section>;
}
