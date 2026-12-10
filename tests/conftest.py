import json
import pathlib

import pytest

FIX = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture
def night0():
    return json.loads((FIX / "Night_Watch_Night_0.json").read_text())
