import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _private_config_dir(tmp_path, monkeypatch):
    """Never touch the real credentials, model list or upload cache during tests."""
    monkeypatch.setenv("SUNO_EXT_CONFIG_DIR", str(tmp_path / "suno-config"))
