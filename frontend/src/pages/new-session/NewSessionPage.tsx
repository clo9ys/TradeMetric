import { RequestState } from '../../components/request-state/RequestState';
import { useEffect, useRef, useState } from 'react';
import { draftFingerprint, readDraft, writeDraft } from '../../utils/sessionDraft';
import { validateTrade } from '../../utils/tradeValidation';
import './NewSessionPage.css';
import { SESSION_NAME_LIMIT } from '../../utils/sessionNames';
import '../../components/session-name/SessionNameEditor.css';
import { SessionPanel } from '../../components/session-panel/SessionPanel';
import { createEmptyTrade, createEmptyTrades } from '../../types/session';
import type { DemoCalculationResult, DemoInstrument, TradeRow, TradeRowError } from '../../types/session';

function initialTradeCount() {
  return typeof window !== 'undefined' && window.matchMedia('(max-width: 760px)').matches ? 1 : 5;
}
function initialTrades() {
  return initialTradeCount() === 1 ? [createEmptyTrade()] : createEmptyTrades();
}

export function NewSessionPage({ onCalculated }: { onCalculated: (id: string, name: string) => void }) {
  const [initialDraft] = useState(() => readDraft());
  const [name, setName] = useState(initialDraft?.name ?? '');
  const [rows, setRows] = useState<TradeRow[]>(() => initialDraft?.rows ?? initialTrades());
  const [restored, setRestored] = useState(Boolean(initialDraft));
  const [draftSaved, setDraftSaved] = useState(false);
  const [draftStorageError, setDraftStorageError] = useState(false);
  const [message, setMessage] = useState('');
  const [result, setResult] = useState<DemoCalculationResult | null>(null);
  const [instruments, setInstruments] = useState<Record<string, DemoInstrument>>({});
  const [instrumentsLoading, setInstrumentsLoading] = useState(true);
  const [instrumentsError, setInstrumentsError] = useState('');
  const [instrumentsRevision, setInstrumentsRevision] = useState(0);
  const [calculationError, setCalculationError] = useState('');
  const [calculating, setCalculating] = useState(false);
  const [error, setError] = useState(false);
  const [touchedFields, setTouchedFields] = useState<Record<string, Partial<Record<'isin' | 'quantity', boolean>>>>({});
  const [validationRequested, setValidationRequested] = useState(false);
  const [savedFingerprint, setSavedFingerprint] = useState(() => draftFingerprint('', []));
  const [confirmAction, setConfirmAction] = useState<'clear' | 'demo' | null>(null);
  const dialogOpener = useRef<HTMLElement | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const nameInputRef = useRef<HTMLInputElement>(null);
  const resetButtonRef = useRef<HTMLButtonElement>(null);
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

  function requestConfirmation(action: 'clear' | 'demo') {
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
    setValidationRequested(false);
    setSavedFingerprint(draftFingerprint('', []));
    setConfirmAction(null);
    setRestored(false);
  }

  const rowErrors = Object.fromEntries(rows.map(row => {
    const errors = validateTrade(row, instruments);
    const visible: TradeRowError = {};
    if (validationRequested || touchedFields[row.id]?.isin) visible.isin = errors.isin;
    if (validationRequested || touchedFields[row.id]?.quantity) visible.quantity = errors.quantity;
    return [row.id, visible];
  }));

  useEffect(() => {
    const controller = new AbortController();
    setInstrumentsLoading(true);
    setInstrumentsError('');
    fetch('/api/demo/instruments', { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Не удалось загрузить инструменты. Попробуйте обновить страницу позже.');
        return response.json() as Promise<{ instruments: DemoInstrument[] }>;
      })
      .then(data => {
        if (controller.signal.aborted) return;
        setInstruments(Object.fromEntries(data.instruments.map(item => [item.isin, item])));
      })
      .catch(() => {
        if (!controller.signal.aborted) setInstrumentsError('Не удалось загрузить доступные инструменты.');
      })
      .finally(() => { if (!controller.signal.aborted) setInstrumentsLoading(false); });
    return () => controller.abort();
  }, [instrumentsRevision]);

  function updateRow(id: string, field: 'isin' | 'quantity', value: string) {
    setRestored(false);
    setRows(previous => previous.map(row => row.id === id ? { ...row, [field]: value } : row));
    setResult(null);
    setCalculationError('');
    setMessage('');
    setError(false);
  }

  function loadDemo() {
    setConfirmAction(null);
    setRestored(false);
    setCalculationError('');
    setRows(Object.values(instruments).map(instrument => ({
      id: crypto.randomUUID(), isin: instrument.isin, quantity: String(instrument.default_quantity),
    })));
    setResult(null);
    setTouchedFields({});
    setValidationRequested(false);
    setError(false);
    setMessage('');
  }

  async function calculate() {
    if (calculating || instrumentsLoading || instrumentsError || !Object.keys(instruments).length) return;
    setCalculationError('');
    setValidationRequested(true);
    const enteredRows = rows.filter(row => row.isin || row.quantity);
    if (enteredRows.length === 0) {
      setMessage('Введите ISIN и объём хотя бы одной сделки.');
      setError(true);
      return;
    }
    if (enteredRows.some(row => Object.keys(validateTrade(row, instruments)).length > 0)) {
      setMessage('Исправьте выделенные поля в таблице.');
      setError(true);
      return;
    }
    const submittedFingerprint = fingerprint;
    setCalculating(true);
    setError(false);
    setMessage('');
    try {
      const response = await fetch('/api/demo/calculate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ trades: enteredRows.map(row => ({ isin: row.isin, quantity: Number(row.quantity) })) }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(response.status === 409 ? 'Данные за сегодня недоступны. Обновите список бумаг или обратитесь к администратору.' : typeof data.detail === 'string' && !/демо|demo/i.test(data.detail) ? data.detail : 'Не удалось выполнить расчёт. Проверьте данные и попробуйте ещё раз.');
      setResult(data as DemoCalculationResult);
      onCalculated((data as DemoCalculationResult).calculation_id, name);
      setSavedFingerprint(submittedFingerprint);
      setError(false);
      setMessage('');
    } catch (error) {
      setResult(null);
      setCalculationError(error instanceof TypeError || error instanceof SyntaxError ? 'Сервис временно недоступен. Проверьте соединение и попробуйте ещё раз.' : error instanceof Error ? error.message : 'Не удалось выполнить расчёт.');
    } finally {
      setCalculating(false);
    }
  }

  return <section aria-label="Новая сессия">
    <div className="draft-toolbar"><div className="session-name-form"><label htmlFor="new-session-name">Название сессии</label><div className="session-name-controls"><input ref={nameInputRef} id="new-session-name" value={name} disabled={calculating} maxLength={SESSION_NAME_LIMIT} placeholder="Например, Портфель ОФЗ" onChange={event => { setName(event.target.value); setRestored(false); }} /></div></div><button ref={resetButtonRef} type="button" className="clear-draft-button" disabled={calculating || !canReset} onClick={() => requestConfirmation('clear')}>Очистить сессию</button></div>
    {draftStorageError && <p className="status-error" role="status">Браузер не разрешил сохранить черновик. До закрытия страницы введённые данные останутся в форме.</p>}
    <p className="draft-status" role="status">{result && !hasUnsavedChanges ? 'Расчёт сохранён в истории.' : draftStorageError ? 'Черновик останется в форме до закрытия страницы.' : hasUnsavedChanges ? draftSaved ? restored ? 'Черновик восстановлен и сохранён автоматически.' : 'Черновик сохранён автоматически.' : 'Сохраняем черновик…' : 'Введите ISIN и количество бумаг, затем выполните расчёт.'}</p>
    {instrumentsLoading && <RequestState kind="loading" compact title="Загружаем инструменты…">Введённые сделки останутся в таблице.</RequestState>}
    {!instrumentsLoading && instrumentsError && <RequestState kind="error" compact title="Инструменты недоступны" onRetry={() => setInstrumentsRevision(value => value + 1)}>Проверьте соединение и повторите загрузку. Введённые сделки остаются в таблице.</RequestState>}
    {!instrumentsLoading && !instrumentsError && !Object.keys(instruments).length && <RequestState kind="empty" compact title="Нет доступных инструментов" onRetry={() => setInstrumentsRevision(value => value + 1)}>Попробуйте обновить список позже.</RequestState>}
    {calculationError && <RequestState kind="error" compact title="Не удалось выполнить расчёт" onRetry={() => void calculate()}>{calculationError}</RequestState>}
    {calculating && <RequestState kind="loading" compact title="Выполняем расчёт…">Получаем результаты по вашим сделкам.</RequestState>}
    <SessionPanel
      rows={rows} onChange={updateRow}
      onAdd={() => { setRows(previous => [...previous, createEmptyTrade()]); setResult(null); setCalculationError(''); setMessage(''); setError(false); }}
      onRemove={id => { setRows(previous => previous.filter(row => row.id !== id)); setResult(null); setCalculationError(''); setMessage(''); setError(false); }}
      onLoadDemo={Object.keys(instruments).length ? () => { if (rows.some(row => row.isin || row.quantity) || name.trim()) requestConfirmation('demo'); else loadDemo(); } : undefined}
      onCalculate={calculate} calculating={calculating} calculateDisabled={instrumentsLoading || Boolean(instrumentsError) || !Object.keys(instruments).length} message={message} error={error}
      rowErrors={rowErrors} onFieldBlur={(id, field) => setTouchedFields(previous => ({ ...previous, [id]: { ...previous[id], [field]: true } }))}
      instruments={instruments} result={result}
    />
    <dialog ref={dialogRef} className="clear-draft-dialog" aria-labelledby="clear-draft-title" aria-describedby="clear-draft-description"
      onCancel={() => setConfirmAction(null)} onClose={() => { setConfirmAction(null); const opener = dialogOpener.current; if (opener?.isConnected && !opener.matches(':disabled')) opener.focus(); else nameInputRef.current?.focus(); }}>
      <h2 id="clear-draft-title">{confirmAction === 'demo' ? 'Загрузить пример вместо текущих сделок?' : 'Очистить сессию?'}</h2>
      <p id="clear-draft-description">{confirmAction === 'demo' ? 'Текущие строки будут заменены тремя сделками из примера. Название сессии останется прежним.' : 'Название и все введённые сделки будут сброшены. Сохранённые расчёты останутся в истории.'}</p>
      <div className="clear-draft-actions"><button type="button" className="button button-secondary" autoFocus onClick={() => setConfirmAction(null)}>Отмена</button><button type="button" className="button button-primary" onClick={confirmAction === 'demo' ? loadDemo : clearDraft}>{confirmAction === 'demo' ? 'Заменить сделки' : 'Очистить'}</button></div>
    </dialog>
  </section>;
}
