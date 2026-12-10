import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createServer } from 'vite';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

let server, validateRow, calculateTrades, WorkspaceHeader;
before(async () => {
  server = await createServer({ optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, hmr: false, ws: false, watch: null }, appType: 'custom' });
  ({ validateRow } = await server.ssrLoadModule('/src/pages/new-session/NewSessionPage.tsx'));
  ({ calculateTrades } = await server.ssrLoadModule('/src/api/calculations.ts'));
  ({ WorkspaceHeader } = await server.ssrLoadModule('/src/components/workspace-header/WorkspaceHeader.tsx'));
});
after(async () => { await server?.close(); });

test('accepts a well formed ISIN without requiring a CSV catalog', () => {
  assert.deepEqual(validateRow({ id: '1', isin: 'RU000A1038V6', quantity: '-2' }), {});
  assert.ok(validateRow({ id: '1', isin: 'bad', quantity: '0' }).isin);
});

test('sends only trades and lets the server choose market date', async () => {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options });
    return new Response(JSON.stringify(calls.length === 1 ? { id: 'saved' } : { calculation_id: 'saved', trades: [] }), { status: 200 });
  };
  try {
    await calculateTrades([{ id: 'line', isin: 'RU000A1038V6', quantity: '-2' }]);
    const payload = JSON.parse(calls[0].options.body);
    assert.equal('last_trading_date' in payload, false);
    assert.equal(payload.trades[0].quantity, -2);
    assert.equal(calls[1].path, '/api/calculations/saved');
  } finally { globalThis.fetch = original; }
});

test('result currency defaults to RUB in the updated header', () => {
  const html = renderToStaticMarkup(createElement(WorkspaceHeader, { page: 'new', currency: 'RUB', onCurrencyChange() {} }));
  assert.match(html, /Валюта результата:<\/span><span>RUB/);
  assert.doesNotMatch(html, /role="combobox"|role="listbox"/);
});
