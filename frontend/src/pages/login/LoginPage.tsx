import { login as authenticate } from '../../api/auth';
import type { CurrentUser } from '../../api/auth';
import { useState } from 'react';
import type { FormEvent } from 'react';
import './LoginPage.css';

export function LoginPage({ onLoggedIn }: { onLoggedIn: (user: CurrentUser) => void }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState({ login: '', password: '' });
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const login = form.elements.namedItem('username') as HTMLInputElement;
    const password = form.elements.namedItem('password') as HTMLInputElement;
    const email = login.value.trim();
    const next = { login: !email ? 'Введите email' : !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? 'Проверьте формат email' : '', password: password.value ? '' : 'Введите пароль' };
    setErrors(next); setMessage('');
    if (next.login || next.password) { (next.login ? login : password).focus(); return; }
    setBusy(true);
    try { const user = await authenticate(email.toLowerCase(), password.value); form.reset(); onLoggedIn(user); }
    catch (error) { setMessage(error instanceof TypeError || (error instanceof DOMException) ? 'Сервис входа недоступен. Проверьте соединение и попробуйте ещё раз.' : error instanceof Error ? error.message : 'Не удалось войти.'); }
    finally { setBusy(false); }
  }
  return <main className="login-page">
    <section className="login-introduction" aria-labelledby="product-name">
      <div className="login-brand"><h1 id="product-name">TradeMetric</h1><p>Модуль расчёта риск-метрик</p></div>
      <p className="login-description">Оценивайте стоимость и чувствительность портфеля облигаций к изменению процентных ставок.</p>
    </section>
    <section className="login-card" aria-labelledby="login-heading">
      <h2 id="login-heading">Вход в аккаунт</h2>
      <form onSubmit={submit} noValidate aria-busy={busy}>
        <div className="login-field"><label htmlFor="login">Email</label><input id="login" name="username" type="email" inputMode="email" autoComplete="username" placeholder="name@example.com" required disabled={busy} maxLength={254} aria-invalid={Boolean(errors.login)} aria-describedby={errors.login ? 'login-error' : undefined} onChange={() => { setMessage(''); setErrors(previous => ({ ...previous, login: '' })); }} />{errors.login && <p id="login-error" className="login-field-error" role="alert">{errors.login}</p>}</div>
        <div className="login-field"><label htmlFor="password">Пароль</label><input id="password" name="password" type="password" autoComplete="current-password" placeholder="Пароль" required disabled={busy} maxLength={128} aria-invalid={Boolean(errors.password)} aria-describedby={errors.password ? 'password-error' : undefined} onChange={() => { setMessage(''); setErrors(previous => ({ ...previous, password: '' })); }} />{errors.password && <p id="password-error" className="login-field-error" role="alert">{errors.password}</p>}</div>
        <button className="button button-primary" type="submit" disabled={busy}>{busy ? 'Входим…' : 'Войти'}</button>
        {message && <p className="status-error" role="alert">{message}</p>}
      </form>
      <a className="login-demo-link" href="#new">Перейти к расчётам</a>
      <p className="login-demo-note">Для входа используйте email и пароль своего аккаунта.</p>
    </section>
    <p className="login-summary">Регистрации в приложении нет. Для получения аккаунта обратитесь к администратору.</p>
  </main>;
}
