# UserHunt (@UserHuntApp)

Telegram Mini App для поиска, генерации и мониторинга Telegram username: автопоиск по фильтрам,
генератор красивых комбинаций, ручная проверка, Rare Score, коллекционные username с Fragment,
мониторинг каждые 5 минут с уведомлениями, оплата Telegram Stars, рефералы и админ-панель.

* Архитектура, ограничения Telegram/Fragment, схема БД и API: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
* Frontend (React + TypeScript): [`frontend/`](frontend)
* Backend (FastAPI + PostgreSQL + Redis + Telethon + aiogram): [`backend/`](backend)
* Деплой (Docker Compose + Caddy с автоматическим HTTPS): [`deploy/`](deploy)

```
 Telegram ──initData──▶ web (Caddy: статика Mini App, HTTPS)
                         ├─ /api, /media ─▶ api (FastAPI, бот, Stars)
                         │                   │  arq-задачи через Redis
                         │                   ▼
                         │                checker (единственный владелец MTProto-сессий:
                         │                ручные проверки, поиски, мониторинг, FloodWait)
                         └─ postgres, redis
```

---

## Что понадобится

| Что | Где взять |
|---|---|
| Сервер Linux с Docker (1 vCPU / 1 GB достаточно для старта) | любой VPS |
| Домен, A-запись на IP сервера, открытые порты 80 и 443 | регистратор домена |
| Бот и его токен | [@BotFather](https://t.me/BotFather) |
| `api_id` и `api_hash` | https://my.telegram.org → API development tools |
| 2–5 **служебных** Telegram-аккаунтов для проверок | отдельные номера; не используйте личный аккаунт |

> Почему нужны служебные аккаунты: проверить, свободен ли username, может только обычный
> пользовательский аккаунт (MTProto `account.checkUsername`). Боту этот метод недоступен.
> Telegram ограничивает частоту таких проверок (FloodWait), поэтому чем больше аккаунтов,
> тем выше пропускная способность. Текущая ёмкость видна в админ-панели.
> У служебных аккаунтов не должно быть своего username.

---

## Вариант А: Render (проще, без своего сервера и домена)

Render даёт HTTPS-адрес `https://<имя>.onrender.com`, домен покупать не нужно.
Файл [`render.yaml`](render.yaml) создаёт всё сразу:

| Сервис | Что делает | План |
|---|---|---|
| `userhunt` (web) | API, бот (сам забирает обновления у Telegram), оплата и сам Mini App | Starter (не засыпает) |
| `userhunt-checker` (worker) | проверки username, поиск, мониторинг | Starter |
| `userhunt-db` | PostgreSQL | Basic 256 MB |
| `userhunt-redis` | очередь задач (Key Value) | Free |

Бесплатный план для web не подходит: сервис засыпает, и Telegram не дождётся ответа на оплату.
Бесплатная база удаляется через 30 дней.

1. Бот в @BotFather и api_id/api_hash — как в шагах 1 и «Что понадобится» ниже.
2. Render → **New → Blueprint** → подключите GitHub-репозиторий → выберите ветку с этим кодом → **Apply**.
3. Введите `BOT_TOKEN`, `BOT_USERNAME` (без @), `ADMIN_IDS` (ваш Telegram ID), `TG_API_ID`, `TG_API_HASH`.
   `WEBHOOK_SECRET` и `SESSION_ENCRYPTION_KEY` Render сгенерирует сам.
4. После деплоя скопируйте адрес сервиса `userhunt` (`https://userhunt-xxxx.onrender.com`) и укажите его
   в @BotFather как URL Mini App. Webhook и кнопка меню регистрируются автоматически.
5. Служебные аккаунты: сервис `userhunt-checker` → вкладка **Shell** →
   `python -m app.cli add-session`, затем `python -m app.cli selftest`.

---

### Mini App на GitHub Pages + backend на Render

1. Backend поднимается на Render, как описано выше. В сервисе `userhunt` добавьте:
   `MINI_APP_URL=https://<user>.github.io/UserHuntApp/` и `CORS_ORIGINS=https://<user>.github.io`.
2. GitHub → **Settings → Pages → Source: GitHub Actions**.
3. GitHub → **Settings → Secrets and variables → Actions → Variables**:
   `API_BASE_URL=https://<сервис>.onrender.com`, `BOT_USERNAME=<бот без @>`.
4. **Actions → Deploy Mini App to GitHub Pages → Run workflow**.
   Workflow [`pages.yml`](.github/workflows/pages.yml) соберёт `frontend/` и опубликует его.
5. В @BotFather укажите адрес Pages как URL Mini App.

---

## Вариант Б: свой сервер (VPS) — по шагам

### 1. Бот в @BotFather

1. `/newbot` → задайте имя и username (например `UserHuntApp`) → сохраните **токен**.
2. `/mybots` → ваш бот → **Bot Settings → Configure Mini App → Enable Mini App** → укажите
   `https://<ваш-домен>`. Это включает ссылки вида `t.me/UserHuntApp?startapp=…`
   (рефералы и «Поделиться» открывают приложение сразу).
   *Альтернатива:* `/newapp` с коротким именем — тогда укажите его в `MINI_APP_SHORT_NAME`.
3. Платежи Telegram Stars не требуют подключения провайдера — ничего настраивать не нужно.

### 2. Код и настройки

```bash
git clone <repo> userhunt && cd userhunt/deploy
cp .env.example .env
```

Заполните `deploy/.env`:

| Переменная | Значение |
|---|---|
| `DOMAIN` | ваш домен, например `userhunt.example.com` |
| `BOT_TOKEN`, `BOT_USERNAME` | из шага 1 |
| `WEBHOOK_SECRET` | `openssl rand -hex 24` |
| `ADMIN_IDS` | ваш Telegram ID (узнать: [@userinfobot](https://t.me/userinfobot)); через запятую, если несколько |
| `TG_API_ID`, `TG_API_HASH` | с my.telegram.org |
| `SESSION_ENCRYPTION_KEY` | `python3 -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"` |
| `POSTGRES_PASSWORD` | `openssl rand -hex 24` |

Все секреты остаются только на сервере, во фронтенд они не попадают.
Если `SESSION_ENCRYPTION_KEY` потерять или сменить, служебные аккаунты придётся добавить заново.

### 3. Запуск

```bash
docker compose up -d --build
docker compose logs -f api      # ждём "bot: polling for updates"
```

При старте API применяет миграции БД, ставит кнопку меню «UserHunt» и начинает сам забирать
обновления бота у Telegram (`BOT_MODE=polling`, по умолчанию) — оплата, `/start` и ответы поддержки
приходят без webhook и публичного адреса. `BOT_MODE=webhook` включает старый режим через
`/api/telegram/webhook`. В обоих режимах раз в минуту и сразу после оплаты сервер сверяет заказы
со списком Star-транзакций бота, так что оплаченное зачисляется, даже если обновление потерялось.
Один токен бота нельзя одновременно опрашивать из двух мест: не запускайте этого бота ещё где-то.
Caddy сам получает HTTPS-сертификат для `DOMAIN`.

### 4. Служебные аккаунты для проверок

```bash
docker compose exec checker python -m app.cli add-session
# телефон → код из Telegram → пароль 2FA (если есть)
```

Повторите для каждого аккаунта. Сессии хранятся в БД зашифрованными, чекер подхватывает их в течение минуты.
Список: `docker compose exec checker python -m app.cli list-sessions`.

### 5. Самопроверка на живых данных

```bash
docker compose exec checker python -m app.cli selftest
```

Команда проверяет на настоящих Telegram и Fragment:
* что парсер распознаёт страницы Fragment (`durov`, `telegram`, `crypto`);
* что каждая MTProto-сессия отвечает: `telegram` → занят, случайное длинное имя → свободен.

Если Fragment изменил вёрстку, selftest покажет `UNEXPECTED`. Тогда сайт показывает статус
«Fragment: нет данных» (выдуманных статусов не будет), а в админке горит «Парсер Fragment: сбой».

### 6. Готово

Откройте бота → **Start** → кнопка **UserHunt**. Новый пользователь получает 3 бесплатных запроса.
Админ-панель: **Профиль → Админ-панель** (для ID из `ADMIN_IDS`).

### Обслуживание

```bash
git pull && docker compose up -d --build                    # обновление
docker compose exec postgres pg_dump -U userhunt userhunt > backup.sql   # резервная копия
docker compose exec api python -m app.cli make-admin <id>   # выдать права админа
docker compose exec api python -m app.cli set-webhook       # перерегистрировать webhook
docker compose logs -f checker                              # FloodWait, сессии, мониторинг
```

---

### Пополнение в GRAM и USDT (TON Connect)

1. Кошелёк для приёма задан в коде (`TON_WALLET` в `backend/app/config.py`); переменная `TON_WALLET` на Render его заменяет, пустое значение выключает оплату криптой.
2. Необязательно: `TONCENTER_API_KEY` (бесплатно в @tonapibot) — без него проверки идут медленнее; `STAR_USD` — сколько стоит 1 ⭐ баланса в долларах (по умолчанию 0.015).
3. В магазине переключатель «⭐ Stars / 💎 GRAM / 💵 USDT». Сумма считается по рыночному курсу (tonapi, запасной — CoinGecko) и фиксируется на 20 минут; у каждого заказа свой комментарий к переводу. USDT — токен в сети TON: кошелёк пользователя отправляет его со своего USDT-кошелька (плюс 0.05 GRAM на комиссию, остаток возвращается); если USDT не хватает, приложение скажет об этом до отправки.
4. Сервер раз в 15 секунд (и сразу после оплаты) смотрит входящие переводы через toncenter и зачисляет ⭐. Учитывается только настоящий USDT (по адресу токена), недоплата зачисляется пропорционально, повторно перевод не учитывается. Возврат крипты — вручную из кошелька.

## Как работают ключевые правила

* **1 автопоиск = 1 запрос, 1 ручная проверка = 1 запрос.** Списание происходит в одной транзакции
  с созданием поиска. Повторный запрос с тем же `Idempotency-Key` не списывает второй раз.
* **Сбой не стоит пользователю запроса.** Ручная проверка, которая не получила ответа Telegram,
  возвращает запрос автоматически. Поиск при FloodWait или рестарте продолжается с сохранённого
  курсора без повторного списания. Если проверка недоступна больше 6 часов, поиск завершается
  с возвратом запроса. Остановка пользователем запрос не возвращает.
* **Оплата начисляется только по `successful_payment`** от Telegram и ровно один раз:
  уникальный `telegram_payment_charge_id` и идемпотентный ledger. Платёж с неизвестным заказом
  автоматически возвращается. В админке есть возврат Stars.
* **Слоты мониторинга:** 1-й бесплатно, 2-й 50 ⭐, 3-й 75 ⭐, далее 100 ⭐. Купленные слоты вечные.
  Цены, пакеты и бонусы меняются в админке (**Цены**).
* **Рефералы:** +3 запроса за нового пользователя по ссылке, +5 после его первой покупки.

---

## Локальная разработка

```bash
# backend (нужны PostgreSQL и Redis)
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp ../deploy/.env.example .env   # заполните; DATABASE_URL/REDIS_URL на локальные; SET_WEBHOOK_ON_START=0
alembic upgrade head
uvicorn app.main:app --reload --port 8000
python -m app.workers.checker    # во втором терминале

# frontend
cd frontend && npm install && npm run dev    # http://localhost:5173, /api проксируется на :8000
```

Mini App работает только внутри Telegram, потому что без подписанного `initData` API вернёт 401.
Для теста в Telegram нужен публичный HTTPS-адрес, например туннель на порт Vite;
его указывают в BotFather как URL Mini App.

### Тесты

```bash
cd backend
createdb userhunt_test   # тестовая БД; переопределяется TEST_DATABASE_URL / TEST_REDIS_URL
pytest
```

44 теста: подпись initData (сверена с эталонной реализацией aiogram), правила username,
Rare Score, детерминированный генератор и возобновление, парсер Fragment, а также сквозные
сценарии API на настоящих PostgreSQL и Redis с поддельными Telegram и Fragment. Сценарии
покрывают списания и возвраты, идемпотентность, FloodWait и продолжение поиска, оплату Stars,
рефералы, слоты, мониторинг с уведомлениями и админку.
