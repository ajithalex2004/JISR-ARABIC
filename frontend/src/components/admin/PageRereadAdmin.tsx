import React, { useCallback, useEffect, useState } from 'react';
import { API_BASE, api } from '../../services/api';

type Outcome = 'replaced' | 'kept' | 'no_image' | 'failed' | 'restored' | 'at_upload' | 'teacher_checked' | 'not_yet';
type Book = { edition_id: string; pages: number; outcomes: Partial<Record<Outcome, number>> };
type PageRow = { edition_id: string; pdf_page: number; printed_page: number; outcome: Outcome; reread_at: string | null; has_original: boolean };
type PageDetail = PageRow & { text: string; original_text: string | null; has_image: boolean; reviewed_at: string | null };

const LABELS: Record<Outcome, string> = {
  replaced: 'Re-read (new text)',
  at_upload: 'Read from image at upload',
  kept: 'Kept old text (new reading too short)',
  no_image: 'No scan image',
  failed: 'Failed',
  restored: 'Old text restored',
  teacher_checked: 'Teacher-checked',
  not_yet: 'Not re-read yet',
};
const TONE: Record<Outcome, string> = {
  replaced: 'bg-emerald-100 text-emerald-900', at_upload: 'bg-emerald-100 text-emerald-900',
  teacher_checked: 'bg-sky-100 text-sky-900', not_yet: 'bg-slate-100 text-slate-700',
  kept: 'bg-amber-100 text-amber-900', restored: 'bg-amber-100 text-amber-900',
  no_image: 'bg-red-100 text-red-900', failed: 'bg-red-100 text-red-900',
};

const bookName = (id: string) => {
  const m = id.match(/^moe_gr(\d{1,2})_vol(\d)_/);
  return m ? `Class ${m[1]} · Term ${m[2]}` : id;
};

/** Scanned pages read again from their images: progress, and a page-by-page check against the scan. */
export function PageRereadAdmin() {
  const [status, setStatus] = useState<{ by_outcome: Record<string, number>; remaining: number } | null>(null);
  const [books, setBooks] = useState<Book[]>([]);
  const [edition, setEdition] = useState('');
  const [outcome, setOutcome] = useState('');
  const [freeOnly, setFreeOnly] = useState(true);
  const [pages, setPages] = useState<PageRow[]>([]);
  const [open, setOpen] = useState<PageDetail | null>(null);
  const [showOld, setShowOld] = useState(false);
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  const loadSummary = useCallback(() => {
    api.adminPageRereadStatus().then(setStatus).catch((e: Error) => setError(e.message));
    api.adminPageRereadBooks().then((r) => setBooks(r.books || [])).catch(() => undefined);
  }, []);
  const loadPages = useCallback(() => {
    api.adminPageRereadPages({ edition_id: edition, outcome, free_only: freeOnly })
      .then((r) => setPages(r.pages || [])).catch((e: Error) => setError(e.message));
  }, [edition, outcome, freeOnly]);

  useEffect(loadSummary, [loadSummary]);
  useEffect(loadPages, [loadPages]);

  const openPage = (row: PageRow) => {
    setError(''); setNote(''); setShowOld(false);
    api.adminPageRereadPage(row.edition_id, row.pdf_page).then(setOpen).catch((e: Error) => setError(e.message));
  };
  const act = async (label: string, run: () => Promise<unknown>, after?: (r: any) => void) => {
    if (!open) return;
    setBusy(label); setError(''); setNote('');
    try {
      const result = await run();
      after?.(result);
      const fresh = await api.adminPageRereadPage(open.edition_id, open.pdf_page);
      setOpen(fresh);
      loadSummary(); loadPages();
    } catch (e) {
      setError(e instanceof Error ? e.message : `${label} failed`);
    } finally {
      setBusy('');
    }
  };

  const total = status ? Object.values(status.by_outcome).reduce((a, b) => a + b, 0) : 0;
  const done = status ? total - status.remaining : 0;

  return <section className="border border-slate-300 bg-white p-4 space-y-4">
    <div>
      <h2 className="font-bold text-emerald-950">Page re-reading</h2>
      <p className="text-sm text-slate-600">
        Read & Decode pages are being read again from their scans, in reading order, keeping the printed vowel marks.
        Check a page against its scan, then approve it, re-read it, or put its old text back.
      </p>
    </div>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}

    {status && <div className="space-y-2">
      <div className="flex justify-between text-sm font-bold text-slate-700">
        <span>{done} of {total} pages done</span><span>{status.remaining} left</span>
      </div>
      <div className="h-2.5 bg-slate-100" role="progressbar" aria-valuenow={total ? Math.round(done / total * 100) : 0} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-2.5 bg-emerald-700" style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        {Object.entries(status.by_outcome).map(([k, n]) => (
          <span key={k} className={`px-2 py-1 font-semibold ${TONE[k as Outcome] || 'bg-slate-100'}`}>{LABELS[k as Outcome] || k}: {n}</span>
        ))}
      </div>
    </div>}

    <div className="flex flex-wrap items-end gap-3 text-sm">
      <label className="flex flex-col gap-1">Book
        <select value={edition} onChange={(e) => setEdition(e.target.value)} className="border border-slate-400 px-2 py-1">
          <option value="">All books</option>
          {books.map((b) => <option key={b.edition_id} value={b.edition_id}>{bookName(b.edition_id)} ({b.pages} pages)</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1">Result
        <select value={outcome} onChange={(e) => setOutcome(e.target.value)} className="border border-slate-400 px-2 py-1">
          <option value="">Any</option>
          {(Object.keys(LABELS) as Outcome[]).map((k) => <option key={k} value={k}>{LABELS[k]}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-2 pb-1">
        <input type="checkbox" checked={freeOnly} onChange={(e) => setFreeOnly(e.target.checked)} /> Free Chapter 1 pages only
      </label>
      <span className="pb-1 text-slate-500">{pages.length} pages</span>
    </div>

    <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
      <ul className="border border-slate-200 max-h-[36rem] overflow-y-auto divide-y divide-slate-100 text-sm" aria-label="Pages">
        {pages.length === 0 && <li className="p-3 text-slate-500">No pages match.</li>}
        {pages.map((p) => {
          const active = open?.edition_id === p.edition_id && open?.pdf_page === p.pdf_page;
          return <li key={`${p.edition_id}-${p.pdf_page}`}>
            <button type="button" onClick={() => openPage(p)}
              className={`w-full text-left px-3 py-2 ${active ? 'bg-emerald-50' : 'hover:bg-slate-50'}`}>
              <div className="font-semibold text-slate-900">{bookName(p.edition_id)} · page {p.printed_page}</div>
              <span className={`inline-block mt-0.5 px-1.5 text-[11px] font-semibold ${TONE[p.outcome]}`}>{LABELS[p.outcome]}</span>
            </button>
          </li>;
        })}
      </ul>

      {!open ? <p className="text-sm text-slate-500 p-4">Choose a page to check it against its scan.</p> : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-900">{bookName(open.edition_id)} · printed page {open.printed_page} (PDF page {open.pdf_page})</h3>
              <span className={`inline-block px-2 py-0.5 text-xs font-semibold ${TONE[open.outcome]}`}>{LABELS[open.outcome]}</span>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={!!busy || open.outcome === 'teacher_checked'}
                onClick={() => act('Approve', () => api.teacherReviewPage(open.edition_id, open.pdf_page, 'Checked against the scan (page re-reading)'),
                  () => setNote('Approved: this page is marked teacher-checked and will not be re-read.'))}
                className="px-3 py-1.5 text-sm font-bold bg-emerald-900 text-white disabled:opacity-50">
                {busy === 'Approve' ? 'Saving…' : 'Approve'}
              </button>
              <button type="button" disabled={!!busy || open.outcome === 'teacher_checked'}
                onClick={() => act('Re-read', () => api.adminPageRereadRun(open.edition_id, open.pdf_page),
                  (r) => setNote(`Re-read: ${LABELS[(r?.outcome as Outcome)] || r?.outcome}.`))}
                className="px-3 py-1.5 text-sm font-bold border-2 border-emerald-900 text-emerald-900 disabled:opacity-50">
                {busy === 'Re-read' ? 'Reading the scan…' : 'Re-read now'}
              </button>
              <button type="button" disabled={!!busy || !open.original_text}
                onClick={() => { if (window.confirm('Put back the text this page had before it was re-read?')) act('Restore', () => api.adminPageRereadRestore(open.edition_id, open.pdf_page), () => setNote('The old text is back.')); }}
                className="px-3 py-1.5 text-sm font-bold border-2 border-amber-600 text-amber-800 disabled:opacity-50">
                {busy === 'Restore' ? 'Restoring…' : 'Restore old text'}
              </button>
            </div>
          </div>
          {note && <p role="status" className="text-sm text-emerald-800">{note}</p>}
          <div className="grid gap-3 md:grid-cols-2">
            <div className="border border-slate-200 bg-slate-50">
              <div className="px-3 py-1.5 text-xs font-bold text-slate-600 border-b">Scan</div>
              {open.has_image
                ? <img src={`${API_BASE}/api/admin/page-image/${open.pdf_page}?edition_id=${encodeURIComponent(open.edition_id)}`}
                    alt={`Scan of printed page ${open.printed_page}`} className="w-full" loading="lazy" />
                : <p className="p-3 text-sm text-slate-500">No scan image for this page.</p>}
            </div>
            <div className="border border-slate-200">
              <div className="px-3 py-1.5 text-xs font-bold text-slate-600 border-b flex justify-between items-center">
                <span>{showOld ? 'Old text (before re-reading)' : 'Text learners see now'}</span>
                {open.original_text && <button type="button" onClick={() => setShowOld(!showOld)} className="text-emerald-800 underline">
                  {showOld ? 'Show current text' : 'Compare with old text'}
                </button>}
              </div>
              <pre dir="rtl" lang="ar" className="p-3 whitespace-pre-wrap font-arabic text-lg leading-loose text-slate-900 max-h-[40rem] overflow-y-auto">
                {(showOld ? open.original_text : open.text) || '—'}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  </section>;
}
