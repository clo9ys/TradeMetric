import { displayDate } from '../../utils/dates';
import { useState } from 'react';
import { InfoIcon } from '../icons/Icons';
import type { CalculationResult } from '../../types/session';
import { calculationTime, compareDecimals } from '../../utils/numbers';
import { useResultCurrency } from '../../contexts/ResultCurrency';
import { instrumentName } from '../../utils/instruments';
import { TradeDetails } from './TradeDetails';
import './ResultsCards.css';

const metrics = [
  { name: 'DV01 портфеля', description: 'Алгебраическая сумма DV01 всех сделок при сдвиге ставки на +1 базисный пункт.' },
  { name: 'Стоимость, RUB', description: 'Стоимость позиций в рублях с учётом знака количества. Короткие позиции вычитаются.' },
  { name: 'Количество сделок', description: 'Число строк расчёта. Повторный ISIN считается отдельной сделкой.' },
];
type SortKey = 'quantity' | 'fair_value_rub' | 'dv01_rub';
const sortableColumns: { key: SortKey; label: string }[] = [
  { key: 'quantity', label: 'Бумаг, шт.' }, { key: 'fair_value_rub', label: 'Стоимость, ₽' }, { key: 'dv01_rub', label: 'DV01, ₽' },
];

export function ResultsCards({ result }: { result?: CalculationResult | null }) {
  const display = useResultCurrency(result);
  const money = display.money;
  const [sort, setSort] = useState<{ key: SortKey; ascending: boolean } | null>(null);
  const [details, setDetails] = useState<{ calculationId: string; index: number } | null>(null);
  const trades = (result?.trades ?? []).map((trade, index) => ({ trade, index }));
  if (sort) trades.sort((a, b) => {
    const difference = compareDecimals(String(a.trade[sort.key]), String(b.trade[sort.key]));
    return (sort.ascending ? difference : -difference) || a.index - b.index;
  });
  const values = result ? [money(result.total_dv01_rub, 6), money(result.total_fair_value_rub), String(result.trades.length)] : null;
  function openDetails(index: number, trigger: HTMLButtonElement) {
    if (!result) return;
    trigger.focus();
    setDetails({ calculationId: result.calculation_id, index });
  }
  const earlierQuotes = new Map(result?.warnings?.map(warning => [warning.isin, warning]));
  const earlierCount = trades.filter(({ trade }) => earlierQuotes.has(trade.isin)).length;
  const detailTrade = result && details?.calculationId === result.calculation_id ? result.trades[details.index] : null;
  return <>
    {result && <div className="result-provenance"><span>Результаты в {display.currency}</span>{result.calculated_at && <time dateTime={result.calculated_at}>{calculationTime(result.calculated_at)} МСК</time>}</div>}
    {result?.valuation_date && <p className="result-provenance">
      Дата оценки {displayDate(result.valuation_date)}{earlierCount > 0 && ` · ${earlierCount} из ${trades.length} позиций по более ранней цене`}
    </p>}
    {result && display.loading && <p role="status" className="status-message">Загружаем курс {display.currency} на дату расчёта…</p>}
    {result && display.error && <p role="alert" className="status-error">{display.error}. <button type="button" onClick={() => display.chooseCurrency('RUB')}>Показать в RUB</button></p>}
    {result && display.currency !== 'RUB' && display.rate && <p className="result-provenance">Банк России · {display.document?.effective_date} · 1 {display.currency} = {display.rate} RUB · суммы в RUB разделены на этот курс</p>}
    <section className="results-cards" aria-label="Результаты расчёта">
      {metrics.map((metric, index) => <article className="metric-card" key={metric.name}>
        <h2><span className="metric-label">{index === 1 ? `Стоимость, ${display.currency}` : metric.name}</span><span className="metric-info" tabIndex={0} aria-label={index === 1 ? `Стоимость позиций в ${display.currency} с учётом знака количества` : metric.description}><InfoIcon /><span className="metric-tooltip" role="tooltip">{index === 1 ? `Стоимость позиций в ${display.currency} с учётом знака количества` : metric.description}</span></span></h2>
        <p className={result ? 'metric-value' : 'metric-empty'}>{values?.[index] ?? <><span aria-hidden="true">—</span><span className="sr-only">Расчёт ещё не выполнен</span></>}</p>
      </article>)}
    </section>
    {result && <section className="trade-results" aria-label="Результат по сделкам">
      <div className="trade-results-heading"><h2>Результат по сделкам</h2><span>Подробнее — данные и методика каждой строки</span></div>
      <label className="mobile-results-sort">Сортировка<select aria-label="Сортировка сделок" value={sort ? sort.key + ':' + (sort.ascending ? 'asc' : 'desc') : ''} onChange={event => { if (!event.target.value) setSort(null); else { const [key, direction] = event.target.value.split(':'); setSort({ key: key as SortKey, ascending: direction === 'asc' }); } }}><option value="">Порядок ввода</option>{sortableColumns.flatMap(column => [<option key={column.key + ':asc'} value={column.key + ':asc'}>{column.label.replace('₽', display.unit)} ↑</option>, <option key={column.key + ':desc'} value={column.key + ':desc'}>{column.label.replace('₽', display.unit)} ↓</option>])}</select></label>
      <div className="trade-results-scroll" role="region" aria-label="Таблица результатов по сделкам" tabIndex={0}><table><caption className="sr-only">Сделки и результаты сохранённого расчёта в {display.currency}</caption><thead><tr><th scope="col">Бумага / ISIN</th><th scope="col">Валюта бумаги</th>{sortableColumns.map(column => <th key={column.key} scope="col" aria-sort={sort?.key === column.key ? (sort.ascending ? 'ascending' : 'descending') : 'none'}>
        <button type="button" className="results-sort" onClick={() => setSort(previous => previous?.key !== column.key ? { key: column.key, ascending: true } : previous.ascending ? { key: column.key, ascending: false } : null)}>{column.label.replace('₽', display.unit)}<span className="results-sort-arrow" aria-hidden="true">{sort?.key === column.key ? (sort.ascending ? '↑' : '↓') : '↕'}</span></button>
      </th>)}<th scope="col"><span className="sr-only">Подробности</span></th></tr></thead><tbody>
        {trades.map(({ trade, index }) => <tr key={result.calculation_id + '-' + index}><td><button type="button" className="result-isin result-isin-button" aria-label={'Открыть расчёт по ISIN ' + trade.isin + ', сделка ' + (index + 1)} onClick={event => openDetails(index, event.currentTarget)}>{trade.isin}</button><span className="result-issue">{instrumentName(trade.issue_name)}</span>{trade.issuer_name && <span className="result-issuer">{trade.issuer_name}</span>}
          {trade.offer_date_used && <span className="result-issuer">DV01 к оферте {displayDate(trade.offer_date_used)}</span>}
          {trade.quote_as_of_date && <span className={earlierQuotes.has(trade.isin) ? 'quote-warning' : 'result-issuer'}>
            Цена за {displayDate(trade.quote_as_of_date)}{earlierQuotes.get(trade.isin)?.reason === 'no_trade'
              ? ' · нет более свежей сделки' : earlierQuotes.get(trade.isin)?.reason === 'incomplete'
                ? ' · более свежие данные неполные' : ''}
          </span>}</td><td data-label="Валюта">{trade.currency || '—'}</td><td data-label="Бумаг, шт.">{trade.quantity}<span className="position-direction">{trade.quantity < 0 ? 'Короткая' : 'Длинная'}</span></td><td data-label="Стоимость">{money(trade.fair_value_rub)}</td><td data-label="DV01">{money(trade.dv01_rub, 6)}</td><td><button type="button" className="trade-details-button" aria-label={'Подробнее о сделке ' + (index + 1) + ': ' + trade.isin} onClick={event => openDetails(index, event.currentTarget)}>Подробнее</button></td></tr>)}
      </tbody></table></div>
    </section>}
    {result && detailTrade && details && <TradeDetails key={result.calculation_id + '-' + details.index} result={result} trade={detailTrade} index={details.index} onClose={() => setDetails(null)} />}
  </>;
}
