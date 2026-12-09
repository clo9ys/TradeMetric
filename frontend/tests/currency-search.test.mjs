import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';

let server;
let filterCurrencies;
let currencyName;
before(async () => {
  server = await createServer({ optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    appType: 'custom',
  });
  ({ filterCurrencies, currencyName } = await server.ssrLoadModule('/src/utils/currencies.ts'));
});
after(async () => { await server?.close(); });

const codes = ['RUB', 'USD', 'EUR', 'CNY', 'AED', 'AUD', 'KZT'];

test('finds currency by full or partial code regardless of case and spaces', () => {
  assert.deepEqual(filterCurrencies(codes, ' cNy '), ['CNY']);
  assert.deepEqual(filterCurrencies(codes, 'eu'), ['EUR']);
});

test('finds currencies by Russian names', () => {
  assert.deepEqual(filterCurrencies(codes, 'ЮАНЬ'), ['CNY']);
  assert.deepEqual(filterCurrencies(codes, 'евро'), ['EUR']);
  assert.deepEqual(filterCurrencies(codes, 'руб'), ['RUB']);
  assert.deepEqual(filterCurrencies(codes, 'доллар'), ['USD', 'AUD']);
  assert.match(currencyName('CNY'), /юань/i);
});

test('empty search preserves every supported currency and its order', () => {
  assert.deepEqual(filterCurrencies(codes, ''), codes);
  assert.deepEqual(filterCurrencies(codes, '   '), codes);
});

test('unknown query cannot add an unsupported currency', () => {
  assert.deepEqual(filterCurrencies(codes, 'XYZ'), []);
  assert.deepEqual(filterCurrencies([], 'CNY'), []);
});
