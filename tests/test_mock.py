"""The mock itself: what keeps it in step with the API document, and how it checks the key.

The examples' tests rely on these, so a change to the published API (a new platform, a changed
answer) fails here first, with the reason, rather than somewhere inside an example's run."""

from __future__ import annotations

import httpx
import pytest
from mock_brokersocket import (
    ACCOUNT,
    CONTROL_PATHS,
    KEY,
    OPENAPI,
    PLATFORM_FILLING_MODES,
    MockBrokersocket,
)


def test_models_every_platform_the_api_lists() -> None:
    listed = set(OPENAPI["components"]["schemas"]["Platform"]["enum"])

    assert listed == set(PLATFORM_FILLING_MODES), (
        "the API lists other platforms than the mock models: add the new one to "
        "PLATFORM_FILLING_MODES and the trades it answers, and run the examples on it"
    )


@pytest.mark.parametrize("path", [*CONTROL_PATHS, f"/v1/accounts/{ACCOUNT}"])
@pytest.mark.parametrize(
    ("authorization", "error"),
    [
        (None, "missing_api_key"),
        (KEY, "missing_api_key"),  # the key without `Bearer `
        ("Bearer bsk_someoneelses000000000000000000000000000000", "invalid_api_key"),
    ],
)
def test_refuses_a_call_without_the_key_as_the_gateway_does(
    mock: MockBrokersocket, path: str, authorization: str | None, error: str
) -> None:
    headers = {"Authorization": authorization} if authorization is not None else {}

    answer = httpx.get(mock.base_url + path, headers=headers)

    assert (answer.status_code, answer.json()["error"]) == (401, error)
    [call] = mock.calls
    assert (call.path, call.status) == (path, 401)  # kept, so a test can tell it was refused
