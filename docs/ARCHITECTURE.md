# UserHunt — анализ, ограничения и архитектура

> Этап 1–2 из плана: анализ технических возможностей, ограничения, стек, структура файлов,
> схема БД, API и фоновые задачи. Этап 3 (интерфейс) — в `frontend/`.
> Этапы 4–5 (backend, деплой) реализованы; запуск описан в README.

---

## 1. Что реально можно проверить и как

### 1.1. Обычные username (Telegram MTProto)

Bot API **не умеет** проверять, свободен ли username: `getChat("@name")` находит только
публичные каналы/группы/ботов и не различает «свободен» и «занят пользователем со скрытым
профилем». Поэтому проверка делается через **MTProto от имени обычного (user) аккаунта**
(служебные аккаунты проекта, библиотека Telethon).

| Метод MTProto | Что даёт | Ответ / ошибки |
|---|---|---|
| `account.checkUsername(username)` | Может ли **текущий аккаунт** занять этот username | `true` — свободен; `false` / `USERNAME_OCCUPIED` — занят; `USERNAME_INVALID` — недопустим (синтаксис, зарезервирован, запрещён); `USERNAME_PURCHASE_AVAILABLE` — коллекционный, продаётся на Fragment |
| `contacts.resolveUsername(username)` | Кому принадлежит занятый username (user/channel/bot) | `USERNAME_NOT_OCCUPIED` — никому не принадлежит; `USERNAME_INVALID` |

Метод `account.checkUsername` для ботов недоступен (`BOT_METHOD_INVALID`), поэтому нужен
пул пользовательских сессий. Оба метода жёстко лимитированы: при превышении сервер
возвращает `FLOOD_WAIT_X` (ждать X секунд, бывает от секунд до часов). Публичных цифр
лимитов Telegram не публикует — их нужно настраивать опытным путём (см. §3).

**Важно про честность статусов.** `checkUsername == true` означает «Telegram сейчас
разрешает занять этот username». Это не гарантия: между проверкой и попыткой занять
его могут забрать. В интерфейсе статус называется «Свободен (по данным Telegram на
<время проверки>)». Мы никогда не выдаём статус без реального ответа Telegram/Fragment —
при сбое статус = `error`, а не угадывание.

### 1.2. Правила синтаксиса (проверяются локально, без запроса)

* символы `a–z`, `0–9`, `_`; регистр не важен;
* начинается с буквы, не заканчивается `_`, без двойного `__`;
* обычный username: 5–32 символа;
* 4 символа и короче — только коллекционные (Fragment), MTProto для них не вызываем.

Невалидные кандидаты отбрасываются генератором **до** проверки и не тратят запросы.

### 1.3. Коллекционные username (Fragment)

У Fragment нет публичного документированного API. Реальные варианты:

1. HTML-страница `https://fragment.com/username/<name>` — содержит статус лота
   (`Available` / `On auction` / `For sale` / `Sold` / `Taken` / `Unavailable`),
   текущую ставку или цену в TON, дату окончания аукциона, владельца.
2. Внутренний JSON-эндпоинт сайта `fragment.com/api?hash=…` (hash берётся со страницы) —
   используется самим сайтом, может меняться без предупреждения.

Решение: парсер HTML-страницы с несколькими независимыми признаками статуса, строгим
таймаутом, кэшем 10 мин и ретраями с экспоненциальной задержкой. Если разметка изменилась
и статус не распознан — возвращается `fragment_unknown` + алерт в админ-панель, а не
выдуманный статус. Цена — в TON (как на Fragment); пересчёт в USD делается только если
задан источник курса (опционально).

> **Что и как проверено.** Сайты `fragment.com` и `core.telegram.org` из среды разработки были
> недоступны, поэтому сигнатуры сверены с TL-схемой и списком ошибок, встроенными в Telethon 1.46:
> `account.checkUsername → Bool`, `USERNAME_OCCUPIED`, `USERNAME_INVALID`,
> `USERNAME_PURCHASE_AVAILABLE`, `FLOOD_WAIT_X`. Алгоритм initData сверен с
> `aiogram.utils.web_app.check_webapp_signature`; это покрыто тестом. Разметка Fragment
> проверяется на вашем сервере командой `python -m app.cli selftest`, а в админке видно,
> распознаёт ли парсер страницы.

### 1.4. Итоговая модель статусов

| Код | Источник | Значение для пользователя |
|---|---|---|
| `free` | MTProto `checkUsername = true` | Свободен, можно занять в настройках Telegram |
| `taken` | `USERNAME_OCCUPIED` / `false` | Занят |
| `invalid` | локальная проверка / `USERNAME_INVALID` | Недопустим или зарезервирован Telegram |
| `fragment_available` | `USERNAME_PURCHASE_AVAILABLE` + Fragment «Available/On auction/For sale» | Коллекционный, можно купить на Fragment (цена, если есть) |
| `fragment_sold` | Fragment «Sold» / «Taken» | Коллекционный, уже куплен |
| `fragment_unknown` | Fragment не ответил/не распознан | Коллекционный, статус на Fragment не получен |
| `error` | сбой проверки | Проверка не удалась, запрос не списан (см. §4) |

### 1.5. Telegram Mini App API

* **Авторизация**: фронтенд отправляет `Telegram.WebApp.initData` в заголовке
  `Authorization: tma <initData>`. Сервер проверяет подпись:
  `secret_key = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)`,
  `hash = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))`, где
  `data_check_string` — все поля кроме `hash`, отсортированные по ключу, `key=value`
  через `\n`. Плюс проверка свежести `auth_date` (по умолчанию ≤ 24 ч).
  Никаких логинов/паролей; пользователь создаётся при первом входе.
* **Реферальная ссылка**: `https://t.me/UserHuntApp?startapp=ref_<code>` →
  `initData.start_param`.
* **Уведомления**: бот пишет пользователю в личку. Чтобы бот мог писать, Mini App вызывает
  `WebApp.requestWriteAccess()` при включении мониторинга.
* **Поделиться карточкой**: сервер рендерит PNG-карточку (Pillow), бот вызывает
  `savePreparedInlineMessage` (Bot API 8.0+), фронт открывает `WebApp.shareMessage(id)`.
  Запасной вариант — `WebApp.shareToStory(imageUrl)` и ссылка `t.me/share/url`.
* UI-интеграция: `BackButton`, `HapticFeedback`, `MainButton` не используем (свои кнопки),
  `setHeaderColor('#FFFFFF')`, принудительно светлая тема.

### 1.6. Telegram Stars

* Счёт: Bot API `createInvoiceLink(currency="XTR", prices=[{label, amount}])`,
  `provider_token` пустой. Фронт открывает `WebApp.openInvoice(link)`.
* Сервер отвечает на `pre_checkout_query` (≤10 с) — проверяет, что заказ существует,
  не оплачен, цена совпадает с текущей и пользователь не заблокирован.
* **Начисление — только по `successful_payment`** (webhook бота), идемпотентно по
  `telegram_payment_charge_id` (уникальный индекс). Статус `paid` из `openInvoice` на
  фронте используется лишь для обновления экрана, не как факт оплаты.
* Возврат: `refundStarPayment` из админ-панели (с обратным списанием невыданного).

---

## 2. Бизнес-логика

### 2.1. Запросы (кредиты)

* Новому пользователю — **3 бесплатных запроса**.
* 1 автоматический поиск = 1 запрос; 1 ручная проверка = 1 запрос.
* Автоматический поиск = одна задача, которая генерирует кандидатов по фильтрам и
  проверяет их, пока не найдёт `target` свободных (по умолчанию 5) или не исчерпает лимит
  проверок на задачу (`SEARCH_MAX_CHECKS`, по умолчанию 150). Цифры настраиваются в админке.
* Пакеты: 10 = 50⭐, 25 = 100⭐, 50 = 175⭐, 100 = 300⭐, 250 = 650⭐ (цены хранятся в БД,
  меняются в админке).
* Все изменения баланса — через таблицу `ledger` (двойная запись: причина, ссылка на
  поиск/платёж/реферала). Баланс = кэш суммы, меняется в одной транзакции с записью.

### 2.2. Слоты мониторинга

* 1-й слот бесплатный, 2-й — 50⭐, 3-й — 75⭐, 4-й и далее — 100⭐. Купленные слоты вечные.
* Цена следующего слота считается на сервере по числу уже купленных
  (`slot_prices` в настройках), фронт её только показывает.
* Один слот = один отслеживаемый username. Проверка каждые 5 минут.
* Уведомление в Telegram — только при **смене** статуса (`taken → free`, `free → taken`,
  `fragment_available → fragment_sold`, изменение цены Fragment). Ошибки проверки
  статусом не считаются и уведомлений не порождают.

### 2.3. Рефералы

* +3 запроса пригласившему, когда приглашённый впервые открыл приложение по ссылке
  (новый пользователь, не сам себя, один раз).
* +5 запросов пригласившему после **первой** успешной покупки приглашённого.
* Оба начисления идемпотентны (уникальные ключи в `ledger`).

### 2.4. Rare Score (1–100)

Детерминированная формула, считается на сервере, одинаково для всех:

| Фактор | Влияние |
|---|---|
| Длина | 4 → +45, 5 → +38, 6 → +28, 7 → +18, 8 → +10, далее убывает до 0 |
| Словарное слово (EN/RU-транслит, встроенный словарь) | +25 целиком, +12 если состоит из двух слов |
| Только буквы | +8; цифры в конце −4; цифры в середине −10 |
| `_` | −8 за каждое |
| Повторы (`aaaaa`, `abab`) / палиндром | +6…+15 |
| Произносимость (чередование гласных/согласных) | до +10 |
| Только цифры после первой буквы (`a12345`) | 0, не штраф |

Результат обрезается в [1, 100]. Формула и словарь — в `backend/app/services/rarescore.py`,
покрываются тестами.

### 2.5. Устойчивость поиска («продолжить с места остановки без повторного списания»)

1. `POST /search` в одной транзакции: списывает 1 запрос, создаёт `search_job`
   (`status=queued`, `cursor=0`, `seed`), запись в `ledger`. Повторный POST с тем же
   `Idempotency-Key` возвращает тот же job и не списывает повторно.
2. Генератор детерминирован (`seed` + фильтры) → кандидат №N всегда один и тот же.
3. Воркер после каждого кандидата сохраняет результат и `cursor` (одна транзакция).
4. При падении воркера/FloodWait/рестарте job остаётся `running` с `heartbeat_at`;
   планировщик возвращает зависшие задачи (`heartbeat_at` старше 2 мин) в очередь,
   и воркер продолжает с `cursor`. Списание не повторяется — оно было только при создании.
5. Если задачу невозможно завершить по нашей вине (нет живых MTProto-сессий > 6 ч) —
   задача `failed` и автоматический возврат запроса (`ledger: refund`).
6. Остановка пользователем — `cancelled`, найденное сохраняется, запрос не возвращается
   (проверки уже выполнены).
7. Ручная проверка: списание + проверка в одной операции; при `error` запрос
   возвращается автоматически.

---

## 3. FloodWait и пул сессий

* Пул из N user-сессий Telethon (StringSession хранится зашифрованной в БД, ключ
  `SESSION_ENCRYPTION_KEY` — только в env сервера).
* Для каждой сессии — токен-бакет в Redis: минимальный интервал между вызовами
  (по умолчанию 4 с) и дневной лимит (по умолчанию 400 проверок).
* `FloodWaitError(seconds)` → сессия помечается `cooldown_until = now + seconds + 5%`,
  кандидат возвращается в начало очереди и берётся другой сессией.
* `AuthKeyUnregistered`/`UserDeactivated` → сессия `dead`, алерт в админку.
* Приоритет очереди: ручные проверки > мониторинг > автопоиск.
* Ёмкость пула видна в админке (проверок/час доступно сейчас). Если мониторинг не
  успевает в 5-минутный цикл, админка показывает задержку и рекомендует добавить сессии.
* Кэш результата проверки — 60 с (повторная проверка того же username в течение минуты
  разными пользователями не идёт в Telegram, но запрос пользователю списывается,
  т.к. он получает актуальный результат).

### 3.1. Search Engine 2.0

* **Честная очередь.** Все вызовы аккаунтов идут через одну очередь пула (`session_pool.py`).
  Ручные проверки — строго первыми. Мониторинг и поиски делят аккаунты взвешенно
  (weighted fair queuing): каждый поиск — свой поток, поиск пользователя, который хоть раз
  покупал звёзды, весит 2, весь мониторинг вместе — 2. Ожидающий поиск не держит ни
  соединения с БД, ни аккаунта, поэтому одновременно может идти до 500 поисков.
* **Дневной лимит растянут на сутки.** Аккаунт тратит не больше `SESSION_BURST` (100) проверок
  подряд, дальше лимит пополняется со скоростью `cap/24 ч`. Интервал и дневной лимит не
  превышаются никогда.
* **Подстройка темпа.** После FloodWait интервал аккаунта ×1,5 (до 60 с), через 30 спокойных
  минут медленно возвращается к минимуму. Три FloodWait за час — отдых минимум 30 минут.
* **Блоки и ранжирование.** Поиск берёт из детерминированного потока блок из 48 имён, бесплатно
  отбрасывает известные занятыми (общая база, 30 дней) и найденные другими за последние сутки
  (мягкая бронь), остальное сортирует по модели (наивный Байес по буквам, парам букв, длине,
  форме; плюс редкость) и проверяет лучшие первыми. Какие имена блока уже обработаны — в
  `search_jobs.done_mask`, поэтому пауза и продолжение ничего не проверяют дважды.
* **Стратегии.** Для авто-поиска буквами вес «читаемые / случайные / мутации недавно свободных
  имён» выбирается Thompson sampling с долей разведки 20 %, фиксируется в задаче.
* **Индекс Fragment.** Раз в `FRAGMENT_INDEX_MINUTES` (30) чекер читает публичные страницы
  списков Fragment (продажа / аукцион, ~500 лотов на страницу) в `fragment_lots`. Поиск по
  коллекционным именам замораживает подходящие лоты в задаче и проверяет их первыми только
  через Fragment (страница лота), без аккаунтов.
* **Мониторинг.** Имя, которое аккаунт подтвердил занятым в последние 6 часов и чья страница
  t.me всё ещё показывает профиль, не тратит вызов аккаунта.
* **Метрики.** Счётчики по источникам ответа, пропускам, FloodWait и находкам — в Redis по
  минутам (26 ч), в админке за час и за сутки, плюс состояние каждого аккаунта и очередь.
  По ним же считается оценка оставшегося времени поиска (`eta_seconds`, верхняя граница).

---

### 3.2. Больше вариантов, запас свободных имён, проверка лимитов

- **Генератор v2** (`filters['gen']=2`, только для новых поисков; старые поиски продолжаются тем же потоком имён):
  141 дополнительная тема и 1279 слов (`data/themes_extra.json`), 307 русских слов латиницей (`data/words_ru.txt`),
  234 имени (`data/names.txt`), слоговые и «брендовые» имена (стратегия `brand` в бандите), в «По смыслу» —
  сочетания слова с приставками, окончаниями и слогами. Ёмкость темы выросла примерно с 400–840 до 1700–3500 вариантов.
- **Запас свободных имён** (`services/stock.py`, `warm_loop` в воркере). Когда у аккаунта полный «запас» темпа или
  дневной лимит использован меньше чем наполовину, воркер с самым низким приоритетом (`PRIORITY_WARM`) проверяет имена
  под фильтры недавних поисков. Свободные остаются в `usernames` со статусом `free`. Новый поиск берёт до `target`
  свежих (≤ `WARM_FRESH_HOURS`) подходящих имён и проверяет их первыми — одна проверка на находку.
  Поиски, мониторинг и ручные проверки всегда идут раньше. `WARM_TARGET=0` отключает.
- **Проверка лимитов** (`services/probe.py`). На `PROBE_SESSIONS` самых новых аккаунтах раз в `PROBE_STEP_MINUTES`
  интервал уменьшается на 0,25 с (не ниже `PROBE_MIN_INTERVAL`), а дневной лимит растёт на 50 (не выше `PROBE_MAX_CAP`),
  только если шаг реально использован. При FloodWait значения откатываются на шаг назад, точка записывается,
  проба замирает на 6 часов. После 72 часов без FloodWait админка предлагает эти числа для всех аккаунтов.
  Остальные аккаунты не меняются. `PROBE_SESSIONS=0` отключает.

## 4. Стек

| Слой | Технология | Почему |
|---|---|---|
| Frontend | React 19 + TypeScript + Vite, React Router (hash), TanStack Query | Лёгкий бандл, быстрая загрузка внутри Telegram, кэш/ретраи запросов |
| Стили | Собственный CSS (токены, без UI-кита) | Полный контроль над стилем Gram Blue + Light Premium |
| Telegram SDK | официальный `telegram-web-app.js` + типизированная обёртка | Без лишних зависимостей |
| Backend API | Python 3.12, FastAPI, Pydantic v2 | Асинхронность, валидация, OpenAPI |
| ORM / миграции | SQLAlchemy 2 (async) + asyncpg, Alembic | Транзакции, блокировки `SELECT … FOR UPDATE` для баланса |
| БД | PostgreSQL 16 | |
| Очереди / фон | Redis 7 + **arq** (воркеры) + планировщик arq cron | Простые async-задачи, ретраи, cron каждые 5 мин |
| MTProto | Telethon | Зрелая библиотека, `FloodWaitError` из коробки |
| Бот | aiogram 3 (webhook внутри FastAPI) | Платежи Stars, уведомления, `/start` |
| Fragment | httpx + selectolax | Быстрый HTML-парсинг |
| Карточки | Pillow | PNG для «Поделиться» |
| Деплой | Docker Compose: `caddy` (HTTPS), `api`, `worker`, `scheduler`, `postgres`, `redis` | Один сервер, автоматический TLS |

---

## 5. Структура проекта

```
UserHuntApp/
├── docs/ARCHITECTURE.md          ← этот документ
├── frontend/                     ← Mini App (этап 3)
│   ├── index.html
│   ├── src/
│   │   ├── main.tsx, App.tsx     маршруты, провайдеры
│   │   ├── api/                  client.ts (fetch + initData), types.ts, hooks.ts
│   │   ├── lib/                  telegram.ts (WebApp-обёртка), format.ts
│   │   ├── i18n/                 ru.ts, en.ts, index.tsx
│   │   ├── components/           TabBar, UsernameCard, StatusBadge, RareScore, Sheet, …
│   │   ├── pages/                Home, Search, Monitor, Shop, Profile, Username,
│   │   │                         History, Favorites, Referrals, SearchJob
│   │   └── pages/admin/          Dashboard, Users, Payments, Prices, Searches,
│   │                             Monitoring, Sessions
│   └── styles/                   tokens.css, app.css
├── backend/                      ← этап 4
│   ├── app/
│   │   ├── main.py               FastAPI + webhook бота
│   │   ├── workers/checker.py    процесс-чекер: владеет MTProto-сессиями (ручные проверки,
│   │   │                         поиски, мониторинг, обслуживание очереди)
│   │   ├── config.py             pydantic-settings, все секреты из env
│   │   ├── db/                   models.py, session.py
│   │   ├── auth/                 init_data.py (проверка подписи), deps.py
│   │   ├── api/                  me, search, check, usernames, monitor, shop,
│   │   │                         payments, referrals, share, admin
│   │   ├── services/             billing.py (ledger), rarescore.py, generator.py,
│   │   │                         checker.py (MTProto+Fragment), fragment.py,
│   │   │                         session_pool.py, notifier.py, card.py
│   │   ├── bot/                  handlers.py (start, pre_checkout, successful_payment)
│   │   └── cli.py                add-session, selftest, make-admin
│   ├── alembic/
│   └── tests/
├── deploy/                       docker-compose.yml, Caddyfile, .env.example
└── README.md                     пошаговый запуск
```

---

## 6. Схема БД (основное)

```
users(id PK = telegram_id, username, first_name, language, photo_url,
      balance INT ≥ 0, monitor_slots INT DEFAULT 1, referral_code UNIQUE,
      referred_by FK users NULL, is_admin, is_blocked, block_reason,
      can_notify BOOL, created_at, last_seen_at)

ledger(id, user_id FK, delta INT, reason ENUM(signup_bonus, purchase, search, check,
       refund, referral_join, referral_purchase, admin_adjust),
       ref_type, ref_id, idempotency_key UNIQUE, created_at)

products(id, kind ENUM(requests, slot), quantity, price_stars, active, sort)
settings(key PK, value JSONB)  -- slot_prices, search limits, free_requests …

orders(id UUID, user_id, kind, product_id NULL, quantity, price_stars,
       status ENUM(created, paid, refunded, expired), invoice_link,
       telegram_payment_charge_id UNIQUE NULL, created_at, paid_at)

search_jobs(id UUID, user_id, mode ENUM(auto, generator), filters JSONB, seed BIGINT,
            status ENUM(queued, running, done, cancelled, failed),
            cursor INT, checked INT, found INT, target INT, max_checks INT,
            error TEXT, heartbeat_at, created_at, finished_at, idempotency_key UNIQUE)

checks(id, username, status, source ENUM(mtproto, fragment, local),
       fragment_status, fragment_price_ton NUMERIC, fragment_url,
       rare_score, checked_at, error_code)   -- история всех проверок
search_results(job_id FK, position, username, check_id FK, PRIMARY KEY(job_id, position))

usernames(username PK, last_status, last_check_id, rare_score, updated_at) -- последнее известное
favorites(user_id, username, created_at, PK(user_id, username))
monitors(id, user_id, username, last_status, last_checked_at, next_check_at,
         active, created_at, UNIQUE(user_id, username))
monitor_events(id, monitor_id, old_status, new_status, notified_at)

mtproto_sessions(id, phone_masked, session_enc BYTEA, status ENUM(active, cooldown, dead),
                 cooldown_until, checks_today, last_used_at, last_error)
```

---

## 7. API (REST, префикс `/api`, авторизация `Authorization: tma <initData>`)

| Метод | Путь | Описание |
|---|---|---|
| GET | `/me` | профиль, баланс, слоты, язык, флаги (`is_admin`) |
| PATCH | `/me` | язык |
| POST | `/check` | ручная проверка `{username}` → результат (−1 запрос) |
| POST | `/search` | автопоиск/генератор `{mode, filters, target}` → job (−1 запрос) |
| GET | `/search/{id}` | прогресс + найденные |
| POST | `/search/{id}/stop` | остановка |
| GET | `/search` | история поисков (пагинация) |
| GET | `/usernames/{name}` | карточка: последний статус, Rare Score, цена Fragment, время |
| GET | `/rarescore/{name}` | Rare Score без проверки (бесплатно, локально) |
| GET/POST/DELETE | `/favorites` | избранное |
| GET/POST/DELETE | `/monitors` | мониторинг (POST принимает список username) |
| GET | `/shop` | пакеты запросов, цена следующего слота |
| POST | `/orders` | создать счёт Stars → `invoice_link` |
| GET | `/orders` | история покупок |
| GET | `/referrals` | ссылка, приглашённые, начисления |
| POST | `/share/{name}` | prepared inline message id для `shareMessage` |
| GET | `/admin/stats` и др. | статистика, пользователи, платежи, балансы, цены, поиски, мониторинг, блокировка, MTProto-сессии |
| POST | `/telegram/webhook` | webhook бота (секрет в `X-Telegram-Bot-Api-Secret-Token`) |

Ошибки — единый формат `{ "error": { "code": "INSUFFICIENT_BALANCE", "message": "…" } }`.
Коды: `UNAUTHORIZED`, `BLOCKED`, `INSUFFICIENT_BALANCE`, `NO_FREE_SLOTS`,
`INVALID_USERNAME`, `RATE_LIMITED`, `CHECKER_UNAVAILABLE`, `NOT_FOUND`, `VALIDATION`.

---

## 8. Безопасность

* Все секреты (`BOT_TOKEN`, строки сессий, ключ шифрования, пароль БД) — только в env
  сервера. Фронтенд — статический, без ключей.
* initData проверяется на каждом запросе; `auth_date` старше 24 ч → 401.
* Админ-эндпоинты — только `is_admin` (выдаётся CLI-командой, ID из `ADMIN_IDS`).
* Заблокированный пользователь получает `403 BLOCKED` на всё, кроме `/me`.
* Rate limit на пользователя (Redis): 30 запросов/мин к API, 1 активный автопоиск.
* Webhook бота проверяет `secret_token`.
