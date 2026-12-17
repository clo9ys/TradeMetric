import { displayDate } from '../../utils/dates';
import { useEffect, useId, useRef, useState } from 'react';
import type { CalculationTrade, CalculationResult } from '../../types/session';
import { calculationTime, formatDecimal } from '../../utils/numbers';
import { useResultCurrency } from '../../contexts/ResultCurrency';
import './TradeDetails.css';
import { instrumentName } from '../../utils/instruments';

interface Props { result: CalculationResult; trade: CalculationTrade; index: number; onClose: () => void }

export function TradeDetails({ result, trade, index, onClose }: Props) {
  const display = useResultCurrency(result);
  const money = display.money;
  const dialog = useRef<HTMLDialogElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const [tab, setTab] = useState<'calculation' | 'instrument'>('calculation');
  const titleId = useId();
  useEffect(() => {
    const previousFocus = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const element = dialog.current;
    element?.showModal();
    closeButton.current?.focus();
    return () => {
      element?.close();
      document.body.style.overflow = previousOverflow;
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, []);
  const coupon = trade.coupon_type === 'floating' ? 'Плавающий' : trade.coupon_type === 'fixed' ? 'Фиксированный' : 'Не указан';
  const source = trade.market_data_source ?? result.source;
  const sourceName = { moex: 'Московская биржа · MOEX ISS', csv: 'CSV', demo: 'Учебный снимок', cbonds: 'Cbonds', rudata: 'RuData', mixed: 'Несколько источников' }[source] ?? 'Не указан';
  const hasInputs = trade.quote_value != null && trade.quote_kind != null
    && trade.price_type != null && trade.dirty_price_per_bond != null
    && trade.duration_used != null && trade.convexity_used != null && trade.fx_rate_rub != null;
  const amount = (value?: string | null, digits = 8) => value == null ? 'Не указан' : formatDecimal(value, digits);
  const currency = trade.currency || '';
  return <dialog ref={dialog} className="trade-details" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); onClose(); }}
    onClick={event => {
      if (event.target !== event.currentTarget) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onClose();
    }}>
    <header className="trade-details-header"><div><span className="detail-eyebrow">Сделка {index + 1} · {trade.quantity < 0 ? 'Короткая позиция' : 'Длинная позиция'}</span><h2 id={titleId}>{trade.isin}</h2><p>{instrumentName(trade.issue_name)}</p></div><button ref={closeButton} type="button" className="detail-close" aria-label="Закрыть подробности" onClick={onClose}>×</button></header>
    <div className="detail-summary"><span>Данные выбранного расчёта</span><span>{result.calculated_at ? calculationTime(result.calculated_at) + ' МСК' : 'Время расчёта не передано'}</span></div>
    <div className="detail-tabs" role="group" aria-label="Раздел подробностей"><button type="button" aria-pressed={tab === 'calculation'} onClick={() => setTab('calculation')}>Расчёт сделки</button><button type="button" aria-pressed={tab === 'instrument'} onClick={() => setTab('instrument')}>О бумаге</button></div>
    {trade.quote_as_of_date && <p className="detail-note">Котировка за {displayDate(trade.quote_as_of_date)}{trade.quote_lag_sessions ? ` · T−${trade.quote_lag_sessions}` : ''}</p>}
    {trade.offer_date_used && <p className="detail-note">DV01 к оферте {displayDate(trade.offer_date_used)}. Использованы выплаты до даты выкупа и опубликованная цена выкупа</p>}
    {tab === 'calculation' ? <section className="detail-content" aria-label="Расчёт сделки">
      <div className="detail-outcome"><span>DV01 сделки</span><strong>{money(trade.dv01_rub, 6)}</strong><p>Изменение стоимости при сдвиге ставки на +1 базисный пункт по используемой методике.</p></div>
      {display.currency !== 'RUB' && <p className="detail-note">{display.error || (display.loading ? 'Загружаем курс…' : `Перевод из RUB: делим на ${display.rate} RUB за 1 ${display.currency}. Банк России, дата действия ${display.document?.effective_date}`)}</p>}
      <h3>Данные сохранённого расчёта</h3>
      <dl className="detail-facts"><div><dt>Количество бумаг</dt><dd>{trade.quantity} шт.</dd></div><div><dt>Стоимость позиции</dt><dd>{money(trade.fair_value_rub)}</dd></div><div><dt>Валюта номинала</dt><dd>{trade.currency || 'Не указана'}</dd></div>{trade.settlement_currency && trade.settlement_currency !== trade.currency && <div><dt>Валюта биржевых расчётов</dt><dd>{trade.settlement_currency}</dd></div>}<div><dt>Валюта результата</dt><dd>{display.currency}</dd></div><div><dt>Купон</dt><dd>{coupon}</dd></div></dl>
      {trade.settlement_currency && trade.settlement_currency !== trade.currency && <p className="detail-note">
        Полная цена приведена к {trade.currency} на одну бумагу. Для оценки в RUB применён один курс ЦБ на дату оценки.
      </p>}
      {hasInputs && <>
        <h3>Параметры, использованные в расчёте</h3>
        <dl className="detail-facts">
          <div><dt>Номинал одной облигации</dt><dd>{amount(trade.nominal_per_bond)} {currency}</dd></div>
          <div><dt>Котировка</dt><dd>{amount(trade.quote_value)} {trade.quote_kind === 'percent' ? '% от номинала' : currency}</dd></div>
          <div><dt>Тип цены</dt><dd>{trade.price_type === 'dirty' ? 'Полная, с НКД' : 'Чистая, без НКД'}</dd></div>
          <div><dt>НКД одной облигации</dt><dd>{amount(trade.accrued_per_bond)} {trade.accrued_per_bond != null ? currency : ''}</dd></div>
          <div><dt>Дата НКД</dt><dd>{trade.accrued_as_of_date || 'Не указана'}</dd></div>
          <div><dt>Цена с НКД одной облигации</dt><dd>{amount(trade.dirty_price_per_bond)} {currency}</dd></div>
          {trade.coupon_frequency != null && <div><dt>Купонных выплат в год</dt><dd>{trade.coupon_frequency}</dd></div>}
          <div><dt>Использованная дюрация D</dt><dd>{amount(trade.duration_used, 12)} лет</dd></div>
          <div><dt>Использованная выпуклость C</dt><dd>{amount(trade.convexity_used, 12)} лет²</dd></div>
          {trade.risk_as_of_date && <div><dt>Дата риск-параметров</dt><dd>{trade.risk_as_of_date}</dd></div>}
        </dl>
        {trade.price_type === 'dirty' && <p className="detail-note">НКД уже включён в полную цену и повторно не прибавляется.</p>}
      </>}
      <h3>Как считается результат</h3>
      <ol className="calculation-steps"><li><strong>Цена с НКД</strong><p>Если котировка дана в процентах, цена равна номиналу × котировка / 100. К чистой цене в валюте бумаги добавляется НКД. В грязную цену НКД уже включён.</p></li><li><strong>Стоимость позиции</strong><p>Количество × цена с НКД × курс к рублю.</p></li><li><strong>Чувствительность к ставке</strong><p className="detail-formula">DV01 = стоимость × (−D × 0,0001 + ½ × C × 0,0001²)</p><p>D — использованная модифицированная дюрация, C — выпуклость.</p></li></ol>
      {trade.coupon_type === 'floating' && <p className="detail-note">Для плавающего купона D = 1 / число купонов в год, C = 0.</p>}
      {trade.fx_rate_rub && <dl className="detail-facts"><div><dt>Курс к рублю за единицу валюты</dt><dd>{trade.fx_rate_rub}</dd></div><div><dt>Источник курса</dt><dd>{trade.fx_source === 'CBR' ? 'Банк России' : trade.fx_source || 'Не указан'}</dd></div><div><dt>Дата действия курса</dt><dd>{trade.fx_effective_date || 'Не указана'}</dd></div></dl>}
      {hasInputs ? <div className="detail-substitution">
        <h3>Подстановка использованных значений</h3>
        {display.currency !== 'RUB' && <p>Базовый расчёт сохранён в RUB. Затем стоимость и DV01 переводятся в {display.currency}.</p>}
        <p className="detail-formula">Стоимость = {trade.quantity} × {trade.dirty_price_per_bond} × {trade.fx_rate_rub} = {trade.fair_value_rub} RUB</p>
        <p className="detail-formula">DV01 = {trade.fair_value_rub} × (−({trade.duration_used}) × 0,0001 + ½ × {trade.convexity_used} × 0,0001²) = {trade.dv01_rub} RUB</p>
        {display.currency !== 'RUB' && display.rate && <><p className="detail-formula">Стоимость в {display.currency} = {trade.fair_value_rub} RUB / {display.rate} = {money(trade.fair_value_rub)}</p><p className="detail-formula">DV01 в {display.currency} = {trade.dv01_rub} RUB / {display.rate} = {money(trade.dv01_rub, 6)}</p></>}
      </div> : <div className="detail-unavailable"><h3>Подробные параметры не переданы</h3><p>Для этой записи доступен сохранённый результат. Обновите страницу, чтобы загрузить подробности. Недостающие значения не заменяются текущими котировками.</p></div>}
      <p className="detail-footnote">Показаны данные выбранной строки сохранённого расчёта. Текущие рыночные котировки не подменяют исторический результат. Числа округлены только для отображения.</p>
    </section> : <section className="detail-content" aria-label="О бумаге"><h3>Сведения об инструменте</h3><dl className="detail-facts"><div><dt>ISIN</dt><dd>{trade.isin}</dd></div><div><dt>Наименование</dt><dd>{instrumentName(trade.issue_name)}</dd></div><div><dt>Эмитент</dt><dd>{trade.issuer_name || 'Не указан'}</dd></div><div><dt>Валюта</dt><dd>{trade.currency || 'Не указана'}</dd></div><div><dt>Купон</dt><dd>{coupon}</dd></div><div><dt>Источник</dt><dd>{sourceName}</dd></div><div><dt>Дата котировки</dt><dd>{trade.quote_as_of_date || 'Не указана'}</dd></div>{trade.quote_source && <div><dt>Источник котировки</dt><dd>{trade.quote_source}</dd></div>}{trade.settlement_date && <div><dt>Дата денежных расчётов</dt><dd>{trade.settlement_date}</dd></div>}{trade.board_id && <div><dt>Режим торгов</dt><dd>{trade.board_id}</dd></div>}</dl></section>}
  </dialog>;
}
