import type { TradeRow } from '../types/session';
import { normalizeSessionName } from './sessionNames';

// Пустые строки и их технические ID не меняют содержимое сессии.
export function draftFingerprint(name: string, rows: TradeRow[]): string {
  return JSON.stringify({ name: normalizeSessionName(name), trades: rows
    .filter(row => row.isin || row.quantity)
    .map(row => ({ isin: row.isin, quantity: row.quantity })) });
}

const KEY = 'trademetric:demo-draft:v1';
export interface SessionDraft { name: string; rows: TradeRow[] }
export function readDraft(storage?: Pick<Storage, 'getItem'>): SessionDraft | null {
  try {
    const value: unknown = JSON.parse((storage ?? globalThis.sessionStorage).getItem(KEY) ?? 'null');
    if (!value || typeof value !== 'object') return null;
    const draft = value as SessionDraft;
    if (typeof draft.name !== 'string' || draft.name.length > 80 || !Array.isArray(draft.rows) || draft.rows.length > 1000) return null;
    if (!draft.rows.every(row => row && typeof row.isin === 'string' && /^[A-Z0-9]{0,12}$/.test(row.isin) && typeof row.quantity === 'string' && row.quantity.length <= 30)) return null;
    return { name: draft.name, rows: draft.rows.map(row => ({ ...row, id: crypto.randomUUID() })) };
  } catch { return null; }
}
export function writeDraft(draft: SessionDraft, storage?: Pick<Storage, 'setItem'>): boolean {
  try { (storage ?? globalThis.sessionStorage).setItem(KEY, JSON.stringify(draft)); return true; } catch { return false; }
}
