/**
 * Upgrade report: tell the server when an upgrade prompt is shown or clicked, and remember the
 * prompt last clicked (for 7 days) so the checkout and the payment it leads to are credited to it.
 * Best effort: tracking never gets in the way of the app.
 */
import { API_BASE } from './api';

const SOURCE_KEY = 'jisr_upgrade_source';
const KEEP_MS = 7 * 24 * 60 * 60 * 1000;
const lastShown = new Map<string, number>();

function send(event: 'shown' | 'clicked', source: string) {
  try {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    const token = localStorage.getItem('fahim_token');
    if (token) headers.Authorization = `Bearer ${token}`;
    fetch(`${API_BASE}/api/payments/upgrade-event`, {
      method: 'POST', headers, body: JSON.stringify({ event, source }), keepalive: true,
    }).catch(() => undefined);
  } catch { /* never block the app */ }
}

/** A prompt came on screen (counted at most once a minute per prompt, however often it re-renders). */
export function trackShown(source: string) {
  const now = Date.now();
  if (now - (lastShown.get(source) ?? 0) < 60_000) return;
  lastShown.set(source, now);
  send('shown', source);
}

/** A prompt was clicked: count it and remember it for the checkout. */
export function trackClicked(source: string) {
  send('clicked', source);
  try { localStorage.setItem(SOURCE_KEY, JSON.stringify({ source, at: Date.now() })); } catch { /* private mode */ }
}

/** The prompt clicked in the last 7 days, if any (sent with the checkout). */
export function lastClickedSource(): string | undefined {
  try {
    const saved = JSON.parse(localStorage.getItem(SOURCE_KEY) || 'null');
    return saved && typeof saved.source === 'string' && Date.now() - saved.at < KEEP_MS ? saved.source : undefined;
  } catch {
    return undefined;
  }
}
