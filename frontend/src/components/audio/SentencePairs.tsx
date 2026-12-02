import React from 'react';
import { ArabicWordSpans } from './ArabicWordSpans';

/** Lines when the text has line breaks, otherwise sentences (split after . ? ! or ؟). */
function pieces(text: string, enders: RegExp, preferLines: boolean): string[] {
  const t = (text || '').trim();
  if (!t) return [];
  if (preferLines && t.includes('\n')) return t.split('\n').map((l) => l.trim()).filter(Boolean);
  return t.split(enders).map((s) => s.trim()).filter(Boolean);
}

const AR_ENDERS = /(?<=[.؟!])\s+/;
const EN_ENDERS = /(?<=[.?!])\s+/;

/** The Arabic and English split into matching sentences, or null when they don't pair up. */
export function pairSentences(ar: string, en: string): [string, string][] | null {
  if (!ar?.trim() || !en?.trim()) return null;
  const arPieces = pieces(ar, AR_ENDERS, true);
  for (const enPieces of [pieces(en, EN_ENDERS, true), pieces(en, EN_ENDERS, false)]) {
    if (arPieces.length === enPieces.length) return arPieces.map((a, i) => [a, enPieces[i]]);
  }
  if (ar.includes('\n')) {
    const arSentences = pieces(ar, AR_ENDERS, false);
    const enSentences = pieces(en, EN_ENDERS, false);
    if (arSentences.length === enSentences.length) return arSentences.map((a, i) => [a, enSentences[i]]);
  }
  return null;
}

type Props = {
  ar: string;
  en?: string | null;
  /** Classes for the Arabic text (passed to ArabicWordSpans). */
  arClassName?: string;
  /** Classes for each English line. */
  enClassName?: string;
  /** Shown above the English when it can't be paired (e.g. "English Translation:"). */
  enLabel?: React.ReactNode;
  /** Classes for the English block when it can't be paired. */
  enBlockClassName?: string;
  divider?: string;
};

/**
 * Arabic with its English: each sentence shows its English meaning directly underneath it.
 * When the Arabic and English don't split into the same number of sentences, the Arabic comes
 * first and the English below it, line by line, so no meaning sits under the wrong sentence.
 */
export function SentencePairs({ ar, en, arClassName = '', enClassName = 'text-xs text-slate-600 italic',
  enLabel, enBlockClassName, divider = 'border-slate-200' }: Props) {
  const pairs = en ? pairSentences(ar, en) : null;
  if (pairs) {
    return (
      <div className="space-y-1.5">
        {pairs.map(([a, e], i) => (
          <div key={i} className={i < pairs.length - 1 ? `pb-1.5 border-b border-dashed ${divider}` : ''}>
            <div className="text-right" dir="rtl"><ArabicWordSpans text={a} className={arClassName} /></div>
            <div dir="ltr" className={`text-right font-sans ${enClassName}`}>{e}</div>
          </div>
        ))}
      </div>
    );
  }
  const arLines = (ar || '').split('\n').map((l) => l.trim()).filter(Boolean);
  const enLines = (en || '').split('\n').map((l) => l.trim()).filter(Boolean);
  return (
    <div className="space-y-1.5">
      <div className="text-right space-y-1" dir="rtl">
        {arLines.map((line, i) => <div key={i}><ArabicWordSpans text={line} className={arClassName} /></div>)}
      </div>
      {enLines.length > 0 && (
        <div dir="ltr" className={`text-left font-sans ${enBlockClassName ?? enClassName}`}>
          {enLabel}
          {enLines.map((line, i) => <div key={i}>{line}</div>)}
        </div>
      )}
    </div>
  );
}
