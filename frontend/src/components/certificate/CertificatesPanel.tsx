import React, { useEffect, useState } from 'react';
import { Award, Lock } from 'lucide-react';
import { api } from '../../services/api';
import { CertificateData, CertificateModal, formatEarned } from './Certificate';

type Progress = { kind: string; title_en: string; done: number; total: number };

interface Props {
  childId: string;
  /** Re-check when this changes (e.g. the number of finished lessons). */
  refreshKey?: unknown;
  /** Only show earned certificates (no progress towards the others). */
  earnedOnly?: boolean;
}

/** A learner's Foundation certificates: open, print and share the earned ones; progress towards the rest. */
export const CertificatesPanel: React.FC<Props> = ({ childId, refreshKey, earnedOnly = false }) => {
  const [earned, setEarned] = useState<CertificateData[]>([]);
  const [progress, setProgress] = useState<Progress[]>([]);
  const [open, setOpen] = useState<CertificateData | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.getFoundationCertificates(childId)
      .then((r) => { if (!cancelled) { setEarned(r.earned || []); setProgress(r.progress || []); } })
      .catch(() => undefined);  // the certificates are extra: never break the page around them
    return () => { cancelled = true; };
  }, [childId, refreshKey]);

  if (!earned.length && (earnedOnly || !progress.length)) return null;
  return (
    <div className="space-y-2">
      <div className="text-xs font-bold text-slate-700">Certificates</div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        {earned.map((c) => (
          <button key={c.code} type="button" onClick={() => setOpen(c)}
            className="text-left p-3 border-2 border-amber-500 bg-amber-50 hover:bg-amber-100 flex items-start gap-2">
            <Award className="w-6 h-6 text-amber-600 shrink-0" />
            <span>
              <span className="block text-sm font-black text-slate-900">{c.title_en}</span>
              <span className="block text-xs text-slate-600">Earned {formatEarned(c.earned_at)} · View, print or share</span>
            </span>
          </button>
        ))}
        {!earnedOnly && progress.map((p) => (
          <div key={p.kind} className="p-3 border-2 border-dashed border-slate-300 bg-slate-50 flex items-start gap-2">
            <Lock className="w-5 h-5 text-slate-400 shrink-0" />
            <span>
              <span className="block text-sm font-bold text-slate-700">{p.title_en}</span>
              <span className="block text-xs text-slate-500">{p.done} of {p.total} lessons: finish them all to earn this certificate</span>
            </span>
          </div>
        ))}
      </div>
      {open && <CertificateModal cert={open} onClose={() => setOpen(null)} />}
    </div>
  );
};
