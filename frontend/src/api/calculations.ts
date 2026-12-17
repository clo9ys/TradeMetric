import { ApiError, apiRequest } from './client';
import type { CalculationResult, QuoteWarning, TradeRow } from '../types/session';

export function quotesToConfirm(error: unknown): QuoteWarning[] {
  if (!(error instanceof ApiError) || error.status !== 409) return [];
  const payload = error.data as { quotes?: QuoteWarning[] } | undefined;
  return Array.isArray(payload?.quotes) ? payload.quotes : [];
}

export function instrumentErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError)) return {};
  const issues = (error.data as { instrument_errors?: unknown } | undefined)?.instrument_errors;
  if (!issues || typeof issues !== 'object') return {};
  return Object.fromEntries(Object.entries(issues).filter(([, issue]) => typeof issue === 'string'));
}

export async function calculateTrades(rows: TradeRow[], confirmedQuoteIds: string[] = []): Promise<CalculationResult> {
  const saved = await apiRequest<{ id: string }>('/api/calculations', {
    method: 'POST',
    body: {
      trades: rows.map(row => ({ client_trade_id: row.id, isin: row.isin, quantity: Number(row.quantity) })),
      ...(confirmedQuoteIds.length ? { confirmed_quote_ids: confirmedQuoteIds } : {}),
    },
  });
  return apiRequest<CalculationResult>(`/api/calculations/${saved.id}`);
}
