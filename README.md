# UserHunt (@UserHuntApp)

Telegram Mini App для поиска, генерации и мониторинга Telegram username.

## Статус

| Этап | Что | Статус |
|---|---|---|
| 1–2 | Анализ ограничений, архитектура, схема БД, API | ✅ [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| 3 | Интерфейс Mini App (React + TS, RU/EN, Gram Blue Light) | ✅ [`frontend/`](frontend) |
| 4 | Backend: FastAPI, PostgreSQL, Telethon, Stars, воркеры | ⏳ после согласования |
| 5 | Docker Compose, пошаговый запуск | ⏳ |

Интерфейс не содержит фиктивных данных: все экраны получают данные только из API
(`/api/...`, контракт описан в `docs/ARCHITECTURE.md` §7 и `frontend/src/api/types.ts`).
До запуска backend приложение показывает экран ошибки соединения.

## Frontend — локально

```bash
cd frontend
cp .env.example .env     # VITE_BOT_USERNAME, при необходимости VITE_API_BASE
npm install
npm run dev              # http://localhost:5173, /api проксируется на :8000
npm run build            # статическая сборка в frontend/dist
```

Вне Telegram приложение показывает экран «Откройте @UserHuntApp»: авторизация
возможна только с подписанным `initData`, который проверяется на сервере.
