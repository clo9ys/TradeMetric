import type { ReactNode } from 'react';
import { Sidebar } from '../components/sidebar/Sidebar';
import { WorkspaceHeader } from '../components/workspace-header/WorkspaceHeader';
import type { DemoCalculationResult, Page } from '../types/session';
import './WorkspaceLayout.css';

interface Props { adminMode?: boolean; children: ReactNode; page: Page;
  accountEmail?: string; onLogout?: () => void; signingOut?: boolean;
  calculations: DemoCalculationResult[]; selectedHistoryId: string | null;
  onHistorySelect: (id: string) => void; historyLoading: boolean; historyError: string;
}
export function WorkspaceLayout({ adminMode = false, children, calculations, selectedHistoryId, onHistorySelect, historyLoading, historyError, accountEmail, onLogout, signingOut, ...headerProps }: Props) {
  return <div className="app-shell"><Sidebar accountEmail={accountEmail} onLogout={onLogout} signingOut={signingOut} adminMode={adminMode} page={headerProps.page} calculations={calculations} selectedId={selectedHistoryId} onSelect={onHistorySelect} loading={historyLoading} error={historyError} /><main className="workspace"><WorkspaceHeader adminMode={adminMode} {...headerProps} /><div className="workspace-content">{children}</div></main></div>;
}
