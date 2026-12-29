import os, tempfile
os.environ["JOBBOARD_DATA"] = tempfile.mkdtemp(prefix="jobboard-test-")
os.environ["JOBBOARD_SNAPSHOT"] = "off"
import pytest


@pytest.fixture
def store(tmp_path, monkeypatch):
    from jobboard import config, db
    monkeypatch.setattr(config, "DATA", tmp_path)
    db.init()
    return db
