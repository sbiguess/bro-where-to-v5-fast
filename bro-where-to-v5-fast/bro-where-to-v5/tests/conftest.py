import pytest

import modules.places as places


@pytest.fixture(autouse=True)
def isolated_overpass_cache(tmp_path, monkeypatch):
    """Tests must never read or write the real on-disk map cache."""
    monkeypatch.setattr(places, "CACHE_DIR", tmp_path / "cache")
