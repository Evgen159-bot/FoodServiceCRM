# FoodServiceCRM

CRM для компании, которая продаёт оборудование для общепита (HoReCa): агрегация прайсов
поставщиков, поиск по модели оборудования, интеграция с 1С, онлайн-бухгалтерия, сервис и мессенджер MAX.
Главный принцип — максимальная простота для менеджеров.

Сейчас в репозитории первый модуль: **`avito_pricer` — автопереоценка магазина на Авито**
по прайсам и курсам поставщиков. Его модули прайсов и курсов потом станут основой ядра CRM.

## Как работает переоценка

```
прайс поставщика (xlsx) → каталог (base_price в валюте) → курс поставщика → цена → guardrails → XML-фид Автозагрузки
```

- **Цена** = base_price × курс поставщика × (1 + буфер) × (1 + НДС) × (1 + наценка) → округление (по умолчанию до …990).
- **Курс — свой у каждого поставщика** и вводится руками перед прогоном. Курс ЦБ — только эталон:
  опечатка вида 8.35 вместо 83.5 не запишется. Курс старше 3 дней блокирует прогон.
- **Guardrails:** изменение < 1% — SKIP (не дёргаем объявление), ≥ 15% — HOLD (ждёт `approve`),
  ≥ 50% или вне границ — BLOCK. Если заблокировано больше 20% позиций, останавливается весь прогон.
- **Фид:** в существующем фиде меняется только `<Price>`, `Id`, описания с CDATA и фото остаются байт-в-байт.
  Пока Автозагрузка не настроена, фид собирается из каталога (режим build).
- Каждое решение пишется в SQLite: по любой цене видно, каким курсом, наценкой и округлением она получена.

## Установка (Windows, PyCharm)

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
copy config.example.yaml config.yaml
mkdir data
```

## Первый запуск на реальных данных

```bash
# 1. Прайс поставщика: посмотреть структуру и разобрать
python -m avito_pricer.suppliers.cli inspect data/prices/rosholod.xlsx -s rosholod
python -m avito_pricer.suppliers.cli parse   data/prices/rosholod.xlsx -s rosholod

# 2. Сопоставить с каталогом и обновить базовые цены
python -m avito_pricer.suppliers.cli match data/prices/rosholod.xlsx -s rosholod
python -m avito_pricer.suppliers.cli sync  data/prices/rosholod.xlsx -s rosholod --dry-run
python -m avito_pricer.suppliers.cli sync  data/prices/rosholod.xlsx -s rosholod

# 3. Запомнить текущие цены на витрине (из фида Автозагрузки, если он есть)
python -m avito_pricer.runner init-state

# 4. Курсы поставщиков на сегодня
python -m avito_pricer.runner set-rate -s Росхолод --usd 84.00 --note "прайс от 17.12"
python -m avito_pricer.runner rates

# 5. Посчитать вхолостую и проверить глазами
python -m avito_pricer.runner plan --csv out/plan.csv

# 6. Подтвердить крупные изменения и записать фид
python -m avito_pricer.runner holds
python -m avito_pricer.runner approve --all       # или approve <avito_id> ...
python -m avito_pricer.runner apply
python -m avito_pricer.runner validate
```

Первые 3–5 дней работайте только через `plan`: пересчитайте 20 случайных позиций на калькуляторе,
все должны сойтись до рубля. Полный план запуска — в [docs/PLAN.md](docs/PLAN.md).

Другие команды: `rollback` (вернуть предыдущий фид), `history <avito_id>` (история цены).
Коды выхода: 4 — нет курса, 5 — курс устарел, 6 — batch-guard, 7 — курс похож на опечатку, 8 — фид не прошёл проверку.

## Данные

| Файл | Что это |
|---|---|
| `data/catalog.csv` | каталог: `avito_id, sku, supplier, base_price, currency`, наценки, поля для фида. Пример: `examples/catalog.csv` |
| `data/rates.yaml` | курсы поставщиков, пишется командой `set-rate` |
| `data/feed_source.xml` | текущий фид Автозагрузки, если он уже есть |
| `suppliers/<код>.yaml` | как читать прайс поставщика. Шаблон: `suppliers/example.yaml` |
| `out/feed.xml` | итоговый фид, его забирает Авито |

`data/`, `out/` и `config.yaml` в git не попадают: там рабочие цены и настройки.

## Тесты

```bash
pytest
```

Покрыты округление, формула, guardrails, курсы и алиасы, разбор «грязного» прайса
(`scripts/make_test_price.py`), сопоставление с кириллическими двойниками, правка фида с CDATA,
и приёмочные сценарии: полный цикл, повторный apply, курс +5% и +20%, batch-guard, откат, режим build.
