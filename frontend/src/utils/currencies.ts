const currencyNames = new Intl.DisplayNames(['ru'], { type: 'currency' });

export function currencyName(code: string): string {
  const name = currencyNames.of(code) ?? code;
  return name.charAt(0).toLocaleUpperCase('ru') + name.slice(1);
}

function normalize(value: string): string {
  return value.trim().toLocaleLowerCase('ru').replace(/ё/g, 'е');
}

export function filterCurrencies(codes: string[], query: string): string[] {
  const search = normalize(query);
  return codes.filter(code => normalize(`${code} ${currencyName(code)}`).includes(search));
}
