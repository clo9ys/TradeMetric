export function parseDate(value: string): Date | undefined {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return undefined;
  const [year, month, day] = value.split('-').map(Number);
  if (year < 100) return undefined;
  const date = new Date(year, month - 1, day);
  return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day ? date : undefined;
}
export function dateValue(date: Date): string {
  return `${String(date.getFullYear()).padStart(4, '0')}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}
export function displayDate(value: string): string {
  return parseDate(value) ? value.split('-').reverse().join('.') : '';
}
export function parseTypedDate(value: string): string | undefined {
  if (!/^\d{2}\.\d{2}\.\d{4}$/.test(value)) return undefined;
  const iso = value.split('.').reverse().join('-');
  return parseDate(iso) ? iso : undefined;
}
export function moscowToday(): Date {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Moscow', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date());
  const part = (type: string) => parts.find(item => item.type === type)?.value;
  return parseDate(`${part('year')}-${part('month')}-${part('day')}`)!;
}
