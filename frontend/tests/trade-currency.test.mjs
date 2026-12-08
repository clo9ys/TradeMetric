import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server;
let TradeTable;
before(async () => {
  server = await createServer({
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    appType: 'custom',
  });
  ({ TradeTable } = await server.ssrLoadModule('/src/components/trade-table/TradeTable.tsx'));
});
after(async () => { await server?.close(); });

const rubIsin = 'RUDEMO000016';
const cnyIsin = 'RUDEMO000024';
function currencyCells(isins, instruments, readOnly = false) {
  const html = renderToStaticMarkup(createElement(TradeTable, {
    rows: isins.map((isin, index) => ({ id: String(index), isin, quantity: '1' })),
    instruments,
    readOnly,
  }));
  const cells = [...html.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map(match => match[1]);
  return cells.filter((_, index) => index % 7 === 3).map(cell => cell.replace(/<[^>]*>/g, ''));
}

for (const currency of ['RUB', 'USD', 'EUR', 'CNY', 'AED', 'KZT', 'XDR']) {
  test(`shows ${currency} from instrument data for the entered ISIN`, () => {
    assert.deepEqual(currencyCells([cnyIsin], {
      [cnyIsin]: { isin: cnyIsin, currency },
    }), [currency]);
  });
}

test('matches currencies by ISIN when several instruments are available', () => {
  const instruments = {
    [rubIsin]: { isin: rubIsin, currency: 'RUB' },
    [cnyIsin]: { isin: cnyIsin, currency: 'CNY' },
  };
  assert.deepEqual(currencyCells([cnyIsin, rubIsin, cnyIsin], instruments), ['CNY', 'RUB', 'CNY']);
  assert.deepEqual(currencyCells([cnyIsin], instruments, true), ['CNY']);
});

test('clears the displayed currency for an empty, unknown or incomplete ISIN', () => {
  const instruments = { [cnyIsin]: { isin: cnyIsin, currency: 'CNY' } };
  assert.deepEqual(currencyCells([cnyIsin], instruments), ['CNY']);
  assert.deepEqual(currencyCells(['', rubIsin, cnyIsin.slice(0, -1)], instruments), ['—', '—', '—']);
});
