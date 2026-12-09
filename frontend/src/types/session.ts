export type Page = 'login' | 'new' | 'history' | 'admin' | 'adm_new' | 'adm_history';
export type Currency = string;

export interface TradeRow {
  id: string;
  isin: string;
  quantity: string;
}

export interface BondInstrument {
  isin: string;
  issue_name: string;
  issuer_name: string;
  currency: string;
  coupon_type: 'fixed' | 'floating';
  default_quantity: number;
  quote_as_of_date?: string;
}

export interface CalculationResult {
  calculation_id: string;
  title?: string;
  calculated_at?: string;
  market_date?: string | null;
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
  coupon_type?: 'fixed' | 'floating';
  quantity: number;
  fair_value_rub: string;
  dv01_rub: string;
  market_data_source?: CalculationResult['source'];
  snapshot_id?: string;
  fx_snapshot_id?: string | null;
  quote_as_of_date?: string;
  settlement_date?: string | null;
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
}

export function createEmptyTrade(): TradeRow {
  return { id: crypto.randomUUID(), isin: '', quantity: '' };
}

export function createEmptyTrades(): TradeRow[] {
  return Array.from({ length: 5 }, createEmptyTrade);
}

// Имена исходного frontend оставлены совместимыми с API-моделями.
export type DemoInstrument = BondInstrument;
export type DemoCalculationResult = CalculationResult;
