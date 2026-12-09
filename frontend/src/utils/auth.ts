export interface AuthSession { user: { id: string; email: string }; csrf_token: string }
type Fetcher = typeof fetch;

async function sessionBody(response: Response): Promise<AuthSession> {
  const data = await response.json();
  if (!data?.user || typeof data.user.id !== 'string' || typeof data.user.email !== 'string' || typeof data.csrf_token !== 'string') throw new Error('Сервис вернул неполные данные аккаунта. Попробуйте ещё раз.');
  return data;
}
export async function restoreSession(fetcher: Fetcher = fetch): Promise<AuthSession | null> {
  const response = await fetcher('/api/auth/me', { credentials: 'same-origin', signal: AbortSignal.timeout(10000) });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error('Не удалось проверить вход. Попробуйте ещё раз.');
  return sessionBody(response);
}
export async function loginSession(email: string, password: string, fetcher: Fetcher = fetch): Promise<AuthSession> {
  const response = await fetcher('/api/auth/login', {
    method: 'POST', credentials: 'same-origin', signal: AbortSignal.timeout(10000),
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
  });
  if (response.status === 401) throw new Error('Неверный email или пароль. Проверьте данные и попробуйте ещё раз.');
  if (response.status === 422) throw new Error('Проверьте email и пароль.');
  if (!response.ok) throw new Error('Сервис входа временно недоступен. Попробуйте позже.');
  return sessionBody(response);
}
export async function logoutSession(session: AuthSession, fetcher: Fetcher = fetch): Promise<void> {
  const response = await fetcher('/api/auth/logout', {
    method: 'POST', credentials: 'same-origin', signal: AbortSignal.timeout(10000), headers: { 'X-CSRF-Token': session.csrf_token },
  });
  if (response.ok || response.status === 401) return;
  if (response.status === 403) throw new Error('Не удалось подтвердить выход. Обновите страницу и попробуйте ещё раз.');
  throw new Error('Не удалось выйти из аккаунта. Попробуйте ещё раз.');
}
