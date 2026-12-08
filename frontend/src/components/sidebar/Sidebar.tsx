import { ChartIcon, DocumentIcon, UserIcon, SettingsIcon } from '../icons/Icons';
import type { DemoCalculationResult, Page } from '../../types/session';
import './Sidebar.css';
import { calculationTime } from '../../utils/numbers';

interface Props {
  adminMode?: boolean;
  accountEmail?: string;
  onLogout?: () => void;
  signingOut?: boolean;
  page: Page;
  calculations: DemoCalculationResult[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  loading: boolean;
  error: string;
}

export function Sidebar({ adminMode = false, page, calculations, selectedId, onSelect, loading, error, accountEmail, onLogout, signingOut }: Props) {
  return <aside className="sidebar" aria-label="Боковая панель">
    <a className="brand" href={adminMode ? '#adm_new' : '#new'} aria-label="TradeMetric — новая сессия"><ChartIcon /><span>TradeMetric</span></a>
    <nav className="main-nav" aria-label="Разделы приложения">
      <a className={`nav-link ${page === 'new' ? 'selected' : ''}`} href={adminMode ? '#adm_new' : '#new'} aria-current={page === 'new' ? 'page' : undefined}><DocumentIcon /><span>Расчеты</span></a>
    </nav>
    <section className="recent" aria-labelledby="recent-heading">
      <h2 id="recent-heading">Недавние сессии</h2>
      <ul className="session-list" aria-label="Недавние сессии" aria-busy={loading}>
        {calculations.map(item => <li key={item.calculation_id}>
          <a className={`recent-session ${page === 'history' && selectedId === item.calculation_id ? 'recent-session-selected' : ''}`}
            href={adminMode ? '#adm_history' : '#history'} onClick={() => onSelect(item.calculation_id)}
            aria-current={page === 'history' && selectedId === item.calculation_id ? 'true' : undefined}>
            <strong title={item.title}>{item.title || 'Новая сессия'}</strong>
            <time dateTime={item.calculated_at}>{item.calculated_at ? calculationTime(item.calculated_at) + ' МСК' : 'Сохранённый расчёт'}</time>
          </a>
        </li>)}
      </ul>
      {calculations.length === 0 && <p className="recent-status" role="status">{loading ? 'Загружаем сессии…' : error ? 'Не удалось загрузить сессии' : 'Сохранённых сессий пока нет'}</p>}
    </section>
    {adminMode && <a className="sidebar-admin-link" href="#admin"><span className="admin-nav-icon"><SettingsIcon /></span><span>Управление</span></a>}
    <div className="sidebar-account"><a className="profile" href="#login" aria-label={accountEmail ? `Аккаунт: ${accountEmail}` : 'Войти в аккаунт'}><span className="avatar"><UserIcon /></span><span title={accountEmail}>{accountEmail || 'Войти в аккаунт'}</span></a>{accountEmail && <button type="button" className="sidebar-logout" disabled={signingOut} onClick={onLogout}>{signingOut ? 'Выходим…' : 'Выйти'}</button>}</div>
  </aside>;
}
