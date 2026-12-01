import React, { useEffect, useState } from 'react';
import { ArrowRight, BadgeCheck } from 'lucide-react';
import { API_BASE } from '../../services/api';
import { CertificateActions, CertificateData, CertificateSheet } from './Certificate';

/** Public page for a shared certificate (/certificate/<code>): shows it as verified and invites new families in. */
export default function CertificatePage({ code }: { code: string }) {
  const [cert, setCert] = useState<CertificateData | null>(null);
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>('loading');

  useEffect(() => {
    document.title = 'Certificate · JISR Arabic';
    fetch(`${API_BASE}/api/modules/foundation/certificates/verify/${encodeURIComponent(code)}`)
      .then(async (res) => {
        if (res.status === 404) return setState('missing');
        if (!res.ok) throw new Error(String(res.status));
        setCert(await res.json());
        setState('ok');
      })
      .catch(() => setState('error'));
  }, [code]);

  return (
    <div className="min-h-screen bg-[#140B22] text-white">
      <header className="jisr-no-print max-w-4xl mx-auto px-4 py-4 flex items-center justify-between">
        <a href="/welcome" className="flex items-center gap-2 text-amber-300">
          <span className="font-arabic text-2xl" lang="ar">جِسْر</span><span className="font-bold tracking-widest text-sm">JISR ARABIC</span>
        </a>
      </header>
      <main className="max-w-4xl mx-auto px-4 pb-12 space-y-5">
        {state === 'loading' && <p role="status" className="text-center text-slate-300 py-16">Checking the certificate…</p>}
        {state === 'missing' && (
          <div className="bg-white text-slate-900 p-6 text-center space-y-2">
            <h1 className="text-xl font-black">Certificate not found</h1>
            <p className="text-sm text-slate-600">No JISR Arabic certificate has the code <span className="font-mono font-bold">{code}</span>. Check the code on the printed certificate.</p>
          </div>
        )}
        {state === 'error' && <p role="alert" className="text-center text-red-200 py-16">The certificate could not be checked right now. Please try again shortly.</p>}
        {cert && <>
          <div className="jisr-no-print flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-2 text-emerald-300 font-bold">
              <BadgeCheck className="w-5 h-5" /> Verified: this certificate was awarded by JISR Arabic.
            </p>
            <div className="bg-white p-1"><CertificateActions cert={cert} /></div>
          </div>
          <div className="shadow-2xl"><CertificateSheet cert={cert} /></div>
          <section className="jisr-no-print bg-emerald-950 border-2 border-amber-400 p-5 sm:p-6 grid gap-4 sm:grid-cols-[1fr_auto] items-center">
            <div>
              <h2 className="text-lg sm:text-xl font-black text-amber-300">Start your child's Arabic journey too</h2>
              <p className="text-sm text-emerald-100 mt-1">
                Foundation to Basic Arabic teaches the letters, reading rules and first grammar, step by step, for CBSE learners in the UAE.
                Stage A is free, with no card needed.
              </p>
            </div>
            <a href="/?view=foundation" className="px-5 py-3 bg-amber-400 text-slate-950 font-black inline-flex items-center justify-center gap-2">
              Start Stage A free <ArrowRight className="w-4 h-4" />
            </a>
          </section>
        </>}
      </main>
    </div>
  );
}
