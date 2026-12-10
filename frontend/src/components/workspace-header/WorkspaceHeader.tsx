import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ChevronIcon } from '../icons/Icons';
import type { Currency, Page } from '../../types/session';
import { currencyName, filterCurrencies } from '../../utils/currencies';
import './WorkspaceHeader.css';
import { useDisplayCurrency } from '../../contexts/ResultCurrency';

interface Props { adminMode?: boolean; page: Page }

export function WorkspaceHeader({ adminMode = false, page }: Props) {
  const { currency, chooseCurrency: setCurrency } = useDisplayCurrency();
  const [isOpen, setIsOpen] = useState(false);
  const [currencies, setCurrencies] = useState<Currency[]>(['RUB']);
  const [currenciesLoading, setCurrenciesLoading] = useState(true);
  const [currenciesError, setCurrenciesError] = useState(false);
  const [currenciesRevision, setCurrenciesRevision] = useState(0);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const pickerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const optionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const listId = useId();
  const filteredCurrencies = useMemo(() => filterCurrencies(currencies, query), [currencies, query]);
  const activeCode = filteredCurrencies[activeIndex];

  useEffect(() => {
    const controller = new AbortController();
    setCurrenciesLoading(true);
    setCurrenciesError(false);
    fetch('/api/currencies', { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Currencies unavailable');
        const data: { currencies: string[] } = await response.json();
        if (!Array.isArray(data.currencies) || !data.currencies.includes('RUB')
          || !data.currencies.every(code => typeof code === 'string' && /^[A-Z]{3}$/.test(code))) {
          throw new Error('Invalid currencies');
        }
        if (!controller.signal.aborted) setCurrencies([...new Set(data.currencies)]);
      })
      .catch(() => { if (!controller.signal.aborted) setCurrenciesError(true); })
      .finally(() => { if (!controller.signal.aborted) setCurrenciesLoading(false); });
    return () => controller.abort();
  }, [currenciesRevision]);

  useEffect(() => {
    if (!isOpen) return;
    searchRef.current?.focus();
    const handlePointerDown = (event: PointerEvent) => {
      if (!pickerRef.current?.contains(event.target as Node)) setIsOpen(false);
    };
    document.addEventListener('pointerdown', handlePointerDown);
    return () => document.removeEventListener('pointerdown', handlePointerDown);
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) optionRefs.current[activeIndex]?.scrollIntoView({ block: 'nearest' });
  }, [isOpen, activeIndex, filteredCurrencies]);

  function openPicker() {
    setQuery('');
    setActiveIndex(Math.max(0, currencies.indexOf(currency)));
    setIsOpen(true);
  }

  function chooseCurrency(code: Currency) {
    setCurrency(code);
    setIsOpen(false);
    triggerRef.current?.focus();
  }

  function handleSearchKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (!filteredCurrencies.length) return;
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      setActiveIndex(index => (index + direction + filteredCurrencies.length) % filteredCurrencies.length);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (activeCode) chooseCurrency(activeCode);
    }
  }

  return <header className="workspace-header">
    <nav className="tabs" aria-label="Расчёты">
      <a className={`tab ${page === 'new' ? 'active' : ''}`} href={adminMode ? '#adm_new' : '#new'} aria-current={page === 'new' ? 'page' : undefined}>Новая сессия</a>
      <a className={`tab ${page === 'history' ? 'active' : ''}`} href={adminMode ? '#adm_history' : '#history'} aria-current={page === 'history' ? 'page' : undefined}>История</a>
    </nav>
    <div className="currency-picker" ref={pickerRef}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setIsOpen(false);
      }}
      onKeyDown={event => {
        if (event.key === 'Escape' && isOpen) {
          event.preventDefault();
          setIsOpen(false);
          triggerRef.current?.focus();
        }
      }}>
      <button type="button" className="currency-picker-trigger" ref={triggerRef}
        aria-haspopup="listbox" aria-expanded={isOpen} aria-controls={isOpen ? listId : undefined}
        onClick={() => { if (isOpen) setIsOpen(false); else openPicker(); }}
        onKeyDown={event => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (isOpen) searchRef.current?.focus();
            else openPicker();
          }
        }}>
        <span>Валюта результата:</span><span>{currency}</span><ChevronIcon />
      </button>
      {isOpen && <div className="currency-picker-options">
        <input ref={searchRef} className="currency-picker-search" type="search"
          role="combobox" aria-label="Поиск валюты" aria-autocomplete="list" aria-expanded={isOpen}
          aria-controls={listId} aria-activedescendant={activeCode ? `${listId}-${activeCode}` : undefined}
          placeholder="Код или название" value={query} autoComplete="off" spellCheck={false}
          onChange={event => { setQuery(event.target.value); setActiveIndex(0); }}
          onKeyDown={handleSearchKeyDown} />
        {currenciesLoading && <p className="currency-picker-status" role="status">Загружаем валюты…</p>}
        {currenciesError && <div className="currency-picker-status" role="status">Не удалось загрузить валюты. <button type="button" className="currency-picker-retry" onClick={() => setCurrenciesRevision(value => value + 1)}>Повторить</button></div>}
        <p className="currency-picker-status">Стоимость и DV01 отображаются в выбранной валюте по курсу ЦБ на дату расчёта</p>
        <div className="currency-picker-list" id={listId} role="listbox" aria-label="Валюта результата" aria-busy={currenciesLoading}>
        {filteredCurrencies.map((option, index) => <button key={option} type="button" tabIndex={-1}
          id={`${listId}-${option}`} data-active={index === activeIndex}
          className="currency-picker-option" role="option" aria-selected={option === currency}
          ref={element => { optionRefs.current[index] = element; }}
          // Safari может увести фокус в body до click и закрыть список через onBlur.
          // Сохраняем фокус в поиске до выбора.
          onMouseDown={event => { if (event.button === 0) event.preventDefault(); }}
          onClick={() => chooseCurrency(option)}>
          <span className="currency-picker-label"><span>{option}</span><span className="currency-picker-name">{currencyName(option)}</span></span><span aria-hidden="true">{option === currency ? '✓' : ''}</span>
        </button>)}
        </div>
        {!currenciesLoading && !filteredCurrencies.length && <p className="currency-picker-status" role="status">Валюта не найдена. Измените запрос.</p>}
      </div>}
    </div>
  </header>;
}
