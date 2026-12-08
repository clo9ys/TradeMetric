import { instrumentName } from './instruments';
import type { DemoCalculationResult } from '../types/session';

export function filterHistory(items: DemoCalculationResult[], query: string, from: string, to: string) {
  const search = query.trim().toLocaleLowerCase('ru');
  return items.filter(item => {
    if (search && ![item.title ?? '', ...item.trades.flatMap(trade => [trade.isin, instrumentName(trade.issue_name), trade.issuer_name ?? ''])].some(value => value.toLocaleLowerCase('ru').includes(search))) return false;
    if (!from && !to) return true;
    if (!item.calculated_at || Number.isNaN(Date.parse(item.calculated_at))) return false;
    const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date(item.calculated_at));
    const part = (type: string) => parts.find(value => value.type === type)?.value;
    const day = `${part('year')}-${part('month')}-${part('day')}`;
    return (!from || day >= from) && (!to || day <= to);
  });
}
