import { useEffect, useState } from 'react';
import { WorkspaceLayout } from '../layouts/WorkspaceLayout';
import { LoginPage } from '../pages/login/LoginPage';
import { NewSessionPage } from '../pages/new-session/NewSessionPage';
import { HistoryPage } from '../pages/history/HistoryPage';
import { AdminPage } from '../pages/admin/AdminPage';
import { DEFAULT_SESSION_NAME, normalizeSessionName, readSessionNames, writeSessionNames } from '../utils/sessionNames';
import { logoutSession, restoreSession } from '../utils/auth';
import type { AuthSession } from '../utils/auth';
import type { DemoCalculationResult, Page } from '../types/session';

function currentPage(): Page {
  if (location.hash === '#adm_new') return 'adm_new';
  if (location.hash === '#adm_history') return 'adm_history';
  if (location.hash === '#admin') return 'admin';
  if (location.hash === '#login') return 'login';
  if (location.hash === '#history') return 'history';
  return 'new';
}

export function App() {
  const [page, setPage] = useState<Page>(currentPage);
  const [authSession, setAuthSession] = useState<AuthSession | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [authError, setAuthError] = useState('');
  const [authRevision, setAuthRevision] = useState(0);
  const [signingOut, setSigningOut] = useState(false);
  useEffect(() => {
    let active = true;
    setAuthChecking(true); setAuthError('');
    restoreSession().then(session => { if (active) setAuthSession(session); })
      .catch(() => { if (active) setAuthError('Не удалось проверить вход. Попробуйте ещё раз на странице аккаунта.'); })
      .finally(() => { if (active) setAuthChecking(false); });
    return () => { active = false; };
  }, [authRevision]);
  async function signOut() {
    if (!authSession || signingOut) return;
    setSigningOut(true); setAuthError('');
    try { await logoutSession(authSession); setAuthSession(null); location.hash = '#login'; }
    catch (error) { setAuthError(error instanceof Error ? error.message : 'Не удалось выйти. Попробуйте ещё раз.'); }
    finally { setSigningOut(false); }
  }

  const [calculations, setCalculations] = useState<DemoCalculationResult[]>([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [selectedHistoryId, setSelectedHistoryId] = useState<string | null>(null);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [historySelectionRevision, setHistorySelectionRevision] = useState(0);
  const adminMode = page === 'adm_new' || page === 'adm_history';
  const workspacePage = page === 'adm_new' ? 'new' : page === 'adm_history' ? 'history' : page;
  const historyActive = workspacePage === 'history';
  const [sessionNames, setSessionNames] = useState(readSessionNames);
  const [nameStorageError, setNameStorageError] = useState('');
  const namedCalculations = calculations.map(item => ({ ...item, title: sessionNames[item.calculation_id] ?? item.title ?? DEFAULT_SESSION_NAME }));

  function saveSessionName(id: string, name: string) {
    const next = { ...sessionNames, [id]: normalizeSessionName(name) };
    setSessionNames(next);
    setNameStorageError(writeSessionNames(next) ? '' : 'Название изменено, но браузер не разрешил его сохранить. После перезагрузки оно сбросится.');
  }


  useEffect(() => {
    const controller = new AbortController();
    setHistoryLoading(true);
    setHistoryError('');
    fetch('/api/demo/history', { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Не удалось загрузить историю. Попробуйте обновить страницу позже.');
        return response.json() as Promise<{ calculations: DemoCalculationResult[] }>;
      })
      .then(data => {
        if (controller.signal.aborted) return;
        setCalculations(data.calculations);
        setSelectedHistoryId(previous => data.calculations.some(item => item.calculation_id === previous)
          ? previous : data.calculations[0]?.calculation_id ?? null);
        setHistoryError('');
      })
      .catch(reason => {
        if (!controller.signal.aborted) setHistoryError(reason instanceof Error ? reason.message : 'Не удалось загрузить историю.');
      })
      .finally(() => { if (!controller.signal.aborted) setHistoryLoading(false); });
    return () => controller.abort();
  }, [historyActive, historyRevision]);

  useEffect(() => {
    const onHashChange = () => setPage(currentPage());
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  useEffect(() => {
    const titles = { login: 'Вход', new: 'Новая сессия', history: 'История', admin: 'Пользователи', adm_new: 'Новая сессия', adm_history: 'История' };
    document.title = `TradeMetric — ${titles[page]}`;
  }, [page]);

  // Сохраняем черновик при переключении вкладок до перезагрузки страницы.
  return <>
    {page === 'login' && <LoginPage session={authSession} checking={authChecking} onLogin={session => { setAuthSession(session); setAuthError(''); }} onLogout={signOut} signingOut={signingOut} authError={authError} onRetry={() => setAuthRevision(value => value + 1)} />}
    {page === 'admin' && <main className="admin-workspace"><header className="admin-workspace-header"><a className="admin-back" href="#adm_new">Вернуться к расчётам</a><span>Администрирование</span></header><AdminPage /></main>}
    <div hidden={page === 'login' || page === 'admin'}>
      <WorkspaceLayout adminMode={adminMode} page={workspacePage} accountEmail={authSession?.user.email} onLogout={signOut} signingOut={signingOut} calculations={namedCalculations} selectedHistoryId={selectedHistoryId} onHistorySelect={id => { setSelectedHistoryId(id); setHistorySelectionRevision(value => value + 1); }} historyLoading={historyLoading} historyError={historyError}>
        {authError && <p className="status-error" role="status">{authError} <a href="#login">Открыть аккаунт</a></p>}
        {authSession && <p className="workspace-demo-note">Выполнен вход: {authSession.user.email}. История использует общий набор расчётов.</p>}
        {nameStorageError && <p className="status-error" role="alert">{nameStorageError}</p>}
        <div hidden={workspacePage !== 'new'}><NewSessionPage onCalculated={(id, name) => { saveSessionName(id, name); setHistoryRevision(value => value + 1); }} /></div>
        <div hidden={workspacePage !== 'history'}><HistoryPage selectionRevision={historySelectionRevision} calculations={namedCalculations} selectedId={selectedHistoryId} onSelect={setSelectedHistoryId} loading={historyLoading} error={historyError} onRename={saveSessionName} onRetry={() => setHistoryRevision(value => value + 1)} /></div>
      </WorkspaceLayout>
    </div>
  </>;
}
