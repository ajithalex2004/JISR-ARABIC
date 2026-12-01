// Plan prices, VAT included, in each currency a parent can pay in. The server is the source of truth
// for what is charged; these label the plan cards and upgrade prompts.
import type { PayCurrency, PaymentReceipt, TaxInvoiceData, TaxInvoiceItem } from '../../types';

export const PRICES: Record<PayCurrency, { term: number; annual: number; annualList: number }> = {
  USD: { term: 10, annual: 25.5, annualList: 30 },
  AED: { term: 37, annual: 94, annualList: 111 },
};
// AED first: most JISR families are in the UAE.
export const CURRENCIES: PayCurrency[] = ['AED', 'USD'];

// Kept for existing callers (USD).
export const TERM_USD = PRICES.USD.term;
export const ANNUAL_LIST_USD = PRICES.USD.annualList;
export const ANNUAL_USD = PRICES.USD.annual;
export const AED_PER_USD = 3.6725;

/** "USD 10.00", "AED 37.00". */
export const money = (n: number, currency: PayCurrency = 'USD') => `${currency} ${n.toFixed(2)}`;
export const usd = (n: number) => money(n, 'USD');
export const aed = (n: number) => `AED ${(n * AED_PER_USD).toFixed(2)}`;
/** "AED 37 / USD 10": short labels for prices in both currencies. */
const short = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(2));
export const both = (pick: (p: { term: number; annual: number; annualList: number }) => number) =>
  `AED ${short(pick(PRICES.AED))} / USD ${short(pick(PRICES.USD))}`;

// The parent's last choice of currency on this device (they can switch any time); AED until they choose.
const KEY = 'jisr_pay_currency';
export function savedCurrency(): PayCurrency {
  try { return localStorage.getItem(KEY) === 'USD' ? 'USD' : 'AED'; } catch { return 'AED'; }
}
export function saveCurrency(c: PayCurrency) {
  try { localStorage.setItem(KEY, c); } catch { /* private mode */ }
}


/** A tax invoice's amounts in its own currency (older invoices are in USD). */
export function invoiceAmounts(inv: TaxInvoiceData) {
  const currency: PayCurrency = inv.currency ?? 'USD';
  return {
    currency,
    subtotal: inv.subtotal ?? inv.subtotal_usd,
    vat: inv.vat_amount ?? inv.vat_amount_usd,
    total: inv.total ?? inv.total_usd,
    vatAed: inv.vat_amount_aed ?? inv.vat_amount_usd * AED_PER_USD,
    totalAed: inv.total_aed,
    totalUsd: inv.total_usd,
  };
}

export function itemAmounts(item: TaxInvoiceItem) {
  const currency: PayCurrency = item.currency ?? 'USD';
  return {
    currency,
    unit: item.unit_price ?? item.unit_price_usd,
    vat: item.vat_amount ?? item.vat_amount_usd,
    total: item.total ?? item.total_usd,
  };
}

/** What a receipt charged, in its own currency. */
export function receiptAmount(r: PaymentReceipt) {
  const currency: PayCurrency = r.amount !== undefined && r.currency === 'AED' ? 'AED' : 'USD';
  return { currency, amount: r.amount ?? r.amount_usd, vat: r.vat_amount ?? r.vat_amount_usd };
}
