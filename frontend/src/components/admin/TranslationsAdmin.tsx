import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../services/api';

type Item = {
  key: string;
  arabic: string;
  english: string;
  source: 'ai' | 'web' | 'teacher';
  machine_english: string | null;
  corrected_at: string | null;
};

/** Teachers check the English shown under textbook lines and correct it; a correction is kept for good. */
export function TranslationsAdmin() {
  const [q, setQ] = useState('');
  const [search, setSearch] = useState('');
  const [source, setSource] = useState<'' | 'teacher' | 'machine'>('');
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(() => {
    setError('');
    api.adminTranslations(search, source, offset)
      .then((r) => { setItems(r.items || []); setTotal(r.total || 0); })
      .catch((e: Error) => setError(e.message));
  }, [search, source, offset]);
  useEffect(load, [load]);

  const save = async (item: Item) => {
    const english = (drafts[item.key] ?? item.english).trim();
    if (!english || english === item.english) return;
    setBusy(item.key); setError(''); setNote('');
    try {
      await api.adminCorrectTranslation(item.key, english);
      setDrafts((d) => { const n = { ...d }; delete n[item.key]; return n; });
      setNote('Saved. Learners see the corrected English from now on.');
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    } finally { setBusy(''); }
  };
  const undo = async (item: Item) => {
    if (!window.confirm('Put the machine translation back for this line?')) return;
    setBusy(item.key); setError(''); setNote('');
    try { await api.adminUndoTranslation(item.key); setNote('The machine translation is back.'); load(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not undo'); }
    finally { setBusy(''); }
  };

  return <section className="border border-slate-300 bg-white p-4 space-y-4">
    <div>
      <h2 className="font-bold text-emerald-950">Translations</h2>
      <p className="text-sm text-slate-600">
        The English shown under each textbook line. Every line is translated once and kept; correct a line here and
        learners see your English everywhere it appears. Lines appear here after their page has been opened once.
      </p>
    </div>
    <form className="flex flex-wrap items-end gap-3 text-sm" onSubmit={(e) => { e.preventDefault(); setOffset(0); setSearch(q); }}>
      <label className="flex flex-col gap-1 grow min-w-[14rem]">Search Arabic or English (vowel marks don't matter)
        <input value={q} onChange={(e) => setQ(e.target.value)} className="border border-slate-400 px-2 py-1" dir="auto"
          placeholder="أنظر إلى الصور · look at the pictures" />
      </label>
      <label className="flex flex-col gap-1">Show
        <select value={source} onChange={(e) => { setOffset(0); setSource(e.target.value as typeof source); }} className="border border-slate-400 px-2 py-1">
          <option value="">All lines</option>
          <option value="teacher">Teacher-corrected</option>
          <option value="machine">Machine-translated</option>
        </select>
      </label>
      <button type="submit" className="px-3 py-1.5 font-bold bg-emerald-900 text-white">Search</button>
      <span className="pb-1 text-slate-500">{total} line{total === 1 ? '' : 's'}</span>
    </form>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {note && <p role="status" className="text-sm text-emerald-800">{note}</p>}

    <ul className="space-y-3">
      {items.length === 0 && !error && <li className="text-sm text-slate-500">No lines match.</li>}
      {items.map((t) => {
        const draft = drafts[t.key] ?? t.english;
        const changed = draft.trim() !== t.english;
        return <li key={t.key} className="border border-slate-200 p-3 space-y-2">
          <div className="flex items-start justify-between gap-3">
            <p dir="rtl" lang="ar" className="font-arabic text-lg text-slate-900 leading-loose">{t.arabic}</p>
            <span className={`shrink-0 px-2 py-0.5 text-xs font-bold ${t.source === 'teacher' ? 'bg-sky-100 text-sky-900' : 'bg-slate-100 text-slate-700'}`}>
              {t.source === 'teacher' ? 'Teacher-corrected' : 'Machine'}
            </span>
          </div>
          <label className="block text-xs font-semibold text-slate-600">English
            <textarea aria-label="English for this line" value={draft} rows={Math.min(4, Math.max(1, Math.ceil(draft.length / 80)))}
              onChange={(e) => setDrafts((d) => ({ ...d, [t.key]: e.target.value }))}
              className="mt-1 w-full border border-slate-300 p-2 text-sm font-normal text-slate-900" />
          </label>
          {t.source === 'teacher' && t.machine_english && <p className="text-xs text-slate-500">Machine: {t.machine_english}</p>}
          <div className="flex gap-2">
            <button type="button" disabled={!changed || busy === t.key} onClick={() => save(t)}
              className="px-3 py-1 text-sm font-bold bg-emerald-800 text-white disabled:opacity-40">
              {busy === t.key ? 'Saving…' : 'Save correction'}
            </button>
            {changed && <button type="button" onClick={() => setDrafts((d) => { const n = { ...d }; delete n[t.key]; return n; })}
              className="px-3 py-1 text-sm border border-slate-400">Cancel</button>}
            {t.source === 'teacher' && !changed && <button type="button" disabled={busy === t.key} onClick={() => undo(t)}
              className="px-3 py-1 text-sm border border-amber-600 text-amber-800">Undo correction</button>}
          </div>
        </li>;
      })}
    </ul>
    {total > 50 && <div className="flex items-center gap-3 text-sm">
      <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))} className="px-3 py-1 border border-slate-400 disabled:opacity-40">Previous</button>
      <span>{offset + 1}–{Math.min(total, offset + 50)} of {total}</span>
      <button type="button" disabled={offset + 50 >= total} onClick={() => setOffset(offset + 50)} className="px-3 py-1 border border-slate-400 disabled:opacity-40">Next</button>
    </div>}
  </section>;
}
