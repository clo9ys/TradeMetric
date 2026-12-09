import { useEffect, useId, useRef, useState } from 'react';
import type { CalculationTrade, DemoCalculationResult } from '../../types/session';
import { calculationTime, money } from '../../utils/numbers';
import './TradeDetails.css';
import { instrumentName } from '../../utils/instruments';

interface Props { result: DemoCalculationResult; trade: CalculationTrade; index: number; onClose: () => void }

export function TradeDetails({ result, trade, index, onClose }: Props) {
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
    {tab === 'calculation' ? <section className="detail-content" aria-label="Расчёт сделки">
      <div className="detail-outcome"><span>DV01 сделки</span><strong>{money(trade.dv01_rub, 6)}</strong><p>Изменение стоимости при сдвиге ставки на +1 базисный пункт по используемой методике.</p></div>
      <h3>Данные сохранённого расчёта</h3>
      <dl className="detail-facts"><div><dt>Количество бумаг</dt><dd>{trade.quantity} шт.</dd></div><div><dt>Стоимость позиции</dt><dd>{money(trade.fair_value_rub)}</dd></div><div><dt>Валюта бумаги</dt><dd>{trade.currency || 'Не указана'}</dd></div><div><dt>Валюта результата</dt><dd>RUB</dd></div><div><dt>Купон</dt><dd>{coupon}</dd></div></dl>
      <h3>Как считается результат</h3>
      <ol className="calculation-steps"><li><strong>Цена с НКД</strong><p>Если котировка дана в процентах, цена равна номиналу × котировка / 100. К чистой цене в валюте бумаги добавляется НКД. В грязную цену НКД уже включён.</p></li><li><strong>Стоимость позиции</strong><p>Количество × цена с НКД × курс к рублю.</p></li><li><strong>Чувствительность к ставке</strong><p className="detail-formula">DV01 = стоимость × (−D × 0,0001 + ½ × C × 0,0001²)</p><p>D — использованная модифицированная дюрация, C — выпуклость.</p></li></ol>
      {trade.coupon_type === 'floating' && <p className="detail-note">Для плавающего купона D = 1 / число купонов в год, C = 0.</p>}
      {trade.fx_rate_rub && <dl className="detail-facts"><div><dt>Курс к рублю за единицу валюты</dt><dd>{trade.fx_rate_rub}</dd></div><div><dt>Источник курса</dt><dd>{trade.fx_source === 'CBR' ? 'Банк России' : trade.fx_source || 'Не указан'}</dd></div><div><dt>Дата действия курса</dt><dd>{trade.fx_effective_date || 'Не указана'}</dd></div></dl>}
      <div className="detail-unavailable"><h3>Часть исходных данных недоступна</h3><p>Котировка, номинал, НКД, дюрация и выпуклость не включены в это представление сохранённого расчёта. Полная числовая подстановка в формулу пока недоступна.</p></div>
      <p className="detail-footnote">Показаны данные выбранной строки сохранённого расчёта. Текущие рыночные котировки не подменяют исторический результат. Числа округлены только для отображения.</p>
    </section> : <section className="detail-content" aria-label="О бумаге"><h3>Сведения об инструменте</h3><dl className="detail-facts"><div><dt>ISIN</dt><dd>{trade.isin}</dd></div><div><dt>Наименование</dt><dd>{instrumentName(trade.issue_name)}</dd></div><div><dt>Эмитент</dt><dd>{trade.issuer_name || 'Не указан'}</dd></div><div><dt>Валюта</dt><dd>{trade.currency || 'Не указана'}</dd></div><div><dt>Купон</dt><dd>{coupon}</dd></div><div><dt>Источник</dt><dd>{sourceName}</dd></div><div><dt>Дата котировки</dt><dd>{trade.quote_as_of_date || 'Не указана'}</dd></div>{trade.settlement_date && <div><dt>Дата денежных расчётов</dt><dd>{trade.settlement_date}</dd></div>}{trade.board_id && <div><dt>Режим торгов</dt><dd>{trade.board_id}</dd></div>}</dl></section>}
  </dialog>;
}
