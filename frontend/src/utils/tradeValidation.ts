import type { DemoInstrument, TradeRow, TradeRowError } from '../types/session';

export function validISIN(isin: string): boolean {
  if (!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(isin)) return false;
  const digits = [...isin].map(character => /\d/.test(character) ? character : String(character.charCodeAt(0) - 55)).join('');
  const sum = [...digits].reverse().reduce((total, character, index) => {
    const value = Number(character) * (index % 2 ? 2 : 1);
    return total + (value > 9 ? value - 9 : value);
  }, 0);
  return sum % 10 === 0;
}

export function validateTrade(row: TradeRow, instruments?: Record<string, DemoInstrument>): TradeRowError {
  if (!row.isin && !row.quantity) return {};
  const errors: TradeRowError = {};
  if (!validISIN(row.isin)) errors.isin = 'Проверьте ISIN: нужны 12 символов и верная контрольная цифра.';
  else if (instruments && !instruments[row.isin]) errors.isin = 'Инструмент не найден в доступном списке. Проверьте ISIN или загрузите пример.';
  if (!/^-?\d+$/.test(row.quantity) || Number(row.quantity) === 0 || !Number.isSafeInteger(Number(row.quantity))) errors.quantity = 'Укажите ненулевое целое количество бумаг в допустимом диапазоне.';
  return errors;
}
