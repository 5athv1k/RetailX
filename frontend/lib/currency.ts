/**
 * Dataset-level currency formatter.
 * App display currency is INR (rupees); a dataset meta `currency` overrides it.
 * Import fmt() everywhere – never hardcode a symbol.
 */

const WALMART_CURRENCY = 'INR';

export function getActiveCurrency(): string {
  if (typeof window === 'undefined') return WALMART_CURRENCY;
  try {
    const ds = localStorage.getItem('retailx_dataset');
    if (ds) {
      const parsed = JSON.parse(ds);
      if (parsed?.currency) return parsed.currency;
      if (parsed?.active_dataset === 'm5') return 'USD';
      if (parsed?.active_dataset === 'walmart') return WALMART_CURRENCY;
    }
    const raw = localStorage.getItem('retailx_currency');
    if (raw) return raw;
  } catch {}
  return WALMART_CURRENCY;
}

export function setActiveCurrency(currency: string) {
  if (typeof window !== 'undefined') {
    localStorage.setItem('retailx_currency', currency);
  }
}

/** Format a number as currency using the active dataset currency. */
export function fmt(value: number | null | undefined, opts: { decimals?: number; currency?: string } = {}): string {
  if (value == null || isNaN(Number(value))) return '—';
  const currency = opts.currency ?? getActiveCurrency();
  const decimals = opts.decimals ?? 2;
  try {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency,
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    }).format(Number(value));
  } catch {
    return `${currency} ${Number(value).toFixed(decimals)}`;
  }
}

/** Number without symbol — useful for axis ticks */
export function fmtNum(value: number | null | undefined, decimals = 2): string {
  if (value == null || isNaN(Number(value))) return '—';
  return Number(value).toFixed(decimals);
}
