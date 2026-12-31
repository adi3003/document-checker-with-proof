import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def replace(monkeypatch):
    """Put a stand-in in the place of a function or a setting, in every file of the project that uses it."""
    def put(name, value):
        users = [module for key, module in list(sys.modules.items()) if (key == "main" or key.startswith("core.")) and hasattr(module, name)]
        assert users, f"nothing has the name {name}"
        for module in users:
            monkeypatch.setattr(module, name, value)

    return put


@pytest.fixture(autouse=True)
def no_real_model(replace, tmp_path):
    """No test may talk to a language model that is set up on this computer, or touch real cases."""
    import main  # noqa: F401
    replace("LLM_BASE_URL", "")
    replace("DB_FILE", tmp_path / "data" / "cases.db")
