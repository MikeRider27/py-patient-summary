import json
from pathlib import Path

import pytest

from app.schemas import IPSRequest

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "ips_request.json"


@pytest.fixture
def payload() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def request_model(payload) -> IPSRequest:
    return IPSRequest.model_validate(payload)
