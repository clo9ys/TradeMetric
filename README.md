# TradeMetric

Веб-приложение для расчёта стоимости и DV01 нескольких позиций облигаций. Данные получаются адресно по ISIN из MOEX ISS, курсы — из Банка России. PostgreSQL хранит дневной кэш и историю с использованными снимками.

Стек: React/TypeScript/Vite, FastAPI, SQLAlchemy async, PostgreSQL 16, Alembic, httpx. Денежные вычисления выполняются на Python через `Decimal`. Итоги — в RUB; отрицательное количество означает шорт.

## Запуск в Docker

Нужен запущенный Docker Desktop. Из корня проекта:

```powershell
docker compose -f docker-compose.yml -f compose.deploy.yml up --build -d
```

Сайт: **http://127.0.0.1:8080/**. Существующий корневой `.env` используется автоматически. При первом развёртывании скопируйте `.env.example` в `.env` и задайте свои параметры PostgreSQL. Не перезаписывайте уже настроенный `.env`.

Миграции выполняются сервисом `migrate` перед запуском API. История сохраняется в томе `pgdata`. После первой сборки контейнеры можно запускать кнопкой Start группы проекта в Docker Desktop; после изменения кода повторите команду с `--build`.

Для создания пользователя:

```powershell
docker compose -f compose.deploy.yml exec backend python -m scripts.create_user your.name@example.com
```

Пароль вводится интерактивно. Публичной регистрации нет. Для роли администратора используйте параметр `--admin`.

```powershell
docker compose -f compose.deploy.yml ps -a
docker compose -f compose.deploy.yml logs --tail 100 backend
docker compose -f compose.deploy.yml stop
```

## Запуск для разработки

Нужны Python 3.12+, uv и Node.js 20.19+ или 22.12+. Из корня поднимите БД, затем запустите backend:

```powershell
docker compose up -d db
cd backend
uv sync --locked
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

В другом терминале из корня:

```powershell
cd frontend
npm ci
npm run dev
```

Сайт: http://127.0.0.1:5173/ ; API: http://127.0.0.1:8000/docs . Если зависимости уже установлены в корневую `.venv`, вместо `uv run` можно использовать `..\.venv\Scripts\python.exe -m` из `backend`.

## Источники и кэш

Основной режим — `BOND_DATA_SOURCE=moex`. CSV для него не требуется. Адаптер запрашивает точный ISIN, карточку и котировку; для fixed — риск-параметры калькулятора MOEX к погашению. Поддерживаются обычные fixed с известными купонами и floating при наличии согласованных данных. Неподдерживаемый инструмент, отсутствие цены или риска приводят к понятной ошибке. Параметры не синтезируются, автоматического fallback нет.

Свежесть определяется правилами приложения: источник, московский день получения, дата котировки и дата риска fixed. Допустимая дата рынка берётся из MOEX. Срок повторной проверки контекста вычисляет backend с учётом расписания. Кэш дневной; внутридневные изменения цены не вызывают автоматическую перезагрузку. Публичные данные MOEX могут запаздывать.

ЦБ загружается одним полным набором при первом запросе валют нового дня. Курсы сохраняются как `Value / Nominal` и повторно используются из БД. Более ранняя дата действия допустима, если её вернул ЦБ на запрос нужного дня. RUB = 1 создаётся локально. История ссылается на конкретные использованные снимки.

CSV-адаптер и Cbonds сохранены как дополнительные варианты. CSV требует собственного файла и явной настройки; готовых устаревших рыночных выгрузок в репозитории нет. Для Cbonds нужны доступ и учётные данные. Контракты описаны в [backend/README.md](backend/README.md).

## Проверки

При работающей PostgreSQL, из `backend`:

```powershell
uv run python -m scripts.run_tests
# Только unit, без БД:
uv run python -m scripts.run_tests --unit
```

Интеграционные тесты используют отдельные случайные схемы. MOEX и ЦБ в автоматических тестах подменяются записанными ответами. Датированные файлы в `backend/tests/fixtures` — тестовые данные, не рабочий кэш приложения.

Из `frontend`:

```powershell
npm test
npm run build
```

Браузерные проверки на запущенном сайте: `npm run test:e2e`. Задайте `TRADEMETRIC_TEST_EMAIL` и `TRADEMETRIC_TEST_PASSWORD` либо `TRADEMETRIC_TEST_ACCOUNT_FILE` — путь к приватному JSON с email/password вне Git. Тесты сохраняют расчёты отдельного аккаунта. `TRADEMETRIC_URL` меняет адрес сайта, по умолчанию используется `http://127.0.0.1:8080` и установленный Chrome.

Проверка реальных источников и повторного использования кэша:

```powershell
docker compose -f compose.deploy.yml exec backend python -m scripts.check_live_moex --email your.name@example.com
```

Команда создаёт два расчёта и проверяет отсутствие внешних запросов при повторе. Можно передать свой ISIN через `--isin ISIN`. Результат зависит от доступности источников и пригодных данных на день запуска.

## Просмотр БД

```powershell
docker compose -f compose.deploy.yml exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

В psql: `\dt` — таблицы, `\x auto` — формат вывода, `\q` — выход.

[Путь данных, свежесть и связи таблиц](docs/data-flow.md) · [Backend и CSV-контракт](backend/README.md) · [Frontend](frontend/README.md)
