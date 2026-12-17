export type Page = 'login' | 'new' | 'history' | 'admin' | 'adm_new' | 'adm_history';
export type Currency = string;

export interface QuoteWarning {
  isin: string;
  snapshot_id: string;
  quote_date: string;
  lag: number | null;
  reason: 'incomplete' | 'no_trade' | 'previous_session';
}

export interface TradeRow {
  id: string;
  isin: string;
  quantity: string;
}

export interface BondInstrument {
  isin: string;
  issue_name: string | null;
  issuer_name: string | null;
  currency: string | null;
  settlement_currency?: string | null;
  coupon_type?: 'fixed' | 'floating';
  default_quantity: number;
  quote_as_of_date?: string;
  calculation_issue?: string | null;
  offer_date_used?: string | null;
}

export interface CalculationResult {
  calculation_id: string;
  title?: string;
  calculated_at?: string;
  market_date?: string | null;
  valuation_date?: string;
  warnings?: QuoteWarning[];
  source: 'demo' | 'csv' | 'cbonds' | 'rudata' | 'moex' | 'mixed';
  currency: 'RUB';
  total_dv01_rub: string;
  total_fair_value_rub: string;
  trades: CalculationTrade[];
}

export interface CalculationTrade {
  isin: string;
  issue_name?: string;
  issuer_name?: string;
  currency?: string;
  settlement_currency?: string | null;
  coupon_type?: 'fixed' | 'floating';
  quantity: number;
  fair_value_rub: string;
  dv01_rub: string;
  market_data_source?: CalculationResult['source'];
  snapshot_id?: string;
  quote_source?: string;
  quote_lag_sessions?: number | null;
  fx_snapshot_id?: string | null;
  quote_as_of_date?: string;
  settlement_date?: string | null;
  offer_date_used?: string | null;
  board_id?: string | null;
  fx_rate_rub?: string | null;
  fx_effective_date?: string | null;
  fx_source?: string | null;
  quote_kind?: 'percent' | 'amount';
  quote_value?: string;
  price_type?: 'clean' | 'dirty';
  nominal_per_bond?: string | null;
  accrued_per_bond?: string | null;
  accrued_as_of_date?: string | null;
  dirty_price_per_bond?: string | null;
  coupon_frequency?: number | null;
  duration_used?: string;
  convexity_used?: string;
  risk_as_of_date?: string | null;
  market_fetched_at?: string;
  fx_fetched_at?: string | null;
}

export interface TradeRowError {
  isin?: string;
  quantity?: string;
  calculation?: string;
}

export function createEmptyTrade(): TradeRow {
  return { id: crypto.randomUUID(), isin: '', quantity: '' };
}

export function createEmptyTrades(): TradeRow[] {
  return Array.from({ length: 5 }, createEmptyTrade);
}
