"""Write tests/openapi.json from the API's published OpenAPI document.

The mock checks requests and answers against it. Only the structure is kept (paths and schemas):
descriptions, examples and extensions are left out, as the checks don't use them.

    uv run python tests/snapshot_openapi.py
    uv run python tests/snapshot_openapi.py openapi.json   # from a copy already downloaded
"""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import httpx

URL = "https://docs.brokersocket.com/openapi.json"
PROSE = {"description", "summary", "examples", "example"}


def structure(node: Any, in_properties: bool = False) -> Any:
    """The document without prose or extensions. Under `properties` every key is a field name."""
    if isinstance(node, dict):
        return {
            key: structure(value, key == "properties")
            for key, value in node.items()
            if in_properties or (key not in PROSE and not key.startswith("x-"))
        }
    if isinstance(node, list):
        return [structure(value) for value in node]
    return node


def published() -> Any:
    answer = httpx.get(URL, headers={"User-Agent": "brokersocket-examples"}, follow_redirects=True)
    answer.raise_for_status()
    return answer.json()


def main() -> None:
    document = json.loads(pathlib.Path(sys.argv[1]).read_text()) if sys.argv[1:] else published()
    path = pathlib.Path(__file__).parent / "openapi.json"
    path.write_text(json.dumps(structure(document), indent=2) + "\n")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
