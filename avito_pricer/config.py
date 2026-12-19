"""Загрузка настроек из config.yaml.

Все пороги и пути живут в одном YAML-файле, чтобы менять поведение
без правки кода. Значения по умолчанию заданы в DEFAULTS.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "paths": {
        "catalog": "data/catalog.csv",
        "rates": "data/rates.yaml",
        "state_db": "data/state.sqlite",
        "feed_source": "data/feed_source.xml",
        "feed_out": "out/feed.xml",
        "backup_dir": "out/backup",
        "suppliers_dir": "suppliers",
        "env_file": ".env",                    # ключи Avito API, в git не попадает
        "avito_items": "data/avito_items.csv",  # снимок объявлений из API (pull-items)
    },
    "pricing": {
        # Буфер поверх курса поставщика. По умолчанию 0: поставщик уже
        # заложил запас в свой внутренний курс, второй буфер завысит цену.
        "buffer_pct": 0,
        # НДС, если базовые цены в прайсах указаны без него.
        "vat_pct": 0,
        "default_markup_pct": 30,
        "markup_groups": {},
        "default_rounding": "psych_990",
    },
    "guardrails": {
        "skip_change_pct": 1,
        "hold_change_pct": 15,
        "block_change_pct": 50,
        "min_price_rub": 1000,
        "max_price_rub": 20_000_000,
        # Если доля BLOCK в прогоне выше этого порога, прогон останавливается целиком.
        "batch_block_share_pct": 20,
    },
    "rates": {
        "max_age_days": 3,
        # Отклонение курса поставщика от ЦБ, при котором set-rate отказывает.
        "cbr_block_deviation_pct": 25,
        # Отклонение, при котором plan/apply предупреждают.
        "cbr_warn_deviation_pct": 10,
        "cbr_url": "https://www.cbr-xml-daily.ru/daily_json.js",
    },
    "avito": {
        # feed — цены через XML-фид Автозагрузки; api — через Avito API (update_price).
        "publish_via": "feed",
        "base_url": "https://api.avito.ru",
        # Сколько объявлений apply --via api меняет за раз без явного --limit.
        "default_limit": 20,
    },
    "notify": {
        # console | telegram | max. Канал для бота окончательно не выбран.
        "channel": "console",
    },
}


class ConfigError(Exception):
    pass


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    root: Path
    raw: dict = field(default_factory=dict)

    def path(self, key: str) -> Path:
        value = self.raw["paths"][key]
        p = Path(value)
        return p if p.is_absolute() else self.root / p

    def pct(self, section: str, key: str) -> Decimal:
        return Decimal(str(self.raw[section][key]))

    @property
    def pricing(self) -> dict:
        return self.raw["pricing"]

    @property
    def guardrails(self) -> dict:
        return self.raw["guardrails"]

    @property
    def rates(self) -> dict:
        return self.raw["rates"]

    def markup_for(self, group: str | None) -> Decimal:
        groups = self.pricing.get("markup_groups") or {}
        if group and group in groups:
            return Decimal(str(groups[group]))
        return Decimal(str(self.pricing["default_markup_pct"]))


def load_config(path: str | Path | None = None) -> Config:
    """Читает config.yaml. Без файла работает на значениях по умолчанию."""
    if path is None:
        path = Path("config.yaml")
    path = Path(path)
    data: dict = {}
    if path.exists():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"Не удалось прочитать {path}: {exc}") from exc
        root = path.resolve().parent
    else:
        root = Path.cwd()
    return Config(root=root, raw=_deep_merge(DEFAULTS, data))
