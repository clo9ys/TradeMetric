import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server, numbers, drafts, validation, history, auth, ResultsCards, TradeDetails, dates, instruments, NewSessionPage, HistoryPage, LoginPage, AdminPage;
before(async () => {
  server = await createServer({ server: { middlewareMode: true, hmr: false, ws: false, watch: null }, appType: 'custom' });
  [numbers, drafts, validation, history, auth, { ResultsCards }, { TradeDetails }] = await Promise.all([
    server.ssrLoadModule('/src/utils/numbers.ts'), server.ssrLoadModule('/src/utils/sessionDraft.ts'),
    server.ssrLoadModule('/src/utils/tradeValidation.ts'), server.ssrLoadModule('/src/utils/history.ts'),
    server.ssrLoadModule('/src/api/auth.ts'), server.ssrLoadModule('/src/components/results-cards/ResultsCards.tsx'),
    server.ssrLoadModule('/src/components/results-cards/TradeDetails.tsx'),
  ]);
  [dates, instruments, { NewSessionPage }, { HistoryPage }, { LoginPage }, { AdminPage }] = await Promise.all([
    server.ssrLoadModule('/src/utils/dates.ts'), server.ssrLoadModule('/src/utils/instruments.ts'),
    server.ssrLoadModule('/src/pages/new-session/NewSessionPage.tsx'), server.ssrLoadModule('/src/pages/history/HistoryPage.tsx'),
    server.ssrLoadModule('/src/pages/login/LoginPage.tsx'), server.ssrLoadModule('/src/pages/admin/AdminPage.tsx'),
  ]);
});
after(async () => { await server?.close(); });
const compact = value => value.replace(/\s/g, '');
const trade = { isin: 'RUDEMO000016', issue_name: 'Тестовая бумага', issuer_name: 'Учебный эмитент', currency: 'RUB', coupon_type: 'fixed', quantity: 10, fair_value_rub: '10248.00', dv01_rub: '-4.303160820000' };
const result = { calculation_id: 'one', title: 'Портфель', calculated_at: '2026-12-07T22:30:00Z', source: 'demo', currency: 'RUB', total_dv01_rub: '-4.30316082', total_fair_value_rub: '10248', trades: [trade] };

test('formats large decimal amounts without losing digits and rounds half away from zero', () => {
  assert.equal(compact(numbers.formatDecimal('9007199254740993.125')), '9007199254740993,13');
  assert.equal(numbers.formatDecimal('-1.005'), '−1,01');
  assert.equal(numbers.formatDecimal('-0.00001', 2), '0');
  assert.equal(numbers.formatDecimal('1E-7', 6), '0');
  assert.equal(compact(numbers.formatDecimal('1.23E+5')), '123000');
  assert.equal(numbers.formatDecimal('NaN'), '—');
  assert.equal(numbers.formatDecimal('1e100000'), '—');
});
test('sorts exact decimals, including negatives and near equal large values', () => {
  assert.equal(numbers.compareDecimals('9007199254740993.1', '9007199254740993.2'), -1);
  assert.equal(numbers.compareDecimals('-0.3', '-0.25'), -1);
  assert.equal(numbers.compareDecimals('1.000', '1e0'), 0);
});
test('formats calculation times in Moscow and handles missing dates', () => {
  assert.match(numbers.calculationTime(result.calculated_at), /08\.12\.2026/);
  assert.equal(numbers.calculationTime('invalid'), 'Время не указано');
});
test('validates the ISIN checksum, short quantities, zero and unsafe integers', () => {
  assert.equal(validation.validISIN(trade.isin), true);
  assert.equal(validation.validISIN('RUDEMO000017'), false);
  assert.deepEqual(validation.validateTrade({ isin: trade.isin, quantity: '-5' }, { [trade.isin]: trade }), {});
  assert.ok(validation.validateTrade({ isin: trade.isin, quantity: '0' }, { [trade.isin]: trade }).quantity);
  assert.ok(validation.validateTrade({ isin: trade.isin, quantity: '9007199254740993' }, { [trade.isin]: trade }).quantity);
  assert.deepEqual(validation.validateTrade({ isin: '', quantity: '' }, {}), {});
});
test('accepts an ISIN for direct lookup and rejects a malformed checksum', () => {
  assert.deepEqual(validation.validateTrade({ isin: trade.isin, quantity: '1' }), {});
  assert.match(validation.validateTrade({ isin: 'RUDEMO000017', quantity: '1' }, {}).isin, /контрольная/);
});
test('round trips the draft and regenerates row identities', () => {
  let raw;
  const storage = { getItem: () => raw, setItem: (_, value) => { raw = value; } };
  const draft = { name: 'Черновик', rows: [{ id: 'old', isin: trade.isin, quantity: '-5' }] };
  assert.equal(drafts.writeDraft(draft, storage), true);
  const loaded = drafts.readDraft(storage);
  assert.equal(loaded.name, draft.name);
  assert.equal(loaded.rows[0].quantity, '-5');
  assert.notEqual(loaded.rows[0].id, 'old');
  assert.equal(drafts.draftFingerprint(draft.name, draft.rows), drafts.draftFingerprint(loaded.name, loaded.rows));
});
test('handles corrupt drafts, blocked storage and invalid row data safely', () => {
  assert.equal(drafts.readDraft({ getItem: () => '{oops' }), null);
  assert.equal(drafts.readDraft({ getItem: () => JSON.stringify({ name: 'x', rows: [{ isin: null, quantity: 1 }] }) }), null);
  assert.equal(drafts.readDraft({ getItem: () => { throw new Error('denied'); } }), null);
  assert.equal(drafts.writeDraft({ name: '', rows: [] }, { setItem: () => { throw new Error('quota'); } }), false);
});
test('filters history by name, ISIN, issuer and inclusive Moscow dates', () => {
  assert.equal(history.filterHistory([result], 'порт', '', '').length, 1);
  assert.equal(history.filterHistory([result], 'rudemo000016', '', '').length, 1);
  assert.equal(history.filterHistory([result], 'эмитент', '', '').length, 1);
  assert.equal(history.filterHistory([result], '', '2026-12-08', '2026-12-08').length, 1);
  assert.equal(history.filterHistory([result], '', '', '2026-12-07').length, 0);
  assert.equal(history.filterHistory([result], 'нет совпадений', '', '').length, 0);
  assert.equal(history.filterHistory([{ ...result, calculated_at: undefined }], '', '2026-12-08', '').length, 0);
});
async function withFetch(fetcher, run) {
  const original = globalThis.fetch;
  globalThis.fetch = fetcher;
  try { return await run(); } finally { globalThis.fetch = original; }
}

test('login uses the real API client and normalizes email without altering password', async () => {
  const session = { user: { id: 'test-user', email: 'user@example.test', role: 'user' }, csrf_token: 'csrf-test' };
  await withFetch(async (url, options) => {
    assert.equal(url, '/api/auth/login');
    assert.equal(options.credentials, 'same-origin');
    assert.deepEqual(JSON.parse(options.body), { email: 'user@example.test', password: ' Test-pass ' });
    return new Response(JSON.stringify(session), { status: 200 });
  }, async () => assert.deepEqual(await auth.login(' User@Example.Test ', ' Test-pass '), session.user));
});

test('real session restore handles 401 and rejects malformed server data', async () => {
  await withFetch(async () => new Response(null, { status: 401 }), async () => {
    assert.equal(await auth.fetchCurrentUser(), null);
    await assert.rejects(auth.login('a@b.test', 'wrong'), { status: 401 });
  });
  await withFetch(async () => new Response('{}', { status: 200 }), async () => {
    await assert.rejects(auth.fetchCurrentUser(), /неполные/);
  });
  await withFetch(async () => new Response(null, { status: 503 }), async () => {
    await assert.rejects(auth.login('a@b.test', 'test'), { status: 503 });
  });
});

test('real logout sends CSRF, accepts an expired session and reports rejection', async () => {
  const session = { user: { id: 'test', email: 'user@example.test', role: 'user' }, csrf_token: 'csrf-test' };
  await withFetch(async () => new Response(JSON.stringify(session), { status: 200 }), () => auth.fetchCurrentUser());
  await withFetch(async (url, options) => {
    assert.equal(url, '/api/auth/logout');
    assert.equal(options.headers['X-CSRF-Token'], session.csrf_token);
    assert.equal(options.credentials, 'same-origin');
    return new Response(null, { status: 204 });
  }, () => auth.logout());
  await withFetch(async () => new Response(null, { status: 401 }), () => auth.logout());
  await withFetch(async () => new Response(null, { status: 403 }), async () => {
    await assert.rejects(auth.logout(), { status: 403 });
  });
});

test('results preserve repeated ISIN rows and identify details by original line', () => {
  const html = renderToStaticMarkup(createElement(ResultsCards, { result: { ...result, trades: [trade, { ...trade, quantity: -5, fair_value_rub: '-5124', dv01_rub: '2.15158041' }] } }));
  assert.ok(html.includes('Подробнее о сделке 1: ' + trade.isin));
  assert.ok(html.includes('Подробнее о сделке 2: ' + trade.isin));
  assert.ok(html.includes('Короткая'));
  assert.ok(html.includes('Результаты в RUB'));
  assert.ok(!html.includes('Демонстрационные данные'));
  assert.ok(!html.includes('Удалить строку'));
  assert.ok(!html.includes('type="text"'));
});
test('details show stored results and explain missing inputs instead of inventing values', () => {
  const html = renderToStaticMarkup(createElement(TradeDetails, { result, trade, index: 0, onClose: () => {} }));
  assert.ok(html.includes('4,303161'));
  assert.ok(html.includes('Подробные параметры не переданы'));
  assert.ok(!html.includes('4,2'));
  assert.ok(!html.includes('19,5'));
  const floating = renderToStaticMarkup(createElement(TradeDetails, { result, trade: { ...trade, coupon_type: 'floating' }, index: 0, onClose: () => {} }));
  assert.ok(floating.includes('число купонов в год'));
});

test('date input round trips calendar dates and rejects impossible or incomplete dates', () => {
  assert.equal(dates.dateValue(dates.parseDate('2026-12-08')), '2026-12-08');
  assert.equal(dates.displayDate('2026-12-08'), '08.12.2026');
  assert.equal(dates.parseTypedDate('29.02.2024'), '2024-02-29');
  assert.equal(dates.parseTypedDate('29.02.2026'), undefined);
  assert.equal(dates.parseTypedDate('31.04.2026'), undefined);
  assert.equal(dates.parseTypedDate('08.12'), undefined);
  assert.equal(dates.parseDate('2026-13-01'), undefined);
  assert.equal(dates.displayDate('bad'), '');
});
test('instrument names are readable without changing actual issue names', () => {
  assert.equal(instruments.instrumentName('DEMO fixed clean'), 'Фиксированный купон · чистая цена');
  assert.equal(instruments.instrumentName('Реальный выпуск 42'), 'Реальный выпуск 42');
});
test('screens use consistent presentation copy without prototype labels', () => {
  const noop = () => {};
  const html = [
    renderToStaticMarkup(createElement(NewSessionPage, { onCalculated: noop })),
    renderToStaticMarkup(createElement(HistoryPage, { calculations: [result], selectedId: result.calculation_id, onSelect: noop, loading: false, error: '', onRetry: noop, onRename: noop })),
    renderToStaticMarkup(createElement(LoginPage, { onLoggedIn: noop })),
    renderToStaticMarkup(createElement(AdminPage, { currentUserId: 'test-admin', onOwnPasswordChanged: noop })),
    renderToStaticMarkup(createElement(TradeDetails, { result, trade: { ...trade, issue_name: 'DEMO fixed clean' }, index: 0, onClose: noop })),
  ].join('');
  assert.ok(!/демо|\bdemo\b/i.test(html.replace(/<[^>]*>/g, '')));
  assert.ok(html.includes('Открыть календарь: С даты'));
  assert.ok(!html.includes('type="date"'));
});


test('saved MOEX details use the actual source and retained FX data', () => {
  const html = renderToStaticMarkup(createElement(TradeDetails, { result: { ...result, source: 'moex' }, trade: { ...trade, currency: 'CNY', fx_rate_rub: '10.1234', fx_source: 'CBR', fx_effective_date: '2026-12-09' }, index: 0, onClose: () => {} }));
  assert.ok(html.includes('10.1234'));
  assert.ok(html.includes('Банк России'));
  assert.ok(html.includes('2026-12-09'));
  assert.ok(!html.includes('Учебный набор данных'));
});

test('complete saved inputs display accrual, actual risks and exact substitution without warning', () => {
  const saved = { ...trade, currency: 'CNY', quote_kind: 'amount', quote_value: '999.365', price_type: 'dirty', nominal_per_bond: '1000', accrued_per_bond: '5.16', accrued_as_of_date: '2026-12-09', dirty_price_per_bond: '999.365', coupon_frequency: 12, duration_used: '0.25', convexity_used: '0.2646', fx_rate_rub: '12.4939' };
  const html = renderToStaticMarkup(createElement(TradeDetails, { result, trade: saved, index: 0, onClose: () => {} }));
  assert.ok(html.includes('Подстановка использованных значений'));
  assert.ok(html.includes('999.365'));
  assert.ok(html.includes('12.4939'));
  assert.ok(html.includes('0.2646'));
  assert.ok(html.includes('5,16'));
  assert.ok(html.includes('НКД уже включён'));
  assert.ok(!html.includes('Подробные параметры не переданы'));
  assert.ok(!html.includes('Часть исходных данных недоступна'));
});


test('converts result money using exact decimal division and only final display rounding', () => {
  assert.equal(compact(numbers.currencyMoney('12350.7', 'CNY', '12.3507')), '1000CNY');
  assert.equal(compact(numbers.currencyMoney('-12350.7', 'CNY', '12.3507')), '−1000CNY');
  assert.equal(compact(numbers.currencyMoney('9007199254740993.125', 'USD', '1')), '9007199254740993,13USD');
  assert.equal(numbers.currencyMoney('-0.015', 'USD', '3', 2), '−0,01 USD');
  assert.equal(numbers.currencyMoney('1', 'USD', '3', 6), '0,333333 USD');
  assert.equal(numbers.currencyMoney('100', 'USD', '0'), '—');
});
