import React from 'react';
import { IS_BETA } from '../../config/beta';

/** A small "Beta" tag beside the JISR logo while the app is in its beta. */
export function BetaTag() {
  if (!IS_BETA) return null;
  return (
    <span title="JISR is in beta: tell us what to improve with the Feedback button"
      className="inline-block align-middle px-1.5 py-0.5 rounded-md bg-amber-400 text-amber-950 text-[10px] font-black uppercase tracking-wider leading-none">
      Beta
    </span>
  );
}
