import React, { useEffect, useRef, useState } from 'react';
import { MessageSquare, X } from 'lucide-react';
import { api } from '../../services/api';
import { onOpenFeedback } from '../../services/feedbackBus';

type Props = {
  /** Where the app is (the current screen), sent with the feedback. */
  page: string;
  signedIn: boolean;
  childId?: string;
  grade?: number;
};

const KINDS = [
  { key: 'bug', label: 'Something is wrong' },
  { key: 'curriculum', label: 'A word, page or translation is wrong' },
  { key: 'feature', label: 'An idea' },
  { key: 'general', label: 'Something else' },
];

/**
 * The Feedback button (always on screen, above the audio bar) and its window. Visitors can send
 * feedback too, with an optional email for a reply; a signed-in parent's email is taken from
 * their account. The screen they were on and their child's class go with it.
 */
export function FeedbackDialog({ page, signedIn, childId, grade }: Props) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState('bug');
  const [text, setText] = useState('');
  const [email, setEmail] = useState('');
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => onOpenFeedback(() => setOpen(true)), []);
  useEffect(() => { if (open) { setSent(false); setError(''); setTimeout(() => box.current?.focus(), 0); } }, [open]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  const send = async () => {
    if (!text.trim()) { setError('Please write a few words first.'); return; }
    setSending(true); setError('');
    try {
      await api.sendFeedback({ comment: text.trim(), category: kind, page, child_id: childId, grade,
        contact_email: !signedIn && email.trim() ? email.trim() : undefined });
      setSent(true); setText(''); setEmail('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not send. Please try again.');
    } finally {
      setSending(false);
    }
  };

  return <>
    <button type="button" onClick={() => setOpen(true)}
      className="fixed z-40 right-3 bottom-16 md:bottom-20 flex items-center gap-1.5 px-3 py-2 rounded-full bg-[#58337E] text-white text-xs font-bold shadow-lg hover:bg-[#6C5CE7]"
      aria-haspopup="dialog">
      <MessageSquare className="w-4 h-4" />
      Feedback
    </button>

    {open && <div className="fixed inset-0 z-[60] bg-black/40 flex items-end sm:items-center justify-center p-0 sm:p-4" onClick={() => setOpen(false)}>
      <div role="dialog" aria-modal="true" aria-labelledby="feedback-title" onClick={(e) => e.stopPropagation()}
        className="w-full sm:max-w-md bg-white rounded-t-2xl sm:rounded-2xl shadow-xl p-5 space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="feedback-title" className="text-lg font-black text-slate-900">Send feedback</h2>
            <p className="text-xs text-slate-500">Tell us what to fix or improve. We read every message.</p>
          </div>
          <button type="button" onClick={() => setOpen(false)} aria-label="Close" className="p-1 text-slate-500 hover:text-slate-900"><X className="w-5 h-5" /></button>
        </div>

        {sent ? <div role="status" className="space-y-3">
          <p className="p-3 bg-emerald-50 border border-emerald-300 text-emerald-900 text-sm font-semibold">
            Thank you! Your feedback has been sent. شُكْرًا لَكَ!
          </p>
          <button type="button" onClick={() => setOpen(false)} className="w-full py-2 font-bold bg-[#58337E] text-white">Done</button>
        </div> : <>
          <fieldset className="flex flex-wrap gap-1.5">
            <legend className="sr-only">What is it about?</legend>
            {KINDS.map((k) => <button key={k.key} type="button" onClick={() => setKind(k.key)} aria-pressed={kind === k.key}
              className={`px-2.5 py-1 rounded-full border text-xs font-semibold ${kind === k.key ? 'bg-[#58337E] text-white border-[#58337E]' : 'bg-white text-slate-700 border-slate-300'}`}>
              {k.label}
            </button>)}
          </fieldset>
          <label className="block text-sm font-semibold text-slate-800">Your message
            <textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} rows={5} maxLength={4000}
              placeholder="What happened, or what would help? You can write in English or Arabic."
              className="mt-1 w-full border border-slate-300 rounded-lg p-2 text-sm font-normal" />
          </label>
          {!signedIn && <label className="block text-sm font-semibold text-slate-800">Your email (optional, if you'd like a reply)
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={255}
              className="mt-1 w-full border border-slate-300 rounded-lg p-2 text-sm font-normal" />
          </label>}
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
          <button type="button" onClick={send} disabled={sending}
            className="w-full py-2.5 font-bold bg-[#58337E] text-white disabled:opacity-60">
            {sending ? 'Sending…' : 'Send feedback'}
          </button>
        </>}
      </div>
    </div>}
  </>;
}
