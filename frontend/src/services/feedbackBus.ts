/** Opens the Send feedback window (mounted once in App) from anywhere in the app. */
const EVENT = 'jisr:open-feedback';

export function openFeedback(): void {
  window.dispatchEvent(new CustomEvent(EVENT));
}

export function onOpenFeedback(handler: () => void): () => void {
  window.addEventListener(EVENT, handler);
  return () => window.removeEventListener(EVENT, handler);
}
