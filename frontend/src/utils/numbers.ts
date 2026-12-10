// Keep decimal strings from the API exact, including values above Number.MAX_SAFE_INTEGER.
function decimal(value: string) {
  const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:[eE]([+-]?\d+))?$/.exec(value);
  if (!match || value.length > 1000) throw new Error('Invalid decimal');
  const exponent = Number(match[4] ?? 0);
  if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 1000) throw new Error('Invalid exponent');
  const fraction = match[3] ?? '';
  let scale = fraction.length - exponent;
  let units = BigInt(match[2] + fraction) * (match[1] === '-' ? -1n : 1n);
  if (scale < 0) { units *= 10n ** BigInt(-scale); scale = 0; }
  return { units, scale };
}

export function compareDecimals(a: string, b: string): number {
  const left = decimal(a), right = decimal(b);
  const scale = Math.max(left.scale, right.scale);
  const difference = left.units * 10n ** BigInt(scale - left.scale) - right.units * 10n ** BigInt(scale - right.scale);
  return difference < 0n ? -1 : difference > 0n ? 1 : 0;
}

export function formatDecimal(value: string, digits = 2): string {
  try {
    const { units, scale } = decimal(value);
    const negative = units < 0n;
    let rounded = negative ? -units : units;
    if (scale > digits) {
      const divisor = 10n ** BigInt(scale - digits);
      rounded = (rounded + divisor / 2n) / divisor;
    } else rounded *= 10n ** BigInt(digits - scale);
    const factor = 10n ** BigInt(digits);
    const integer = new Intl.NumberFormat('ru-RU').format(rounded / factor);
    const fraction = digits ? (rounded % factor).toString().padStart(digits, '0').replace(/0+$/, '') : '';
    return `${negative && rounded !== 0n ? '−' : ''}${integer}${fraction ? `,${fraction}` : ''}`;
  } catch { return '—'; }
}

export const money = (value: string, digits = 2) => `${formatDecimal(value, digits)} ₽`;

// Делим десятичные значения как целые дроби. Округляем только итог отображения.
export function currencyMoney(value: string, currency: string, rubPerUnit: string, digits = 2): string {
  try {
    const amount = decimal(value), rate = decimal(rubPerUnit);
    if (rate.units <= 0n) throw new Error('Invalid rate');
    const negative = amount.units < 0n;
    const numerator = (negative ? -amount.units : amount.units) * 10n ** BigInt(rate.scale + digits);
    const denominator = rate.units * 10n ** BigInt(amount.scale);
    const rounded = (2n * numerator + denominator) / (2n * denominator);
    const raw = rounded.toString().padStart(digits + 1, '0');
    const scaled = (negative ? '-' : '') + (digits ? raw.slice(0, -digits) + '.' + raw.slice(-digits) : raw);
    return `${formatDecimal(scaled, digits)} ${currency === 'RUB' ? '₽' : currency}`;
  } catch { return '—'; }
}
export function calculationTime(value?: string): string {
  if (!value || Number.isNaN(Date.parse(value))) return 'Время не указано';
  return new Date(value).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow', dateStyle: 'short', timeStyle: 'short' });
}
