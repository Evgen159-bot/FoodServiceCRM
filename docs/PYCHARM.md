# Работа в PyCharm

Один проект PyCharm на весь репозиторий. Сейчас в работе модуль переоценки Авито (`avito_pricer`),
веб-приложение (`backend/`, `frontend/`) подключим позже — инструкция по нему в [APP.md](APP.md).

## Структура

```
FoodServiceCRM/
├── avito_pricer/          переоценка Авито: расчёт цен, курсы, guardrails, фид и Avito API
│   └── suppliers/         чтение прайсов поставщиков (xlsx) и сопоставление с каталогом
├── suppliers/             настройки поставщиков, по файлу на поставщика (<код>.yaml)
├── templates/             ШАБЛОНЫ для заполнения (не правятся, копируются в рабочие файлы)
│   ├── avito/             каталог объявлений + как его заполнять
│   └── suppliers/         анкета поставщика (заполним в понедельник)
├── examples/              пример каталога, фида и прайса
├── scripts/               служебные скрипты (setup_workspace.py — подготовка папок)
├── tests/                 тесты avito_pricer
├── .run/                  готовые кнопки запуска для PyCharm
├── backend/  frontend/    веб-приложение CRM (позже)
└── docs/                  инструкции и план
Создаются у вас и в git не попадают:
├── .env                   ключи API
├── config.yaml            ваши наценки и настройки
├── data/                  каталог, прайсы (data/prices/), курсы, база состояния
└── out/                   план, итоговый фид, бэкапы
```

## Первый запуск (один раз)

1. **Открыть проект.** PyCharm → *File → Open* → папка `FoodServiceCRM`
   (или *Get from VCS* → `https://github.com/Evgen159-bot/FoodServiceCRM`, ветка `pycharm-skeleton`).
2. **Интерпретатор.** Справа внизу *Python Interpreter → Add New Interpreter → Add Local Interpreter →
   Virtualenv*, папка `.venv` в корне проекта, Python 3.12 или новее.
3. **Зависимости.** Внизу вкладка *Terminal*:
   ```
   pip install -r requirements-dev.txt
   ```
4. **Рабочие файлы.** Вверху справа выпадающий список запуска → **«0. Подготовить рабочие папки»** → ▶.
   Появятся `.env`, `config.yaml`, `data/catalog.csv`, папки `data/prices/` и `out/`. Уже существующие файлы не трогаются.
5. **Проверка.** Запустите **«Тесты avito_pricer»** — все тесты должны быть зелёными.

## Что заполнить

| Файл | Что вписать |
|---|---|
| `.env` | `AVITO_CLIENT_ID` и `AVITO_CLIENT_SECRET` (новые, перевыпущенные) |
| `config.yaml` | наценки по группам, НДС; для работы через API — `avito: publish_via: api` |
| `data/catalog.csv` | объявления: как заполнять — [templates/avito/README.md](../templates/avito/README.md) |
| `suppliers/<код>.yaml` | в понедельник, по анкете [templates/suppliers/supplier_card.yaml](../templates/suppliers/supplier_card.yaml) |

## Кнопки запуска (список вверху справа)

Все, кроме тестов, **ничего не меняют на Авито**.

| Кнопка | Команда | Что делает |
|---|---|---|
| 0. Подготовить рабочие папки | `scripts/setup_workspace.py` | папки и файлы для заполнения |
| 1. Avito: проверить ключи | `runner api-status` | ключи работают? включена ли Автозагрузка? |
| 2. Avito: выгрузить объявления | `runner pull-items` | все объявления с ценами → `data/avito_items.csv` |
| 3. Avito: запомнить текущие цены | `runner init-state --from-api` | цены с Авито становятся «прежними» |
| 4. Avito: показать курсы | `runner rates` | курсы поставщиков и сверка с ЦБ |
| 5. Avito: рассчитать план | `runner plan --csv out/plan.csv` | расчёт без публикации, план в `out/plan.csv` |
| 6. Avito: холостой прогон через API | `runner apply --via api` | печатает, что отправил бы на Авито |
| Тесты avito_pricer | `pytest` | все тесты модуля |

Курс поставщика вводится в *Terminal* (у каждого поставщика свой):
```
python -m avito_pricer.runner set-rate -s Росхолод --usd 84.00 --note "прайс от 21.12"
```

Настоящая запись цен (`apply --via api --confirm --limit 1`) намеренно **не вынесена в кнопку**:
её запускаем вручную в Terminal и только после сверки плана. Порядок — [TOMORROW.md](TOMORROW.md).

## Если что-то не так

- *«No Python interpreter configured»* у кнопок — выберите интерпретатор `.venv` (шаг 2).
- *«Нет ключей Avito API»* — заполните `.env` в корне проекта, рядом с `config.yaml`.
- Русские буквы «кракозябрами» в консоли — *Settings → Editor → File Encodings*, везде UTF-8.
