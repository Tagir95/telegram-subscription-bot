# Telegram Subscription Bot

Telegram-бот для продажи подписок в закрытый канал с ручным подтверждением оплаты.

## Run & Operate

- `python main.py` — запустить бота (настроен через workflow "Telegram Bot")
- Логи пишутся в `bot.log` и в консоль workflow

## Stack

- Python 3.11, aiogram 3.x
- SQLAlchemy (asyncpg) + PostgreSQL (Replit Helium)
- APScheduler (подготовлен для Этапа 2)

## Where things live

- `main.py` — точка входа, инициализация бота и диспетчера
- `bot/config.py` — конфигурация из env-переменных
- `bot/db/models.py` — ORM-модели: User, Payment, Subscription
- `bot/db/engine.py` — подключение к БД, init_db()
- `bot/db/repository.py` — все запросы к БД (CRUD)
- `bot/handlers/user.py` — обработчики для пользователей (FSM)
- `bot/handlers/admin.py` — обработчики для администраторов
- `bot/keyboards.py` — все inline-клавиатуры
- `bot/utils/logger.py` — настройка логирования
- `payment_screenshots/` — скриншоты оплат (не в git)

## Architecture decisions

- Admin router подключается ПЕРВЫМ — его фильтр IsAdmin() гарантирует, что колбэки подтверждения/отклонения не попадают в user router.
- FSM (MemoryStorage) хранит состояние "ожидание скриншота" для каждого пользователя.
- Invite-ссылки создаются одноразовые (member_limit=1) — каждый пользователь получает уникальную ссылку.
- DATABASE_URL из Replit Helium не поддерживает SSL через asyncpg — sslmode параметр удаляется из URL автоматически.

## Product

- Пользователь видит условия подписки и реквизиты для оплаты
- После оплаты присылает скриншот — бот пересылает администратору
- Администратор подтверждает или отклоняет через inline-кнопки
- При подтверждении бот создаёт одноразовую invite-ссылку и отправляет пользователю
- Все события пишутся в лог

## Environment variables (secrets)

- `BOT_TOKEN` — токен бота от @BotFather
- `ADMIN_IDS` — Telegram ID администраторов через запятую
- `ADMIN_CHAT_ID` — куда бот присылает скриншоты оплат
- `CHANNEL_ID` — ID приватного канала (бот должен быть админом)
- `DATABASE_URL` — Postgres (Replit Helium, автоматически)

Опциональные (можно добавить позже):
- `SUBSCRIPTION_PRICE` — цена (по умолчанию: 990)
- `SUBSCRIPTION_CURRENCY` — валюта (по умолчанию: руб.)
- `SUBSCRIPTION_DAYS` — срок подписки в днях (по умолчанию: 30)
- `PAYMENT_DETAILS` — реквизиты для оплаты

## Gotchas

- Бот должен быть администратором канала с правом "Пригласительные ссылки"
- ADMIN_CHAT_ID: если это личный чат — просто ваш Telegram ID; если группа — ID группы (со знаком минус)
- При смене канала: изменить CHANNEL_ID в секретах → перезапустить workflow

## Roadmap

- Этап 2: APScheduler для автоматического истечения подписок + уведомления
- Этап 3: Расширенная админ-панель (/stats, /users, /payments)
- Этап 4: Автоматическая оплата (YooKassa / Telegram Payments)
