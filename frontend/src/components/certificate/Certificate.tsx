import React, { useState } from 'react';
import { Award, Printer, Share2, X } from 'lucide-react';

export type CertificateData = {
  code: string;
  kind: 'stage_a' | 'full';
  course_en: string;
  course_ar: string;
  title_en: string;
  title_ar: string;
  summary_en: string;
  name: string;
  earned_at: string;
};

export const certificateUrl = (code: string) => `${window.location.origin}/certificate/${encodeURIComponent(code)}`;

export const formatEarned = (iso: string) => {
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`);
  return isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' });
};

// Print only the certificate, on one landscape page.
const PRINT_CSS = `
@media print {
  @page { size: A4 landscape; margin: 10mm; }
  body * { visibility: hidden !important; }
  .jisr-cert, .jisr-cert * { visibility: visible !important; }
  .jisr-cert { position: fixed !important; inset: 0 !important; margin: 0 !important; box-shadow: none !important;
               -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .jisr-no-print { display: none !important; }
}`;

/** The certificate itself, as printed and shared. */
export const CertificateSheet: React.FC<{ cert: CertificateData }> = ({ cert }) => (
  <div className="jisr-cert bg-[#FFFBF0] text-slate-900 p-3 sm:p-4" style={{ fontFamily: 'Georgia, serif' }}>
    <style>{PRINT_CSS}</style>
    <div className="border-[6px] border-double border-amber-600 p-5 sm:p-10 text-center space-y-3 sm:space-y-4 h-full flex flex-col justify-center">
      <div className="flex items-center justify-center gap-2 text-emerald-900">
        <span className="font-arabic text-3xl" lang="ar">جِسْر</span>
        <span className="text-sm font-bold tracking-[0.3em] uppercase">JISR Arabic</span>
      </div>
      <p className="text-xs sm:text-sm uppercase tracking-[0.35em] text-amber-700 font-bold">Certificate of achievement</p>
      <p className="text-sm sm:text-base text-slate-600 italic">This certifies that</p>
      <p className="text-3xl sm:text-5xl font-bold text-emerald-950 break-words">{cert.name}</p>
      <p className="text-sm sm:text-base text-slate-600 italic">has successfully completed</p>
      <div>
        <p className="text-xl sm:text-2xl font-bold text-emerald-900">{cert.title_en}</p>
        <p className="font-arabic text-xl sm:text-2xl text-emerald-800 mt-1 !text-center" dir="rtl" lang="ar">{cert.title_ar}</p>
        {cert.kind === 'stage_a' && <p className="text-xs sm:text-sm text-slate-600 mt-1">{cert.course_en}</p>}
      </div>
      <p className="text-xs sm:text-sm text-slate-700 max-w-xl mx-auto">Covering {cert.summary_en}.</p>
      <div className="flex flex-wrap items-end justify-between gap-4 pt-4 sm:pt-6 text-left text-xs sm:text-sm">
        <div>
          <div className="text-slate-500">Awarded</div>
          <div className="font-bold border-t border-slate-400 pt-1 mt-1">{formatEarned(cert.earned_at)}</div>
        </div>
        <Award className="w-12 h-12 sm:w-16 sm:h-16 text-amber-600" aria-hidden="true" />
        <div className="text-right">
          <div className="text-slate-500">Certificate code</div>
          <div className="font-bold font-mono border-t border-slate-400 pt-1 mt-1">{cert.code}</div>
        </div>
      </div>
    </div>
  </div>
);

/** Print / save as PDF and share buttons. */
export const CertificateActions: React.FC<{ cert: CertificateData }> = ({ cert }) => {
  const [note, setNote] = useState('');
  const share = async () => {
    const url = certificateUrl(cert.code);
    const text = `${cert.name} has completed ${cert.title_en} on JISR Arabic!`;
    try {
      if (navigator.share) { await navigator.share({ title: 'JISR Arabic certificate', text, url }); return; }
      await navigator.clipboard.writeText(`${text} ${url}`);
      setNote('Link copied: paste it into WhatsApp, email or a message.');
    } catch (e) {
      if ((e as Error)?.name !== 'AbortError') setNote(url);
    }
  };
  return (
    <div className="jisr-no-print flex flex-wrap items-center gap-2">
      <button type="button" onClick={() => window.print()}
        className="px-3 py-2 text-sm font-bold bg-emerald-900 text-white inline-flex items-center gap-1.5">
        <Printer className="w-4 h-4" /> Print / Save as PDF
      </button>
      <button type="button" onClick={share}
        className="px-3 py-2 text-sm font-bold border-2 border-emerald-900 text-emerald-900 bg-white inline-flex items-center gap-1.5">
        <Share2 className="w-4 h-4" /> Share
      </button>
      {note && <span role="status" className="text-xs text-slate-600 break-all">{note}</span>}
    </div>
  );
};

/** The certificate in a full-screen dialog, with print and share. */
export const CertificateModal: React.FC<{ cert: CertificateData; onClose: () => void }> = ({ cert, onClose }) => (
  <div className="fixed inset-0 z-[80] bg-slate-950/70 overflow-y-auto p-3 sm:p-6" role="dialog" aria-modal="true" aria-label="Certificate"
    onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="max-w-4xl mx-auto bg-white p-3 sm:p-4 space-y-3 shadow-2xl">
      <div className="jisr-no-print flex flex-wrap items-center justify-between gap-2">
        <CertificateActions cert={cert} />
        <button type="button" onClick={onClose} aria-label="Close" className="p-2 text-slate-600 hover:text-slate-900"><X className="w-5 h-5" /></button>
      </div>
      <CertificateSheet cert={cert} />
    </div>
  </div>
);
