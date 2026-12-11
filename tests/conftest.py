from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_ROOT = Path(tempfile.mkdtemp(prefix="gst-inbox-tests-"))
os.environ["GST_DATA_DIR"] = str(TMP_ROOT / "data")
os.environ["GST_SAMPLES_DIR"] = str(TMP_ROOT / "samples")
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"

import pytest


@pytest.fixture()
def empty_app():
    from app import db, seed

    seed.reset_database()
    with db.get_db() as conn:
        clients = seed.create_clients(conn)
        seed.create_users(conn, clients)
    return clients


@pytest.fixture()
def sample_dir():
    from app import config, samples

    if not (config.SAMPLES_DIR / "manifest.json").exists():
        samples.generate_all(config.SAMPLES_DIR, count=12)
    return config.SAMPLES_DIR


@pytest.fixture()
def web_client(empty_app):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        yield client
