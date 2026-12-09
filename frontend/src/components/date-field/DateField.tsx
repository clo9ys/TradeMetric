import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { DayPicker } from '@daypicker/react';
import { ru } from '@daypicker/react/locale/ru';
import { dateValue, displayDate, moscowToday, parseDate, parseTypedDate } from '../../utils/dates';
import '@daypicker/react/style.css';
import './DateField.css';

interface Props { label: string; value: string; onChange: (value: string) => void; min?: string; max?: string }
export function DateField({ label, value, onChange, min, max }: Props) {
  const id = useId();
  const field = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(() => displayDate(value));
  const [invalid, setInvalid] = useState(false);
  const [month, setMonth] = useState(() => parseDate(value) ?? moscowToday());
  const [position, setPosition] = useState({ top: 0, left: 0, width: 328 });
  useEffect(() => { setText(displayDate(value)); setInvalid(false); }, [value]);
  const outsideRange = (iso: string) => Boolean((min && iso < min) || (max && iso > max));
  const today = moscowToday();

  function showCalendar() {
    const rect = field.current!.getBoundingClientRect();
    const width = Math.min(328, window.innerWidth - 24);
    const height = Math.min(448, window.innerHeight - 24);
    const top = rect.top > height + 12 && window.innerHeight - rect.bottom < height + 8
      ? rect.top - height - 8 : Math.max(12, Math.min(rect.bottom + 8, window.innerHeight - height - 12));
    setPosition({ top, left: Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 12)), width });
    setMonth(parseDate(value) ?? today);
    setOpen(true);
  }
  function choose(iso: string) {
    onChange(iso); setText(displayDate(iso)); setInvalid(false); setOpen(false);
    trigger.current?.focus();
  }
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!field.current?.contains(event.target as Node) && !panel.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); setOpen(false); trigger.current?.focus(); }
    };
    const scroll = (event: Event) => { if (!panel.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    window.addEventListener('resize', scroll);
    window.addEventListener('scroll', scroll, true);
    return () => {
      document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape);
      window.removeEventListener('resize', scroll); window.removeEventListener('scroll', scroll, true);
    };
  }, [open]);

  function updateText(next: string) {
    setText(next); setInvalid(false);
    if (!next) onChange('');
    const iso = parseTypedDate(next);
    if (iso && !outsideRange(iso)) onChange(iso);
  }
  function checkText() {
    const iso = parseTypedDate(text);
    setInvalid(Boolean(text && (!iso || outsideRange(iso))));
  }
  return <div ref={field} className="date-field" onBlur={event => {
    if (event.relatedTarget && open && !field.current?.contains(event.relatedTarget) && !panel.current?.contains(event.relatedTarget)) setOpen(false);
  }}>
    <label htmlFor={id}>{label}</label>
    <div className={`date-field-control${open ? ' date-field-open' : ''}`}>
      <input id={id} type="text" inputMode="numeric" placeholder="дд.мм.гггг" maxLength={10} value={text}
        autoComplete="off" aria-invalid={invalid} aria-describedby={invalid ? `${id}-error` : undefined}
        onChange={event => updateText(event.target.value)} onBlur={checkText}
        onKeyDown={event => { if (event.key === 'ArrowDown') { event.preventDefault(); showCalendar(); } else if (event.key === 'Enter') { event.preventDefault(); checkText(); } }} />
      <button ref={trigger} type="button" className="date-field-trigger" aria-label={`Открыть календарь: ${label}`}
        aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? `${id}-calendar` : undefined}
        onClick={() => open ? setOpen(false) : showCalendar()}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="3" /><path d="M7 3v4m10-4v4M3 11h18m-13 4h2m4 0h2m-8 3h2" /></svg>
      </button>
    </div>
    {invalid && <span id={`${id}-error`} className="date-field-error" role="alert">{min || max ? 'Проверьте дату и границы периода.' : 'Укажите дату в формате дд.мм.гггг.'}</span>}
    {open && createPortal(<div ref={panel} id={`${id}-calendar`} className="date-picker-popover" role="dialog" aria-label={`Выбор даты: ${label}`}
      style={{ top: position.top, left: position.left, width: position.width }}
      onBlur={event => { if (event.relatedTarget && !panel.current?.contains(event.relatedTarget) && !field.current?.contains(event.relatedTarget)) setOpen(false); }}>
      <div className="date-picker-eyebrow">{label}</div>
      <DayPicker mode="single" locale={ru} weekStartsOn={1} month={month} onMonthChange={setMonth}
        selected={parseDate(value)} onSelect={date => choose(date ? dateValue(date) : '')} today={today}
        captionLayout="dropdown" navLayout="around" startMonth={new Date(1900, 0)} endMonth={new Date(2100, 11)}
        showOutsideDays fixedWeeks autoFocus disabled={[...(min ? [{ before: parseDate(min)! }] : []), ...(max ? [{ after: parseDate(max)! }] : [])]}
        labels={{ labelPrevious: () => 'Предыдущий месяц', labelNext: () => 'Следующий месяц', labelMonthDropdown: () => 'Месяц', labelYearDropdown: () => 'Год' }} />
      <div className="date-picker-footer" onMouseDown={event => { if (event.button === 0) event.preventDefault(); }}><button type="button" disabled={outsideRange(dateValue(today))} onClick={() => choose(dateValue(today))}>Сегодня</button><button type="button" disabled={!value && !text} onClick={() => choose('')}>Очистить</button></div>
    </div>, document.body)}
  </div>;
}
