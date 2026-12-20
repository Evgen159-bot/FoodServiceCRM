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

## Работа в PyCharm

Структура проекта, готовые кнопки запуска и что заполнить — [docs/PYCHARM.md](docs/PYCHARM.md).
Шаблоны для заполнения — в папке `templates/`.

## Установка (Windows, PyCharm)

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/setup_workspace.py   # .env, config.yaml, data/catalog.csv из шаблонов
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
Коды выхода: 4 — нет курса, 5 — курс устарел, 6 — batch-guard, 7 — курс похож на опечатку, 8 — фид не прошёл проверку,
9 — ошибка Avito API.

## Цены через Avito API (вместо фида)

Avito API меняет цену прямо в объявлении, без файла Автозагрузки: `POST /core/v1/items/{id}/update_price`,
до 150 объявлений в минуту. Расчёт, курсы и guardrails те же, меняется только способ записи.

1. На странице [avito.ru/professionals/api](https://www.avito.ru/professionals/api) возьмите `client_id`
   и `client_secret` и положите их в файл `.env` рядом с `config.yaml` (шаблон — `.env.example`).
   `.env` в git не попадает. Ключи никому не пересылайте.
2. Проверки, которые ничего не меняют на Авито:

```bash
python -m avito_pricer.runner api-status          # ключи работают? включена ли Автозагрузка?
python -m avito_pricer.runner pull-items          # все объявления с ценами → data/avito_items.csv
python -m avito_pricer.runner init-state --from-api   # текущие цены с Авито = «прежние» цены
python -m avito_pricer.runner plan --csv out/plan.csv
python -m avito_pricer.runner apply --via api     # холостой прогон: печатает, что отправил бы
```

3. Пилот, только когда план сверен вручную:

```bash
python -m avito_pricer.runner apply --via api --confirm --limit 1
python -m avito_pricer.runner apply --via api --confirm --limit 10
python -m avito_pricer.runner rollback --via api            # что вернёт откат (холостой)
python -m avito_pricer.runner rollback --via api --confirm  # вернуть цены последнего прогона
```

Как это защищено:
- без `--confirm` на Авито ничего не уходит; без `--limit` за раз меняется не больше `avito.default_limit` (20);
- если цену на Авито поменяли вручную и она не совпадает с запомненной, объявление пропускается;
- после записи цены перечитываются с Авито и сверяются; каждая правка с прежней ценой пишется в базу для отката.

Номер объявления на Авито берётся из колонки `item_id` каталога. Если её нет, он ищется через API по `avito_id`
(Id из файла Автозагрузки). **Если Автозагрузка включена и в её файле есть цена, очередная загрузка может вернуть
старую цену поверх цены из API** — `api-status` об этом предупредит.

Чтобы `apply` и `rollback` всегда шли через API, поставьте в `config.yaml` `avito: publish_via: api`.

## Данные

| Файл | Что это |
|---|---|
| `data/catalog.csv` | каталог: `avito_id, sku, supplier, base_price, currency`, наценки, поля для фида. Пример: `examples/catalog.csv` |
| `data/rates.yaml` | курсы поставщиков, пишется командой `set-rate` |
| `data/feed_source.xml` | текущий фид Автозагрузки, если он уже есть |
| `suppliers/<код>.yaml` | как читать прайс поставщика. Шаблон: `suppliers/example.yaml` |
| `out/feed.xml` | итоговый фид, его забирает Авито |
| `data/avito_items.csv` | снимок объявлений из Avito API (`pull-items`) |
| `.env` | ключи Avito API, в git не попадает |

`data/`, `out/` и `config.yaml` в git не попадают: там рабочие цены и настройки.

## Тесты

```bash
pytest
```

Покрыты округление, формула, guardrails, курсы и алиасы, разбор «грязного» прайса
(`scripts/make_test_price.py`), сопоставление с кириллическими двойниками, правка фида с CDATA,
и приёмочные сценарии: полный цикл, повторный apply, курс +5% и +20%, batch-guard, откат, режим build.
Работа через Avito API проверяется на поддельном Авито (`tests/test_avito_api.py`), в сеть тесты не ходят.
