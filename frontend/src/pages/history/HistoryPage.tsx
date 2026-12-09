import { useEffect, useMemo, useState } from 'react';
import { DateField } from '../../components/date-field/DateField';
import { RequestState } from '../../components/request-state/RequestState';
import { SessionNameEditor } from '../../components/session-name/SessionNameEditor';
import { ResultsCards } from '../../components/results-cards/ResultsCards';
import { DEFAULT_SESSION_NAME } from '../../utils/sessionNames';
import { filterHistory } from '../../utils/history';
import { calculationTime, money } from '../../utils/numbers';
import type { DemoCalculationResult } from '../../types/session';
import './HistoryPage.css';

interface Props {
  selectionRevision?: number;
  calculations: DemoCalculationResult[]; selectedId: string | null; onSelect: (id: string) => void;
  loading: boolean; error: string; onRetry: () => void; onRename: (id: string, name: string) => void;
}
export function HistoryPage({ calculations, selectedId, onSelect, loading, error, onRename, onRetry, selectionRevision = 0 }: Props) {
  const [query, setQuery] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const invalidRange = Boolean(from && to && from > to);
  const visible = useMemo(() => invalidRange ? [] : filterHistory(calculations, query, from, to), [calculations, query, from, to, invalidRange]);
  const selected = visible.find(item => item.calculation_id === selectedId) ?? visible[0];
  const filtered = Boolean(query || from || to);
  function resetFilters() { setQuery(''); setFrom(''); setTo(''); }
  useEffect(() => { setQuery(''); setFrom(''); setTo(''); }, [selectionRevision]);
  function updateFilters(nextQuery: string, nextFrom: string, nextTo: string) {
    setQuery(nextQuery); setFrom(nextFrom); setTo(nextTo);
    const matching = filterHistory(calculations, nextQuery, nextFrom, nextTo);
    if (matching.length && !matching.some(item => item.calculation_id === selectedId)) onSelect(matching[0].calculation_id);
  }

  return <section className="history-page" aria-label="История сессий">
    <div className="history-heading"><div><h1>История расчётов</h1><p>Последние загруженные расчёты · время по Москве.</p></div><button type="button" className="compact-button" disabled={loading} onClick={onRetry}>{loading ? 'Обновляем…' : 'Обновить'}</button></div>
    <div className="history-filters"><label className="history-search"><span>Поиск</span><input type="search" value={query} onChange={event => updateFilters(event.target.value, from, to)} placeholder="Название, ISIN или эмитент" /></label><DateField label="С даты" value={from} max={to || undefined} onChange={value => updateFilters(query, value, to)} /><DateField label="По дату" value={to} min={from || undefined} onChange={value => updateFilters(query, from, value)} />{filtered && <button type="button" className="compact-button" onClick={resetFilters}>Сбросить</button>}</div>
    {invalidRange && <p className="status-error" role="alert">Начальная дата должна быть не позже конечной.</p>}
    {loading && <RequestState kind="loading" compact={calculations.length > 0} title={calculations.length ? 'Обновляем историю…' : 'Загружаем историю…'} />}
    {!loading && error && <RequestState kind="error" compact={calculations.length > 0} title="Не удалось обновить историю" onRetry={onRetry}>{calculations.length ? 'Показываем ранее загруженные сессии. Попробуйте ещё раз.' : 'Проверьте соединение и попробуйте ещё раз.'}</RequestState>}
    {!loading && !error && !calculations.length && <RequestState kind="empty" title="Здесь появятся ваши сессии" action={<a className="request-state-action" href="#new">Создать сессию</a>}>Выполните первый расчёт, чтобы сохранить сделки и результаты в истории.</RequestState>}
    {calculations.length > 0 && <p className="history-count" role="status">Найдено {visible.length} из {calculations.length} загруженных расчётов</p>}
    {!invalidRange && !visible.length && calculations.length > 0 && <RequestState kind="empty" title="Подходящих расчётов нет" action={<button type="button" className="request-state-action" onClick={resetFilters}>Сбросить фильтры</button>}>Измените название, ISIN или диапазон дат.</RequestState>}
    {visible.length > 0 && <div className="history-list" aria-label="Сохранённые расчёты">
      {visible.map(item => <button type="button" key={item.calculation_id}
        className={'history-item ' + (item.calculation_id === selected?.calculation_id ? 'history-item-selected' : '')}
        aria-pressed={item.calculation_id === selected?.calculation_id} onClick={() => onSelect(item.calculation_id)}>
        <strong>{item.title || DEFAULT_SESSION_NAME}</strong><time dateTime={item.calculated_at}>{calculationTime(item.calculated_at)} МСК</time>
        <span>Сделок: {item.trades.length} · DV01 {money(item.total_dv01_rub, 6)}</span>
      </button>)}
    </div>}
    {selected && <div className="history-detail"><SessionNameEditor key={selected.calculation_id} name={selected.title || DEFAULT_SESSION_NAME} onSave={name => onRename(selected.calculation_id, name)} /><ResultsCards key={selected.calculation_id} result={selected} /></div>}
    {calculations.length > 0 && <p className="history-limit">Поиск работает по загруженным расчётам. Просмотр более ранних записей пока недоступен.</p>}
  </section>;
}
