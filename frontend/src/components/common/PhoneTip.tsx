import React, { useState } from 'react';

const SEEN_KEY = 'jisr.phoneTip.seen';
const PHONE_QUERY = '(max-width: 767px)';

/** True on a phone-sized screen. */
export function isPhoneScreen(): boolean {
  try {
    return typeof window !== 'undefined' && window.matchMedia(PHONE_QUERY).matches;
  } catch {
    return false;
  }
}

function seenBefore(): boolean {
  try { return localStorage.getItem(SEEN_KEY) === '1'; } catch { return false; }
}

/**
 * A one-time tip on phone-sized screens: the textbook page beside its translation is easier to
 * read on a tablet or laptop. Never blocks: "Continue" hides it for good on this device.
 */
export function PhoneTip() {
  const [show, setShow] = useState(() => isPhoneScreen() && !seenBefore());
  if (!show) return null;
  const dismiss = () => {
    try { localStorage.setItem(SEEN_KEY, '1'); } catch {}
    setShow(false);
  };
  return (
    <div role="note" className="flex items-start gap-3 border-2 border-sky-300 bg-sky-50 p-3 text-sm text-sky-950">
      <span aria-hidden="true" className="text-xl leading-none">📱</span>
      <div className="flex-1 space-y-2">
        <p>
          <span className="font-bold">Tip:</span> for the best view of the textbook page beside its translation, use a
          tablet or laptop. You can keep going on your phone.
        </p>
        <p dir="rtl" lang="ar" className="font-arabic text-sky-900">
          لِأَفْضَلِ عَرْضٍ لِصَفْحَةِ الْكِتَابِ مَعَ تَرْجَمَتِهَا، اسْتَخْدِمِ الْجِهَازَ اللَّوْحِيَّ أَوِ الْحَاسُوبَ.
        </p>
        <button type="button" onClick={dismiss} className="px-3 py-1.5 font-bold bg-sky-800 text-white">
          Continue on phone
        </button>
      </div>
    </div>
  );
}
