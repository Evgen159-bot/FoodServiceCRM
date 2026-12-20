import importlib.util
import shutil
from pathlib import Path

from avito_pricer.catalog import load_catalog

ROOT = Path(__file__).resolve().parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location("setup_workspace", ROOT / "scripts" / "setup_workspace.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_root(tmp_path: Path) -> Path:
    for rel in (".env.example", "config.example.yaml", "templates/avito/catalog.csv"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, tmp_path / rel)
    return tmp_path


def test_creates_files_and_keeps_existing(tmp_path):
    root = _fake_root(tmp_path)
    (root / ".env").write_text("AVITO_CLIENT_ID=mine\n", encoding="utf-8")
    assert _load_script().main(root) == 0
    assert (root / "data" / "prices").is_dir() and (root / "out" / "backup").is_dir()
    assert (root / "config.yaml").exists()
    assert (root / ".env").read_text(encoding="utf-8") == "AVITO_CLIENT_ID=mine\n"
    assert load_catalog(root / "data" / "catalog.csv") == []
