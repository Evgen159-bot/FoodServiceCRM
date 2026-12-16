import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture
def dirty_price(tmp_path):
    from make_test_price import make

    return make(tmp_path / "rosholod_test.xlsx")


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """Рабочая папка с конфигом и демо-данными, курс ЦБ отключён."""
    (tmp_path / "data").mkdir()
    shutil.copy(ROOT / "examples" / "catalog.csv", tmp_path / "data" / "catalog.csv")
    shutil.copy(ROOT / "examples" / "feed_source.xml", tmp_path / "data" / "feed_source.xml")
    shutil.copytree(ROOT / "suppliers", tmp_path / "suppliers")
    shutil.copy(ROOT / "config.example.yaml", tmp_path / "config.yaml")
    import avito_pricer.runner as runner

    monkeypatch.setattr(runner, "fetch_cbr_rates", lambda *a, **k: None)
    monkeypatch.chdir(tmp_path)
    return tmp_path
