const exampleNames: Record<string, string> = {
  'DEMO fixed clean': 'Фиксированный купон · чистая цена',
  'DEMO fixed dirty short': 'Фиксированный купон · полная цена',
  'DEMO floating clean': 'Плавающий купон · чистая цена',
};

export function instrumentName(name?: string): string {
  return name ? exampleNames[name] ?? name : 'Название не указано';
}
