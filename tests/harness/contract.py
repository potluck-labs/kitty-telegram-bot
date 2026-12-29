"""Checks requests and responses against contracts/channel-api.yaml."""

import json
import re
from collections.abc import Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any

import httpx
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

CONTRACT_PATH = Path(__file__).parents[2] / "contracts" / "channel-api.yaml"
CONTRACT_URI = "urn:kitty:channel-api"


class ContractViolation(AssertionError):
    """A request or a response doesn't match the YAML."""


@cache
def document() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


@cache
def _registry() -> Registry[Any]:
    resource = DRAFT202012.create_resource(document())
    registry: Registry[Any] = Registry().with_resource(CONTRACT_URI, resource)
    return registry


def check_request(operation_id: str, request: httpx.Request) -> None:
    """Fail unless the request is one the YAML allows for this operation."""
    path, method, pointer, operation = _find_operation(operation_id)
    path_values = _match_path(path, request.url.path)
    if request.method != method.upper() or path_values is None:
        raise ContractViolation(
            f"{operation_id} is {method.upper()} {path}, not {request.method} {request.url.path}"
        )
    _check_security(operation, request)
    query = dict(request.url.params)
    if len(query) != len(request.url.params.multi_items()):
        raise ContractViolation("The query has a parameter twice")
    for parameter, parameter_pointer in _parameters(path, pointer, operation):
        name = parameter["name"]
        match parameter["in"]:
            case "header":
                _check_header(name, parameter, parameter_pointer, request.headers)
            case "query":
                _check_query(name, parameter, parameter_pointer, query.pop(name, None))
            case "path":
                _validate(path_values[name], f"{parameter_pointer}/schema", name)
            case place:
                raise NotImplementedError(f"{place} parameters aren't checked yet")
    if query:
        raise ContractViolation(f"The operation has no query parameters {list(query)}")
    _check_body(operation.get("requestBody"), f"{pointer}/requestBody", request)


def check_response(operation_id: str, response: httpx.Response) -> None:
    """Fail unless the response is one the YAML allows for this operation."""
    _, _, pointer, operation = _find_operation(operation_id)
    status = str(response.status_code)
    if status not in operation["responses"]:
        raise ContractViolation(f"{operation_id} never answers {status}")
    declared, response_pointer = _resolve(
        operation["responses"][status], f"{pointer}/responses/{status}"
    )
    for name, declared_header in declared.get("headers", {}).items():
        header, header_pointer = _resolve(declared_header, f"{response_pointer}/headers/{name}")
        _check_header(name, header, header_pointer, response.headers)
    _check_body(declared, response_pointer, response)


def _find_operation(operation_id: str) -> tuple[str, str, str, dict[str, Any]]:
    for path, operations in document()["paths"].items():
        for method, operation in operations.items():
            if isinstance(operation, dict) and operation.get("operationId") == operation_id:
                return path, method, f"#/paths/{_escape(path)}/{method}", operation
    raise LookupError(f"No operation {operation_id} in {CONTRACT_PATH.name}")


def _match_path(template: str, path: str) -> dict[str, str] | None:
    """Give the value of each parameter in a path such as `/v1/me/accounts/{account_id}`."""
    # Every second part is the name of a parameter.
    parts = re.split(r"\{(\w+)\}", template)
    pattern = "([^/]+)".join(re.escape(text) for text in parts[::2])
    match = re.fullmatch(pattern, path)
    return dict(zip(parts[1::2], match.groups(), strict=True)) if match else None


def _parameters(
    path: str, pointer: str, operation: dict[str, Any]
) -> Iterator[tuple[dict[str, Any], str]]:
    """List the parameters of an operation, with those that its path declares for every method."""
    path_pointer = f"#/paths/{_escape(path)}"
    for node, node_pointer in ((document()["paths"][path], path_pointer), (operation, pointer)):
        for index, declared in enumerate(node.get("parameters", [])):
            yield _resolve(declared, f"{node_pointer}/parameters/{index}")


def _resolve(node: dict[str, Any], pointer: str) -> tuple[dict[str, Any], str]:
    while "$ref" in node:
        pointer = node["$ref"]
        node = _registry().resolver(CONTRACT_URI).lookup(pointer).contents
    return node, pointer


def _check_security(operation: dict[str, Any], request: httpx.Request) -> None:
    needs_key = bool(operation.get("security", document()["security"]))
    authorization = request.headers.get("Authorization")
    if needs_key and not re.fullmatch(r"Bearer \S+", authorization or ""):
        raise ContractViolation("The request has no Channel API key as a Bearer token")
    if not needs_key and authorization is not None:
        raise ContractViolation("The request sends a Channel API key to a public operation")


def _check_header(
    name: str, declared: dict[str, Any], pointer: str, headers: Mapping[str, str]
) -> None:
    if name in headers:
        _validate(headers[name], f"{pointer}/schema", name)
    elif declared.get("required", False):
        raise ContractViolation(f"The {name} header is missing")


def _check_query(name: str, declared: dict[str, Any], pointer: str, text: str | None) -> None:
    if text is None:
        if declared.get("required", False):
            raise ContractViolation(f"The {name} query parameter is missing")
        return
    schema, _ = _resolve(declared["schema"], f"{pointer}/schema")
    value: object = text
    if schema.get("type") == "boolean":
        # In a query every value is text, and any other text than these two is no boolean.
        value = {"true": True, "false": False}.get(text, text)
    elif schema.get("type") == "integer" and re.fullmatch(r"-?\d+", text, re.ASCII):
        value = int(text)
    _validate(value, f"{pointer}/schema", name)


def _check_body(
    declared: dict[str, Any] | None, pointer: str, message: httpx.Request | httpx.Response
) -> None:
    content = (declared or {}).get("content", {})
    if not content:
        if message.content:
            raise ContractViolation("The body must be empty")
        return
    media_type = message.headers.get("Content-Type", "").partition(";")[0].strip()
    if media_type not in content:
        raise ContractViolation(f"The media type {media_type!r} isn't one of {list(content)}")
    _validate(
        json.loads(message.content), f"{pointer}/content/{_escape(media_type)}/schema", "body"
    )


def _validate(value: object, pointer: str, what: str) -> None:
    validator = Draft202012Validator(
        {"$ref": f"{CONTRACT_URI}{pointer}"},
        registry=_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    problems = [f"{error.json_path}: {error.message}" for error in validator.iter_errors(value)]
    if problems:
        raise ContractViolation(f"{what} doesn't match the contract: {'; '.join(problems)}")


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")
