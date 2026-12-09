from pathlib import Path

import pytest
import yaml


class ComposeLoader(yaml.SafeLoader):
    pass


ComposeLoader.add_constructor("!override", lambda loader, node: loader.construct_sequence(node))
ComposeLoader.add_constructor("!reset", lambda loader, node: loader.construct_scalar(node))


@pytest.mark.parametrize("filename", [
    "docker-compose.yml", "docker-compose.dev.yml", "docker-compose.prod.yml",
    "docker-compose.cloud.yml",
])
def test_checkin_history_throttle_overrides_reach_compose_backend(filename):
    root = Path(__file__).resolve().parents[3]
    path = root / filename
    if not path.is_file():
        path = Path("/workspace") / filename
    with path.open() as source:
        environment = yaml.load(source, Loader=ComposeLoader)["services"]["backend"]["environment"]
    for suffix, default in (
        ("IP_BURST", "10/min"), ("IP_HOUR", "60/hour"), ("MEMBER", "30/hour"), ("MID", "20/hour"),
    ):
        variable = f"THROTTLE_CHECKIN_HISTORY_{suffix}"
        assert environment[variable] == f"${{{variable}:-{default}}}"
