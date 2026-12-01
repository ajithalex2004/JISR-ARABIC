import React, { createContext, useContext, useEffect } from 'react';
import { trackShown } from '../../services/upgradeTracking';
import { CheckCircle2, Lock, Sparkles } from 'lucide-react';
import { both } from './pricing';

/** Why the learner is being asked to upgrade: shapes the headline and what the plan opens. */
export type UpgradeReason = 'chapter' | 'term' | 'ask_fahim' | 'foundation' | 'foundation_stage';

export interface UpgradeRequest {
  reason: UpgradeReason;
  grade?: number;
  term?: number;
  chapterName?: string;
  /** For a locked Foundation stage: its letter and English title. */
  stage?: string;
  stageTitle?: string;
  /** Which prompt this is, for the upgrade report (defaults to "<reason>_card"). */
  source?: string;
}

interface UpgradeContextValue {
  /** guest: not signed in; student: PIN login (can't pay); parent: can buy; staff: never prompted. */
  viewer: 'guest' | 'student' | 'parent' | 'staff';
  /** The learner already has a paid plan (any term): no Ask Fahim or Foundation prompts then. */
  hasPlan: boolean;
  /** Opens the plans screen (or sign-up for a guest). */
  open: (request: UpgradeRequest) => void;
}

const UpgradeContext = createContext<UpgradeContextValue>({ viewer: 'staff', hasPlan: false, open: () => undefined });
export const UpgradeProvider = UpgradeContext.Provider;
export const useUpgrade = () => useContext(UpgradeContext);

const COPY: Record<UpgradeReason, { title: (r: UpgradeRequest) => string; lead: (r: UpgradeRequest) => string; benefits: string[] }> = {
  chapter: {
    title: (r) => (r.chapterName ? `“${r.chapterName}” is part of the paid plan` : 'This chapter is part of the paid plan'),
    lead: (r) => `Chapter 1 is free. Unlock ${r.term ? `Term ${r.term}` : 'the term'} to open every chapter${r.grade ? ` of Class ${r.grade}` : ''}.`,
    benefits: ['Every chapter of the term, with audio and word meanings', 'Smart study booklets and mindmaps', 'CBSE exam practice and Ask Fahim, the AI mentor'],
  },
  term: {
    title: (r) => `Unlock ${r.term ? `Term ${r.term}` : 'this term'}${r.grade ? ` of Class ${r.grade}` : ''}`,
    lead: () => 'Open all its chapters, booklets, mindmaps and exam practice.',
    benefits: ['All chapters of the term, with audio and word meanings', 'Smart study booklets, mindmaps and capsules', 'CBSE exam simulation and Ask Fahim, the AI mentor'],
  },
  ask_fahim: {
    title: () => 'Ask Fahim, the AI mentor, is part of the paid plan',
    lead: () => 'Homework help, “explain this rule”, and exam-paper practice, in English or Arabic, any time.',
    benefits: ['Unlimited questions to Fahim, the AI mentor', 'Step-by-step explanations of grammar rules', 'Plus every chapter, booklet and exam of the term'],
  },
  foundation: {
    title: () => 'Unlock Stages B to E of Foundation to Basic Arabic',
    lead: () => 'Great work finishing Stage A! A plan opens the other four stages and the whole CBSE curriculum.',
    benefits: ['Stages B to E: reading rules, first grammar, writing and everyday Arabic', 'Every textbook chapter, booklets and CBSE exam practice', 'Ask Fahim to explain any rule'],
  },
  foundation_stage: {
    title: (r) => `Unlock Stage ${r.stage ?? ''}${r.stageTitle ? `: ${r.stageTitle}` : ''}`,
    lead: () => 'Stage A of Foundation to Basic Arabic is free. A plan opens Stages B to E and the whole CBSE curriculum.',
    benefits: ['Stages B to E: reading rules, first grammar, writing and everyday Arabic', 'Practice, quizzes and explanations for parents in every lesson', 'Every textbook chapter, booklets, CBSE exam practice and Ask Fahim'],
  },
};

interface UpgradeCardProps extends UpgradeRequest {
  className?: string;
  /** A one-line strip instead of the full card (e.g. under a term bar). */
  compact?: boolean;
}

/**
 * A clear upgrade prompt with the price, shown at the moment a free learner meets something paid
 * (a locked chapter or term, Ask Fahim, the end of a Foundation stage). Never shown to staff.
 */
export const UpgradeCard: React.FC<UpgradeCardProps> = ({ className = '', compact = false, ...request }) => {
  const { viewer, hasPlan, open } = useUpgrade();
  // A locked chapter or term is shown whatever else is paid; Ask Fahim and Foundation prompts only to free learners.
  const hidden = viewer === 'staff' || (hasPlan && (request.reason === 'ask_fahim' || request.reason === 'foundation'));
  const source = request.source || `${request.reason}_card`;
  useEffect(() => { if (!hidden) trackShown(source); }, [hidden, source]);
  if (hidden) return null;
  request = { ...request, source };
  const copy = COPY[request.reason];
  const priceLine = `${both((p) => p.term)} per term · Full year ${both((p) => p.annual)} (save 15%)`;
  const cta = viewer === 'guest' ? 'Create a JISR Account' : viewer === 'student' ? 'How to unlock' : 'See plans & unlock';

  if (compact) {
    return (
      <div role="note" className={`flex flex-wrap items-center gap-x-3 gap-y-1.5 p-2.5 border-2 border-amber-400 bg-amber-50 text-xs ${className}`}>
        <Lock className="w-4 h-4 text-amber-700 shrink-0" aria-hidden />
        <span className="font-bold text-amber-950">{copy.title(request)}</span>
        <span className="text-amber-900">From {both((p) => p.term)} per term · Full year {both((p) => p.annual)}</span>
        <button type="button" onClick={() => open(request)}
          className="ml-auto px-3 py-1 bg-emerald-800 hover:bg-emerald-900 text-white font-bold">
          {cta}
        </button>
      </div>
    );
  }

  return (
    <section aria-label="Upgrade" className={`border-2 border-amber-400 bg-gradient-to-br from-amber-50 to-white p-4 sm:p-5 ${className}`}>
      <div className="flex items-start gap-3">
        <div className="w-10 h-10 bg-amber-500 text-white flex items-center justify-center shrink-0">
          {request.reason === 'foundation' || request.reason === 'foundation_stage' ? <Sparkles className="w-5 h-5" /> : <Lock className="w-5 h-5" />}
        </div>
        <div className="flex-1 min-w-0 space-y-2">
          <div>
            <h3 className="text-base font-black text-slate-900">{copy.title(request)}</h3>
            <p className="text-sm text-slate-700">{copy.lead(request)}</p>
          </div>
          <ul className="space-y-1">
            {copy.benefits.map((b) => (
              <li key={b} className="flex items-start gap-1.5 text-xs text-slate-800">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-700 mt-0.5 shrink-0" /> {b}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button type="button" onClick={() => open(request)}
              className="px-5 py-2.5 bg-emerald-800 hover:bg-emerald-900 text-white text-sm font-black">
              {cta}
            </button>
            <span className="text-xs font-bold text-slate-800">{priceLine}</span>
          </div>
          {viewer === 'student' && (
            <p className="text-[11px] text-slate-600">Plans are bought from a parent account. Ask your parent to log in and unlock it for you.</p>
          )}
        </div>
      </div>
    </section>
  );
};
