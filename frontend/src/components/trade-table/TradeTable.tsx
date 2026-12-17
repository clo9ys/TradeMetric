import { displayDate } from '../../utils/dates';
import { TrashIcon } from '../icons/Icons';
import type { BondInstrument, TradeRow, TradeRowError } from '../../types/session';
import './TradeTable.css';
import { instrumentName } from '../../utils/instruments';

interface Props {
  rows: TradeRow[];
  readOnly?: boolean;
  onChange?: (id: string, field: 'isin' | 'quantity', value: string) => void;
  onRemove?: (id: string) => void;
  instruments?: Record<string, BondInstrument>;
  errors?: Record<string, TradeRowError>;
  onFieldBlur?: (id: string, field: 'isin' | 'quantity') => void;
}

export function TradeTable({ rows, readOnly = false, onChange, onRemove, instruments = {}, errors = {}, onFieldBlur }: Props) {
  return <div className="trade-table-scroll">
    <table className="trade-table">
      <caption className="sr-only">Сделки с облигациями</caption>
      <colgroup><col className="col-number" /><col className="col-isin" /><col className="col-name" /><col className="col-currency" /><col className="col-issuer" /><col className="col-quantity" /><col className="col-delete" /></colgroup>
      <thead><tr><th scope="col">#</th><th scope="col">ISIN</th><th scope="col">Наименование</th><th scope="col">Валюта</th><th scope="col">Эмитент</th><th scope="col">Бумаг, шт.</th><th scope="col"><span className="sr-only">Действия</span></th></tr></thead>
      <tbody>{rows.map((row, index) => <tr key={row.id}>
        <td className="row-number">{index + 1}</td>
        <td data-label="ISIN"><input aria-label={`ISIN, строка ${index + 1}`} aria-invalid={Boolean(errors[row.id]?.isin)} aria-describedby={[
          errors[row.id]?.isin && `isin-error-${row.id}`,
          errors[row.id]?.calculation && `calculation-error-${row.id}`,
        ].filter(Boolean).join(' ') || undefined} className="trade-input isin-input" placeholder="Введите ISIN" value={row.isin} maxLength={12} autoComplete="off" spellCheck={false} readOnly={readOnly} onBlur={() => onFieldBlur?.(row.id, 'isin')} onChange={event => onChange?.(row.id, 'isin', event.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ''))} />{errors[row.id]?.isin && <small className="trade-field-error" id={`isin-error-${row.id}`}>{errors[row.id].isin}</small>}
          {errors[row.id]?.calculation && <small className="trade-field-error" id={`calculation-error-${row.id}`}>{errors[row.id].calculation}</small>}
          {instruments[row.isin]?.offer_date_used && <small className="result-issuer">DV01 к оферте {displayDate(instruments[row.isin].offer_date_used!)}</small>}
        </td>
        <td data-label="Наименование"><div className={`empty-field${instruments[row.isin]?.issue_name ? ' filled-field' : ''}`}>{instruments[row.isin] ? instrumentName(instruments[row.isin].issue_name ?? undefined) : '—'}</div></td>
        <td data-label="Валюта"><div className={`empty-field${instruments[row.isin]?.currency ? ' filled-field' : ''}`}>{instruments[row.isin]?.currency ?? '—'}</div>
          {instruments[row.isin]?.settlement_currency && instruments[row.isin].settlement_currency !== instruments[row.isin].currency
            && <small className="result-issuer">Торги в {instruments[row.isin].settlement_currency}</small>}
        </td>
        <td data-label="Эмитент"><div className={`empty-field${instruments[row.isin]?.issuer_name ? ' filled-field' : ''}`} title={instruments[row.isin]?.issuer_name ?? undefined}>{instruments[row.isin]?.issuer_name || '—'}</div></td>
        <td data-label="Количество бумаг">
          <input
            aria-label={`Объём, строка ${index + 1}`}
            aria-invalid={Boolean(errors[row.id]?.quantity)}
            aria-describedby={errors[row.id]?.quantity ? `quantity-error-${row.id}` : undefined}
            className="trade-input"
            placeholder="0"
            maxLength={30} value={row.quantity}
            type="text"
            inputMode="numeric"
            autoComplete="off"
            readOnly={readOnly}
            onBlur={() => onFieldBlur?.(row.id, 'quantity')}
            onChange={event => onChange?.(row.id, 'quantity', event.target.value)}
          />
          {!readOnly && <button type="button" className="quantity-direction" aria-label={`Короткая позиция, строка ${index + 1}`} aria-pressed={row.quantity.startsWith('-')} onClick={() => onChange?.(row.id, 'quantity', row.quantity.startsWith('-') ? row.quantity.slice(1) : '-' + row.quantity)}>{row.quantity.startsWith('-') ? 'Короткая позиция' : 'Длинная позиция'} ⇄</button>}
          {errors[row.id]?.quantity && <small className="trade-field-error" id={`quantity-error-${row.id}`}>{errors[row.id].quantity}</small>}
        </td>
        <td className="delete-cell"><button type="button" className="delete-button" aria-label={`Удалить строку ${index + 1}`} disabled={readOnly} onClick={() => onRemove?.(row.id)}><TrashIcon /></button></td>
      </tr>)}</tbody>
    </table>
  </div>;
}
