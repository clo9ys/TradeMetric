import { displayDate } from '../../utils/dates';
import { apiRequest } from '../../api/client';
import { calculateTrades, instrumentErrors, quotesToConfirm } from '../../api/calculations';
import { RequestState } from '../../components/request-state/RequestState';
import { useEffect, useRef, useState } from 'react';
import { draftFingerprint, readDraft, writeDraft } from '../../utils/sessionDraft';
import { validateTrade } from '../../utils/tradeValidation';
import './NewSessionPage.css';
import { SESSION_NAME_LIMIT } from '../../utils/sessionNames';
import '../../components/session-name/SessionNameEditor.css';
import { SessionPanel } from '../../components/session-panel/SessionPanel';
import { createEmptyTrade, createEmptyTrades } from '../../types/session';
import type { CalculationResult, BondInstrument, QuoteWarning, TradeRow, TradeRowError } from '../../types/session';

function initialTradeCount() {
  return typeof window !== 'undefined' && window.matchMedia('(max-width: 760px)').matches ? 1 : 5;
}
function initialTrades() {
  return initialTradeCount() === 1 ? [createEmptyTrade()] : createEmptyTrades();
}

export function validateRow(row: TradeRow): TradeRowError {
  return validateTrade(row);
}

export function NewSessionPage({ onCalculated }: { onCalculated: (id: string, name: string) => void }) {
  const [initialDraft] = useState(() => readDraft());
  const [name, setName] = useState(initialDraft?.name ?? '');
  const [rows, setRows] = useState<TradeRow[]>(() => initialDraft?.rows ?? initialTrades());
  const [restored, setRestored] = useState(Boolean(initialDraft));
  const [draftSaved, setDraftSaved] = useState(false);
  const [draftStorageError, setDraftStorageError] = useState(false);
  const [message, setMessage] = useState('');
  const [result, setResult] = useState<CalculationResult | null>(null);
  const [instruments, setInstruments] = useState<Record<string, BondInstrument>>({});
  const [lookupErrors, setLookupErrors] = useState<Record<string, string>>({});
  const [calculationIssues, setCalculationIssues] = useState<Record<string, string>>({});
  const instrumentKey = rows.map(row => row.isin).join(',');
  const [calculationError, setCalculationError] = useState('');
  const [calculating, setCalculating] = useState(false);
  const [quoteConfirmation, setQuoteConfirmation] = useState<{ fingerprint: string; quotes: QuoteWarning[] } | null>(null);
  const [error, setError] = useState(false);
  const [touchedFields, setTouchedFields] = useState<Record<string, Partial<Record<'isin' | 'quantity', boolean>>>>({});
  const [validationRequested, setValidationRequested] = useState(false);
  const [savedFingerprint, setSavedFingerprint] = useState(() => draftFingerprint('', []));
  const [confirmAction, setConfirmAction] = useState<'clear' | null>(null);
  const dialogOpener = useRef<HTMLElement | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const fingerprint = draftFingerprint(name, rows);
  const hasUnsavedChanges = fingerprint !== savedFingerprint;
  const canReset = rows.some(row => row.isin || row.quantity) || Boolean(name) || rows.length !== initialTradeCount() || Boolean(result) || Boolean(message) || Boolean(calculationError) || validationRequested;

  useEffect(() => {
    setDraftSaved(false);
    const timer = window.setTimeout(() => {
      const saved = writeDraft({ name, rows });
      setDraftSaved(saved);
      setDraftStorageError(!saved);
    }, 250);
    return () => { window.clearTimeout(timer); writeDraft({ name, rows }); };
  }, [name, rows]);

  useEffect(() => {
    const warnBeforeLeaving = (event: BeforeUnloadEvent) => {
      const saved = writeDraft({ name, rows });
      if (calculating || (!saved && hasUnsavedChanges)) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', warnBeforeLeaving);
    return () => window.removeEventListener('beforeunload', warnBeforeLeaving);
  }, [hasUnsavedChanges, calculating, name, rows]);

  useEffect(() => {
    if (confirmAction) dialogRef.current?.showModal();
    else if (dialogRef.current?.open) dialogRef.current.close();
  }, [confirmAction]);

  function requestConfirmation(action: 'clear') {
    dialogOpener.current = document.activeElement as HTMLElement;
    setConfirmAction(action);
  }

  function clearDraft() {
    if (calculating) return;
    setName('');
    setRows(initialTrades());
    setResult(null);
    setMessage('');
    setCalculationError('');
    setError(false);
    setTouchedFields({});
    setCalculationIssues({});
    setValidationRequested(false);
    setSavedFingerprint(draftFingerprint('', []));
    setConfirmAction(null);
    setRestored(false);
  }

  const rowErrors = Object.fromEntries(rows.map(row => {
    const errors = { ...validateRow(row), ...(lookupErrors[row.isin] ? { isin: lookupErrors[row.isin] } : {}) };
    const visible: TradeRowError = {};
    if (validationRequested || touchedFields[row.id]?.isin) visible.isin = errors.isin;
    if (validationRequested || touchedFields[row.id]?.quantity) visible.quantity = errors.quantity;
    visible.calculation = calculationIssues[row.isin] ?? instruments[row.isin]?.calculation_issue ?? undefined;
    return [row.id, visible];
  }));

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      for (const isin of new Set(instrumentKey.split(','))) {
        if (!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(isin) || instruments[isin]) continue;
        apiRequest<BondInstrument>(`/api/instruments/${encodeURIComponent(isin)}`, { signal: controller.signal })
          .then(data => {
            if (controller.signal.aborted) return;
            setInstruments(previous => ({ ...previous, [isin]: data }));
            setLookupErrors(previous => { const next = { ...previous }; delete next[isin]; return next; });
          })
          .catch(reason => {
            if (!controller.signal.aborted) setLookupErrors(previous => ({ ...previous, [isin]: reason instanceof Error ? reason.message : 'Не удалось получить данные облигации.' }));
          });
      }
    }, 350);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [instrumentKey]);

  function updateRow(id: string, field: 'isin' | 'quantity', value: string) {
    setRestored(false);
    setRows(previous => previous.map(row => row.id === id ? { ...row, [field]: value } : row));
    setResult(null);
    setCalculationError('');
    setCalculationIssues({});
    setMessage('');
    setError(false);
  }

  async function calculate(confirmedQuoteIds: string[] = []) {
    if (calculating) return;
    setQuoteConfirmation(null);
    setCalculationError('');
    setCalculationIssues({});
    setValidationRequested(true);
    const enteredRows = rows.filter(row => row.isin || row.quantity);
    if (enteredRows.length === 0) {
      setMessage('Введите ISIN и объём хотя бы одной сделки.');
      setError(true);
      return;
    }
    if (enteredRows.some(row => Object.keys(validateRow(row)).length > 0)) {
      setMessage('Исправьте выделенные поля в таблице.');
      setError(true);
      return;
    }
    const submittedFingerprint = fingerprint;
    setCalculating(true);
    setError(false);
    setMessage('');
    try {
      const data = await calculateTrades(enteredRows, confirmedQuoteIds);
      setLookupErrors({});
      setInstruments(previous => ({ ...previous, ...Object.fromEntries(data.trades.map(trade => [trade.isin, {
        isin: trade.isin, issue_name: trade.issue_name ?? '', issuer_name: trade.issuer_name ?? '',
        currency: trade.currency ?? '', coupon_type: trade.coupon_type, default_quantity: 1,
        settlement_currency: trade.settlement_currency,
        offer_date_used: trade.offer_date_used,
      }])) }));
      setResult(data);
      onCalculated(data.calculation_id, name);
      setSavedFingerprint(submittedFingerprint);
      setError(false);
      setMessage('');
    } catch (error) {
      setResult(null);
      setCalculationIssues(instrumentErrors(error));
      const quotes = quotesToConfirm(error);
      if (quotes.length) {
        setQuoteConfirmation({ fingerprint: submittedFingerprint, quotes });
        return;
      }
      setCalculationError(error instanceof TypeError || error instanceof SyntaxError ? 'Сервис временно недоступен. Проверьте соединение и попробуйте ещё раз.' : error instanceof Error ? error.message : 'Не удалось выполнить расчёт.');
    } finally {
      setCalculating(false);
    }
  }

  return <section aria-label="Новая сессия">
    <div className="draft-toolbar"><div className="session-name-form"><label htmlFor="new-session-name">Название сессии</label><div className="session-name-controls"><input ref={nameInputRef} id="new-session-name" value={name} disabled={calculating} maxLength={SESSION_NAME_LIMIT} placeholder="Например, Портфель ОФЗ" onChange={event => { setName(event.target.value); setRestored(false); }} /></div></div><button type="button" className="clear-draft-button" disabled={calculating || !canReset} onClick={() => requestConfirmation('clear')}>Очистить сессию</button></div>
    {draftStorageError && <p className="status-error" role="status">Браузер не разрешил сохранить черновик. До закрытия страницы введённые данные останутся в форме.</p>}
    <p className="draft-status" role="status">{result && !hasUnsavedChanges ? 'Расчёт сохранён в истории' : draftStorageError ? 'Черновик останется в форме до закрытия страницы.' : hasUnsavedChanges ? draftSaved ? restored ? 'Черновик восстановлен и сохранён автоматически.' : 'Черновик сохранён автоматически.' : 'Сохраняем черновик…' : 'Введите ISIN и количество бумаг, затем выполните расчёт.'}</p>
    {calculationError && <RequestState kind="error" compact title="Не удалось выполнить расчёт" onRetry={() => void calculate()}>{calculationError}</RequestState>}
    {quoteConfirmation?.fingerprint === fingerprint && <section className="quote-confirmation" role="alert" aria-label="Подтверждение дат котировок">
      <strong>Для некоторых бумаг доступны только более ранние цены</strong>
      <ul>{quoteConfirmation.quotes.map(quote => <li key={quote.snapshot_id}>{quote.isin} · цена за {displayDate(quote.quote_date)} · T−{quote.lag}</li>)}</ul>
      <button type="button" className="compact-button" onClick={() => void calculate(quoteConfirmation.quotes.map(quote => quote.snapshot_id))}>Подтвердить и сохранить расчёт</button>{' '}
      <button type="button" className="compact-button" onClick={() => setQuoteConfirmation(null)}>Отмена</button>
    </section>}
    {calculating && <RequestState kind="loading" compact title="Выполняем расчёт…">Получаем результаты по вашим сделкам.</RequestState>}
    <SessionPanel
      rows={rows} onChange={updateRow}
      onAdd={() => { setRows(previous => [...previous, createEmptyTrade()]); setResult(null); setCalculationError(''); setMessage(''); setError(false); }}
      onRemove={id => { setRows(previous => previous.filter(row => row.id !== id)); setResult(null); setCalculationError(''); setMessage(''); setError(false); }}
      onCalculate={() => void calculate()} calculating={calculating} message={message} error={error}
      rowErrors={rowErrors} onFieldBlur={(id, field) => setTouchedFields(previous => ({ ...previous, [id]: { ...previous[id], [field]: true } }))}
      instruments={instruments} result={result}
    />
    <dialog ref={dialogRef} className="clear-draft-dialog" aria-labelledby="clear-draft-title" aria-describedby="clear-draft-description"
      onCancel={() => setConfirmAction(null)} onClose={() => { setConfirmAction(null); const opener = dialogOpener.current; if (opener?.isConnected && !opener.matches(':disabled')) opener.focus(); else nameInputRef.current?.focus(); }}>
      <h2 id="clear-draft-title">Очистить сессию?</h2>
      <p id="clear-draft-description">Название и все введённые сделки будут сброшены. Сохранённые расчёты останутся в истории.</p>
      <div className="clear-draft-actions"><button type="button" className="button button-secondary" autoFocus onClick={() => setConfirmAction(null)}>Отмена</button><button type="button" className="button button-primary" onClick={clearDraft}>Очистить</button></div>
    </dialog>
  </section>;
}
