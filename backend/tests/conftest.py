"""Shared test setup: isolated storage + database, mock inference (no GPU), and test-case
metadata (ID / title / expected) recorded into the JUnit XML for the SRS test report."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="clearsar-test-")
os.environ.update({
    "INFERENCE_MODE": "mock", "DESCRIBE_MODE": "facts", "STORAGE_DIR": _tmp,
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db"),
    "ADMIN_EMAIL": "admin@clearsar.test", "ADMIN_PASSWORD": "S3cure-pass!",
    "TRANSLATE_MAX_ATTEMPTS": "3", "IMG_SIZE": "64", "SECRET_KEY": "unit-test-key",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _record_case(request, record_property):
    """Docstring format:  "UT-07 | Title | Expected result"."""
    doc = (request.node.function.__doc__ or "").strip()
    parts = [p.strip() for p in doc.split("|")]
    if len(parts) >= 3:
        record_property("case_id", parts[0])
        record_property("title", parts[1])
        record_property("expected", parts[2])
