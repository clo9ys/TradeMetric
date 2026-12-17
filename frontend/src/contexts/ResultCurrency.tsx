import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { apiRequest } from '../api/client';
import type { CalculationResult } from '../types/session';
import { compareDecimals, currencyMoney } from '../utils/numbers';

interface RateDocument {
  requested_date: string;
  effective_date: string;
  fetched_at: string;
  source: string;
  rates: Record<string, string>;
}
const CurrencyContext = createContext({
  currency: 'RUB',
  chooseCurrency: (_currency: string) => {},
  documents: {} as Record<string, RateDocument>,
  loadRates: async (_date: string): Promise<void> => {},
});

export function ResultCurrencyProvider({ children }: { children: ReactNode }) {
  const [currency, chooseCurrency] = useState('RUB');
  const [documents, setDocuments] = useState<Record<string, RateDocument>>({});
  const pending = useRef(new Map<string, Promise<void>>());
  const loadRates = useCallback((date: string) => {
    const existing = pending.current.get(date);
    if (existing) return existing;
    const request = apiRequest<RateDocument>(`/api/currencies/rates?requested_date=${date}`)
      .then(data => {
        if (data.requested_date !== date || data.source !== 'CBR' || data.rates?.RUB !== '1'
          || !Object.values(data.rates).every(rate => typeof rate === 'string' && compareDecimals(rate, '0') > 0)) {
          throw new Error('Получен некорректный набор курсов');
        }
        setDocuments(previous => ({ ...previous, [date]: data }));
      }).finally(() => { pending.current.delete(date); });
    pending.current.set(date, request);
    return request;
  }, []);
  return <CurrencyContext.Provider value={{ currency, chooseCurrency, documents, loadRates }}>{children}</CurrencyContext.Provider>;
}

export const useDisplayCurrency = () => useContext(CurrencyContext);

export function useResultCurrency(result?: CalculationResult | null) {
  const { currency, chooseCurrency, documents, loadRates } = useDisplayCurrency();
  const instant = result?.calculated_at ? new Date(result.calculated_at) : null;
  const date = result?.valuation_date ?? (instant && !Number.isNaN(instant.getTime())
    ? new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Moscow' }).format(instant) : '');
  const document = documents[date];
  const key = `${currency}:${date}`;
  const [failure, setFailure] = useState({ key: '', message: '' });
  useEffect(() => {
    if (currency === 'RUB' || !result || !date || document) return;
    let active = true;
    loadRates(date).catch(error => {
      if (active) setFailure({ key, message: error instanceof Error ? error.message : 'Не удалось получить курс' });
    });
    return () => { active = false; };
  }, [currency, date, document, key, loadRates, result?.calculation_id]);
  const rate = currency === 'RUB' ? '1' : document?.rates[currency];
  const error = currency !== 'RUB' && result
    ? !date ? 'Не передана дата расчёта для выбора курса'
      : document ? rate ? '' : `В наборе ЦБ на ${date} нет курса ${currency}`
        : failure.key === key ? failure.message : '' : '';
  return {
    currency, rate, document, error, chooseCurrency,
    loading: Boolean(result && currency !== 'RUB' && !rate && !error),
    unit: currency === 'RUB' ? '₽' : currency,
    money: (value: string, digits = 2) => rate ? currencyMoney(value, currency, rate, digits) : '—',
  };
}
