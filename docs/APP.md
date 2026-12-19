# FoodServiceCRM: веб-приложение

Одно веб-приложение для компьютера и телефона (на телефоне ставится на главный экран как PWA).
Внешний вид — по прототипу интерфейса: меню слева, разделы «Рабочий стол», «Каталог и цены»,
«Сделки и КП», «Клиенты», «Прайсы поставщиков», «Сервис и ТО».

```
backend/    FastAPI + SQLAlchemy + Alembic, PostgreSQL
frontend/   React + TypeScript (Vite), React Router
docker-compose.yml   база, API и сайт одной командой
```

## Что уже работает

- **Вход сотрудников** по почте и паролю (токен JWT). Без входа API ничего не отдаёт.
- **Каталог и цены**: поиск по модели среди предложений всех поставщиков.
  - «CM107-S», «cm 107 s», «СМ107» (русскими буквами) находят одну и ту же модель.
  - Цена в рублях = цена поставщика × курс поставщика (курс вводится вручную, как в avito_pricer).
  - Предложения отсортированы по цене, есть фильтр «только в наличии» и аналоги.
- Остальные разделы меню пока заглушки.

## Запуск через Docker (проще всего)

Нужен Docker Desktop.

```bash
copy backend\.env.example backend\.env      # Linux/macOS: cp backend/.env.example backend/.env
# в backend/.env задайте SECRET_KEY, ADMIN_EMAIL и ADMIN_PASSWORD
docker compose up --build -d
docker compose exec backend python -m app.seed --admin --demo
```

Откройте http://localhost:8080 и войдите под ADMIN_EMAIL / ADMIN_PASSWORD.
`--demo` добавляет демо-каталог (3 поставщика, 6 моделей), без него база пустая.

## Запуск для разработки (Windows, PyCharm)

Нужны Python 3.13, Node.js 22 и PostgreSQL 16 (или только база из Docker: `docker compose up -d db`).

Бэкенд:
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate                      # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env                      # и поправьте значения
alembic upgrade head                        # создать таблицы
python -m app.seed --admin --demo
uvicorn app.main:app --reload               # API на http://localhost:8000, документация /docs
```

Фронтенд (в другом окне):
```bash
cd frontend
npm install
npm run dev                                 # http://localhost:5173, запросы /api уходят на :8000
```

## Тесты

```bash
cd backend
pytest                                      # на SQLite, база не нужна
# на PostgreSQL:
set TEST_DATABASE_URL=postgresql+psycopg://crm:crm@localhost:5432/crm_test   # Linux: export ...
pytest
```

Фронтенд проверяется сборкой: `npm run build` (с проверкой типов).
GitHub Actions (`.github/workflows/app.yml`) гоняет оба набора при каждом пуше.

## Изменение структуры базы

Поменяли модели в `backend/app/models.py` → создайте миграцию и примените её:
```bash
alembic revision --autogenerate -m "что поменяли"
alembic upgrade head
```

## Дальше

1. Загрузка прайсов из Excel в каталог (парсеры и сопоставление из avito_pricer).
2. Клиенты и сделки: КП из каталога, счёт.
3. Обмен с 1С: счета в 1С, оплаты обратно.
4. Сервис и ТО, бот в MAX.
