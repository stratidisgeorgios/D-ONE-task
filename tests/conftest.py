import pytest

from helpers import DATA_DIR, write_erp
from order_triage.erp import load_erp


@pytest.fixture(scope="session")
def erp():
    """The real, supplied ERP data (read-only)."""
    return load_erp(DATA_DIR)


@pytest.fixture
def synthetic_erp(tmp_path):
    """The small, deliberately fake ERP described in tests/helpers.py."""
    return load_erp(write_erp(tmp_path))
