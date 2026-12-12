"""Turn a Pydantic contract into a strict JSON schema that providers accept.

Strict modes expect every object to list all its properties as required and
to forbid extra ones. References are inlined so no provider has to resolve them.
"""

import copy
from typing import Any

from pydantic import BaseModel

_DROPPED_KEYS = {"default", "title"}


def strict_json_schema(contract: type[BaseModel]) -> dict[str, Any]:
    schema = contract.model_json_schema()
    definitions = schema.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return walk(copy.deepcopy(definitions[node["$ref"].rsplit("/", 1)[-1]]))
        result: dict[str, Any] = {}
        for key, value in node.items():
            if key == "properties":  # keys here are field names, keep them all
                result[key] = {name: walk(sub) for name, sub in value.items()}
            elif key not in _DROPPED_KEYS:
                result[key] = walk(value)
        if result.get("type") == "object" and "properties" in result:
            result["additionalProperties"] = False
            result["required"] = list(result["properties"])
        return result

    return walk(schema)
