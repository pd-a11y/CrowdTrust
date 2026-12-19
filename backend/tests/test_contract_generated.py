"""System design 4.1.1 rule two and table 4.12 (NFR-MT-1): the OpenAPI document the code generates
(`app.openapi()`, the one the service serves) is compared with the contract file
docs/api/openapi.yaml, item by item.

The two documents are first brought to one form. A `$ref` is followed to what it names, in either
document. A nullable field is written by the generator as `anyOf` with a `null` branch and by the
contract as a `null` type or a `null` among the enumeration's values: null is left out of every
enumeration, so the two compare as the same.

What is compared:

- the document's `openapi` version, and the title and version under `info`;
- the names of the tags at the top level, in their order;
- the security schemes under components, all but their descriptions;
- each operation's name (`operationId`), its tags, its `security` list, and the contract's
  extensions `x-internal` and `x-requirements`;
- each operation's parameters in the path and the query: name, place and whether required, and
  the form and the default of each one's schema;
- each operation's header parameters, the same way, and the form of each one's schema;
- each operation's status codes, and the schema of each response the code declares;
- the headers of each response of each operation: their names, and the form of each one's schema;
- each request body: whether required, its schema, and that schema's required fields;
- every object schema of the contract, and no object schema besides them;
- every object schema's properties, and the values of every enumeration in them (in a property,
  in its `anyOf` or `oneOf` branches, or in an array's items);
- every object schema's required fields, its `additionalProperties`, and what it says of the
  whole object (`oneOf`, `anyOf`, `allOf`, `dependentRequired`, `if` and `then`), as written;
- the form of every property: its type, format, pattern, bounds and whether it may be null, by
  the rules of form written above `form`; and its default;
- which object schemas and properties are marked deprecated.

What is not compared: the texts written for people (descriptions, summaries, titles, examples,
the tags' descriptions), and the servers list, which names an environment and not the interface.
Every keyword either document uses is in COMPARED or in LEFT_OUT with its reason, by the kind of
object it is used in, so that a new kind of statement in either document is decided before the
comparison passes (`test_every_keyword_of_both_documents_is_compared_or_left_out_with_a_reason`).

A difference the two documents have on purpose is named in ON_PURPOSE with the reason."""

import json
from collections import defaultdict

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.adapters.store import CheckRecord
from backend.api import document, models
from backend.main import create_app
from backend.pipeline.pipeline import Pipeline
from backend.settings import Settings
from backend.times import iso

from .conftest import (
    SPEC,
    FakeScheduler,
    FakeVerifier,
    ReadingStub,
    auth,
    make_store,
    still_clock,
)

APP = create_app(verifier=FakeVerifier())
GENERATED = APP.openapi()
METHODS = ("get", "put", "post", "delete", "patch", "options", "head")

# A difference found below that the two documents have on purpose, and why.
ON_PURPOSE: dict[str, str] = {}


def follow(doc: dict, node):
    """`node`, or what its `$ref` names in `doc` (`#/components/...`), until it is no reference."""
    while isinstance(node, dict) and "$ref" in node:
        target = doc
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        node = target
    return node


def operations(doc: dict) -> dict[str, dict]:
    """Every operation by "METHOD /path", with the parameters of its path added to its own."""
    found = {}
    for path, item in doc["paths"].items():
        for method in METHODS:
            if method in item:
                operation = dict(item[method])
                operation["parameters"] = item.get("parameters", []) + item[method].get(
                    "parameters", []
                )
                found[f"{method.upper()} {path}"] = operation
    return found


def parameters(doc: dict, operation: dict, places: tuple[str, ...]) -> set[tuple]:
    """(name, place, required) of each parameter of `operation` in one of `places`."""
    found = set()
    for parameter in operation["parameters"]:
        parameter = follow(doc, parameter)
        if parameter["in"] in places:
            found.add((parameter["name"], parameter["in"], parameter.get("required", False)))
    return found


def schema_name(doc: dict, holder: dict) -> str | None:
    """The name of the schema of a request body's or a response's JSON content, if it has one."""
    schema = follow(doc, holder).get("content", {}).get("application/json", {}).get("schema")
    if schema is None:
        return None
    return schema["$ref"].rsplit("/", 1)[-1] if "$ref" in schema else json.dumps(schema)


def request_body(doc: dict, operation: dict) -> tuple | None:
    """(required, schema name) of the operation's request body; None when it takes none."""
    if "requestBody" not in operation:
        return None
    body = follow(doc, operation["requestBody"])
    return body.get("required", False), schema_name(doc, body)


def status_codes(operation: dict) -> set[str]:
    return {str(code) for code in operation["responses"]}


def responses(doc: dict, operation: dict) -> dict[str, str | None]:
    """The schema name of each response of the operation, by its status code."""
    return {
        str(code): schema_name(doc, response) for code, response in operation["responses"].items()
    }


def schema(doc: dict, name: str) -> dict:
    return follow(doc, doc["components"]["schemas"][name])


def object_schemas(doc: dict) -> set[str]:
    """The names of the component schemas that describe an object."""
    return {name for name in doc["components"]["schemas"] if "properties" in schema(doc, name)}


def branches(doc: dict, node: dict) -> list[dict]:
    """The schemas a value may match: `node` itself, or each branch of its `anyOf` or `oneOf`."""
    node = follow(doc, node)
    for key in ("anyOf", "oneOf"):
        if key in node:
            return [b for branch in node[key] for b in branches(doc, branch)]
    return [node]


def enumeration(doc: dict, node: dict) -> set[str]:
    """The values a property's enumerations allow, null left out, each written as JSON."""
    values = set()
    for branch in branches(doc, node):
        if branch.get("type") == "array" and "items" in branch:
            values |= enumeration(doc, branch["items"])
        allowed = branch.get("enum", []) + ([branch["const"]] if "const" in branch else [])
        values |= {json.dumps(value) for value in allowed if value is not None}
    return values


# ---- the form of a property
#
# The rules of form: each says how the generator and the contract write one same thing.
#
# 1. A reference to a schema that is not an object (PostId, Hex64, Score100) is followed: the
#    contract names these, the generator writes them in place. A reference to an object schema
#    stays its name, since each object schema is compared on its own.
# 2. An `allOf` of one schema is that schema: the contract writes it so as to give a reference a
#    description of its own.
# 3. Null: the contract writes a `null` type or a `null` among the enumeration's values, the
#    generator a `null` branch of `anyOf`; the contract writes `oneOf` where the generator writes
#    `anyOf`. Their branches are a null and one schema, which no value matches both, so the two
#    keywords allow the same values. Each form becomes "may be null" and the other branches.
# 4. A bound is a number: the generator writes 0 as 0.0, the contract as 0.
# 5. The enumeration's values are compared above (`enumeration`), and the texts for people are
#    not compared, so neither is part of a form.

FORM_KEYWORDS = (
    "format",
    "pattern",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
)


def unwrapped(doc: dict, node: dict) -> dict:
    """Rules one and two: the schema a property's schema stands for."""
    while True:
        if "$ref" in node:
            target = follow(doc, node)
            if "properties" in target:
                return {"object": node["$ref"].rsplit("/", 1)[-1]}
            node = target
        elif len(node.get("allOf", [])) == 1:
            node = node["allOf"][0]
        else:
            return node


def bound(value):
    """Rule four: a whole number written as a float is that whole number."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def form(doc: dict, node: dict) -> tuple[bool, list[str]]:
    """(may be null, the forms of the other branches, each written as JSON) of a schema."""
    node = unwrapped(doc, node)
    for key in ("anyOf", "oneOf"):
        if key in node:
            parts = [form(doc, branch) for branch in node[key]]
            nullable = any(may_be_null for may_be_null, _ in parts)
            return nullable, sorted(shape for _, shapes in parts for shape in shapes)
    types = node.get("type", [])
    types = types if isinstance(types, list) else [types]
    nullable = "null" in types or None in node.get("enum", [])
    shape = {key: bound(node[key]) for key in FORM_KEYWORDS if key in node}
    if "object" in node:
        shape["object"] = node["object"]
    if "items" in node:
        shape["items"] = form(doc, node["items"])
    others = [kind for kind in types if kind != "null"]
    if others:
        shape["type"] = others
    if not shape:
        return nullable, []
    return nullable, [json.dumps(shape, sort_keys=True)]


def header_parameter_forms(doc: dict, operation: dict) -> dict[str, tuple]:
    """The form of the schema of each header parameter of `operation`, by the header's name."""
    found = {}
    for parameter in operation["parameters"]:
        parameter = follow(doc, parameter)
        if parameter["in"] == "header":
            found[parameter["name"]] = form(doc, parameter["schema"])
    return found


def response_headers(doc: dict, operation: dict) -> dict[str, dict[str, tuple]]:
    """The form of the schema of each header of each response of `operation`, by the header's
    name, by the response's status code."""
    found = {}
    for code, response in operation["responses"].items():
        headers = follow(doc, response).get("headers", {})
        found[str(code)] = {
            name: form(doc, follow(doc, header)["schema"]) for name, header in headers.items()
        }
    return found


def default(doc: dict, node: dict) -> str:
    """The default a schema states, written as JSON, or "none" when it states none."""
    node = unwrapped(doc, node)
    return json.dumps(node["default"]) if "default" in node else "none"


def parameter_schemas(doc: dict, operation: dict) -> dict[str, tuple]:
    """(the form, the default) of the schema of each path and query parameter of `operation`, by
    the parameter's place and name."""
    found = {}
    for parameter in operation["parameters"]:
        parameter = follow(doc, parameter)
        if parameter["in"] in ("path", "query"):
            node = parameter["schema"]
            found[f"{parameter['in']} {parameter['name']}"] = (form(doc, node), default(doc, node))
    return found


def without_descriptions(schemes: dict) -> dict:
    """The security schemes with their descriptions, texts for people, left out."""
    return {
        name: {key: value for key, value in scheme.items() if key != "description"}
        for name, scheme in schemes.items()
    }


# What a schema says of the whole object, compared as written.
WHOLE_OBJECT_KEYWORDS = ("oneOf", "anyOf", "allOf", "dependentRequired", "if", "then")


def outside_purpose(differences: list[str]) -> list[str]:
    return [difference for difference in differences if difference not in ON_PURPOSE]


CONTRACT_OPERATIONS = operations(SPEC)
GENERATED_OPERATIONS = operations(GENERATED)


# ---- the comparisons: each gives its differences, one sentence each


def parameter_differences(key: str, places: tuple[str, ...] = ("path", "query")) -> list[str]:
    contract = parameters(SPEC, CONTRACT_OPERATIONS[key], places)
    generated = parameters(GENERATED, GENERATED_OPERATIONS[key], places)
    if contract == generated:
        return []
    return [f"{key} {'/'.join(places)}: contract {sorted(contract)}, code {sorted(generated)}"]


def header_parameter_differences(key: str) -> list[str]:
    """The schema of each header parameter has the contract's form."""
    contract = header_parameter_forms(SPEC, CONTRACT_OPERATIONS[key])
    generated = header_parameter_forms(GENERATED, GENERATED_OPERATIONS[key])
    return [
        f"{key} header {name} form: contract {contract[name]}, code {generated[name]}"
        for name in sorted(set(contract) & set(generated))
        if contract[name] != generated[name]
    ]


def response_header_differences(key: str) -> list[str]:
    """Each response declares the contract's headers, no other, each with the contract's form."""
    contract = response_headers(SPEC, CONTRACT_OPERATIONS[key])
    generated = response_headers(GENERATED, GENERATED_OPERATIONS[key])
    differences = []
    for code in sorted(set(contract) | set(generated)):
        wanted, made = contract.get(code, {}), generated.get(code, {})
        if set(wanted) != set(made):
            differences.append(
                f"{key} {code} headers: contract only {sorted(set(wanted) - set(made))}, "
                f"code only {sorted(set(made) - set(wanted))}"
            )
        for name in sorted(set(wanted) & set(made)):
            if wanted[name] != made[name]:
                differences.append(
                    f"{key} {code} header {name} form: contract {wanted[name]}, code {made[name]}"
                )
    return differences


def status_code_differences(key: str) -> list[str]:
    contract = status_codes(CONTRACT_OPERATIONS[key])
    generated = status_codes(GENERATED_OPERATIONS[key])
    if contract == generated:
        return []
    return [
        f"{key} status codes: contract only {sorted(contract - generated)}, "
        f"code only {sorted(generated - contract)}"
    ]


def request_body_differences(key: str) -> list[str]:
    contract = request_body(SPEC, CONTRACT_OPERATIONS[key])
    generated = request_body(GENERATED, GENERATED_OPERATIONS[key])
    if contract != generated:
        return [f"{key} request body: contract {contract}, code {generated}"]
    if contract is None:
        return []
    name = contract[1]
    wanted = set(schema(SPEC, name).get("required", []))
    made = set(schema(GENERATED, name).get("required", []))
    if wanted == made:
        return []
    return [f"{name} required: contract {sorted(wanted)}, code {sorted(made)}"]


def response_differences(key: str) -> list[str]:
    """The responses the code declares: each is one of the contract's, with its schema."""
    contract = responses(SPEC, CONTRACT_OPERATIONS[key])
    generated = responses(GENERATED, GENERATED_OPERATIONS[key])
    return [
        f"{key} {code}: contract {contract.get(code, 'no such response')}, code {name}"
        for code, name in generated.items()
        if contract.get(code, "no such response") != name
    ]


def missing_schema_differences() -> list[str]:
    missing = sorted(object_schemas(SPEC) - object_schemas(GENERATED))
    return [f"{name} is not generated" for name in missing]


def extra_schema_differences() -> list[str]:
    extra = sorted(object_schemas(GENERATED) - object_schemas(SPEC))
    return [f"{name} is not in the contract" for name in extra]


def property_differences(name: str) -> list[str]:
    wanted = schema(SPEC, name)["properties"]
    made = schema(GENERATED, name).get("properties", {})
    differences = []
    if set(wanted) != set(made):
        differences.append(
            f"{name} properties: contract only {sorted(set(wanted) - set(made))}, "
            f"code only {sorted(set(made) - set(wanted))}"
        )
    for field in sorted(set(wanted) & set(made)):
        allowed = enumeration(SPEC, wanted[field])
        given = enumeration(GENERATED, made[field])
        if allowed != given:
            differences.append(f"{name}.{field}: contract {sorted(allowed)}, code {sorted(given)}")
    return differences


def required_differences(name: str) -> list[str]:
    wanted = set(schema(SPEC, name).get("required", []))
    made = set(schema(GENERATED, name).get("required", []))
    if wanted == made:
        return []
    return [f"{name} required: contract {sorted(wanted)}, code {sorted(made)}"]


def form_differences(name: str) -> list[str]:
    wanted = schema(SPEC, name)["properties"]
    made = schema(GENERATED, name).get("properties", {})
    differences = []
    for field in sorted(set(wanted) & set(made)):
        contract = form(SPEC, wanted[field])
        generated = form(GENERATED, made[field])
        if contract != generated:
            differences.append(f"{name}.{field} form: contract {contract}, code {generated}")
    return differences


def document_differences() -> list[str]:
    """The OpenAPI version, and the title and version under `info`."""
    differences = []
    if SPEC["openapi"] != GENERATED["openapi"]:
        differences.append(f"openapi: contract {SPEC['openapi']}, code {GENERATED['openapi']}")
    for key in ("title", "version"):
        wanted, made = SPEC["info"].get(key), GENERATED["info"].get(key)
        if wanted != made:
            differences.append(f"info.{key}: contract {wanted}, code {made}")
    return differences


def tag_differences() -> list[str]:
    """The names of the tags at the top level, in their order."""
    wanted = [tag["name"] for tag in SPEC.get("tags", [])]
    made = [tag["name"] for tag in GENERATED.get("tags", [])]
    if wanted == made:
        return []
    return [f"tags: contract {wanted}, code {made}"]


def security_scheme_differences() -> list[str]:
    wanted = without_descriptions(SPEC["components"].get("securitySchemes", {}))
    made = without_descriptions(GENERATED["components"].get("securitySchemes", {}))
    if wanted == made:
        return []
    return [f"security schemes: contract {wanted}, code {made}"]


def operation_field_differences(key: str) -> list[str]:
    """The operation's name, tags and `security` list, and the contract's two extensions; an
    operation without `x-internal` is not internal."""
    contract, generated = CONTRACT_OPERATIONS[key], GENERATED_OPERATIONS[key]
    differences = []
    for field in ("operationId", "tags", "security", "x-internal", "x-requirements"):
        wanted, made = contract.get(field), generated.get(field)
        if field == "x-internal":
            wanted, made = wanted or False, made or False
        if wanted != made:
            differences.append(f"{key} {field}: contract {wanted}, code {made}")
    return differences


def parameter_schema_differences(key: str) -> list[str]:
    """The form and the default of the schema of each path and query parameter."""
    contract = parameter_schemas(SPEC, CONTRACT_OPERATIONS[key])
    generated = parameter_schemas(GENERATED, GENERATED_OPERATIONS[key])
    return [
        f"{key} {name} schema: contract {contract[name]}, code {generated[name]}"
        for name in sorted(set(contract) & set(generated))
        if contract[name] != generated[name]
    ]


def additional_properties_differences(name: str) -> list[str]:
    wanted = schema(SPEC, name).get("additionalProperties", "not written")
    made = schema(GENERATED, name).get("additionalProperties", "not written")
    if wanted == made:
        return []
    return [f"{name} additionalProperties: contract {wanted}, code {made}"]


def whole_object_differences(name: str) -> list[str]:
    """What the schema says of the whole object, each keyword as written."""
    wanted, made = schema(SPEC, name), schema(GENERATED, name)
    return [
        f"{name} {keyword}: contract {wanted.get(keyword)}, code {made.get(keyword)}"
        for keyword in WHOLE_OBJECT_KEYWORDS
        if wanted.get(keyword) != made.get(keyword)
    ]


def default_differences(name: str) -> list[str]:
    wanted = schema(SPEC, name)["properties"]
    made = schema(GENERATED, name).get("properties", {})
    differences = []
    for field in sorted(set(wanted) & set(made)):
        contract, generated = default(SPEC, wanted[field]), default(GENERATED, made[field])
        if contract != generated:
            differences.append(f"{name}.{field} default: contract {contract}, code {generated}")
    return differences


def deprecated_differences(name: str) -> list[str]:
    """Whether the object and each of its properties are marked deprecated. A property's mark
    sits on the property itself, beside any reference, in both documents."""
    wanted, made = schema(SPEC, name), schema(GENERATED, name)
    nodes = [(name, wanted, made)] + [
        (f"{name}.{field}", wanted["properties"][field], made["properties"][field])
        for field in sorted(set(wanted["properties"]) & set(made.get("properties", {})))
    ]
    differences = []
    for label, contract_node, generated_node in nodes:
        contract = contract_node.get("deprecated", False)
        generated = generated_node.get("deprecated", False)
        if contract != generated:
            differences.append(f"{label} deprecated: contract {contract}, code {generated}")
    return differences


def every_difference() -> list[str]:
    found = document_differences() + tag_differences() + security_scheme_differences()
    found += missing_schema_differences() + extra_schema_differences()
    for key in sorted(CONTRACT_OPERATIONS):
        found += operation_field_differences(key)
        found += parameter_differences(key)
        found += parameter_schema_differences(key)
        found += parameter_differences(key, ("header",))
        found += header_parameter_differences(key)
        found += status_code_differences(key)
        found += request_body_differences(key)
        found += response_differences(key)
        found += response_header_differences(key)
    for name in sorted(object_schemas(SPEC) & object_schemas(GENERATED)):
        found += property_differences(name)
        found += required_differences(name)
        found += additional_properties_differences(name)
        found += whole_object_differences(name)
        found += form_differences(name)
        found += default_differences(name)
        found += deprecated_differences(name)
    return found


# ---- every keyword of both documents, by the kind of object it is used in

TEXT_FOR_PEOPLE = "a text written for people"

# The keywords the comparison above covers. A `$ref` is followed to what it names; a component
# that holds what a `$ref` names is compared where it is named.
COMPARED: dict[str, set[str]] = {
    "document": {"openapi", "info", "tags", "paths", "components"},
    "info": {"title", "version"},
    "tag": {"name"},
    "components": {"schemas", "parameters", "headers", "responses", "securitySchemes"},
    "path item": {*METHODS, "parameters"},
    "operation": {
        "operationId",
        "tags",
        "security",
        "x-internal",
        "x-requirements",
        "parameters",
        "requestBody",
        "responses",
    },
    "parameter": {"$ref", "name", "in", "required", "schema"},
    "request body": {"required", "content"},
    "response": {"$ref", "content", "headers"},
    "header": {"$ref", "schema"},
    "media type": {"schema"},
    "schema": {
        "$ref",
        "type",
        "properties",
        "required",
        "items",
        "enum",
        "default",
        "additionalProperties",
        "oneOf",
        "allOf",
        "dependentRequired",
        "if",
        "then",
        "deprecated",
        *FORM_KEYWORDS,
    },
    "security scheme": {"type", "scheme", "bearerFormat", "openIdConnectUrl"},
}

# The keywords the comparison leaves out, each with its reason.
LEFT_OUT: dict[str, dict[str, str]] = {
    "document": {"servers": "it names an environment (local development), not the interface"},
    "info": {"summary": TEXT_FOR_PEOPLE, "description": TEXT_FOR_PEOPLE},
    "tag": {"description": TEXT_FOR_PEOPLE},
    "components": {"examples": "the examples are texts written for people"},
    "operation": {"summary": TEXT_FOR_PEOPLE, "description": TEXT_FOR_PEOPLE},
    "parameter": {"description": TEXT_FOR_PEOPLE},
    "response": {"description": TEXT_FOR_PEOPLE},
    "header": {"description": TEXT_FOR_PEOPLE},
    "media type": {"examples": TEXT_FOR_PEOPLE},
    "schema": {
        "description": TEXT_FOR_PEOPLE,
        "title": TEXT_FOR_PEOPLE,
        "examples": TEXT_FOR_PEOPLE,
        "anyOf": (
            "the generator's anyOf against the contract's oneOf: rule three of the rules of form "
            "makes the two one, and `form` and `enumeration` read the branches of either"
        ),
        "const": (
            "a const against an enumeration of one value: `enumeration` reads both as the same "
            "values"
        ),
    },
    "security scheme": {"description": TEXT_FOR_PEOPLE},
}


def keywords(doc: dict) -> dict[str, set[str]]:
    """Every keyword `doc` uses, by the kind of object it is used in. A `$ref` is not followed
    here: what it names is a component, and every component is walked."""
    found: dict[str, set[str]] = defaultdict(set)

    def walk_schema(node) -> None:
        if not isinstance(node, dict):
            return
        found["schema"] |= set(node)
        for key in ("items", "if", "then", "additionalProperties"):
            walk_schema(node.get(key))
        for key in ("anyOf", "oneOf", "allOf"):
            for branch in node.get(key, []):
                walk_schema(branch)
        for branch in node.get("properties", {}).values():
            walk_schema(branch)

    def walk_media_type(node: dict) -> None:
        found["media type"] |= set(node)
        walk_schema(node.get("schema"))

    def walk_header(node: dict) -> None:
        found["header"] |= set(node)
        walk_schema(node.get("schema"))

    def walk_parameter(node: dict) -> None:
        found["parameter"] |= set(node)
        walk_schema(node.get("schema"))

    def walk_response(node: dict) -> None:
        found["response"] |= set(node)
        for header in node.get("headers", {}).values():
            walk_header(header)
        for media_type in node.get("content", {}).values():
            walk_media_type(media_type)

    def walk_operation(node: dict) -> None:
        found["operation"] |= set(node)
        for parameter in node.get("parameters", []):
            walk_parameter(parameter)
        if "requestBody" in node:
            found["request body"] |= set(node["requestBody"])
            for media_type in node["requestBody"].get("content", {}).values():
                walk_media_type(media_type)
        for response in node["responses"].values():
            walk_response(response)

    found["document"] |= set(doc)
    found["info"] |= set(doc["info"])
    for tag in doc.get("tags", []):
        found["tag"] |= set(tag)
    components = doc.get("components", {})
    found["components"] |= set(components)
    for node in components.get("schemas", {}).values():
        walk_schema(node)
    for node in components.get("parameters", {}).values():
        walk_parameter(node)
    for node in components.get("headers", {}).values():
        walk_header(node)
    for node in components.get("responses", {}).values():
        walk_response(node)
    for node in components.get("securitySchemes", {}).values():
        found["security scheme"] |= set(node)
    for item in doc["paths"].values():
        found["path item"] |= set(item)
        for parameter in item.get("parameters", []):
            walk_parameter(parameter)
        for method in METHODS:
            if method in item:
                walk_operation(item[method])
    return found


# ---- the tests


def test_the_two_documents_have_the_same_operations():
    assert sorted(GENERATED_OPERATIONS) == sorted(CONTRACT_OPERATIONS)


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_operation_takes_the_contracts_path_and_query_parameters(key):
    assert outside_purpose(parameter_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_operation_takes_the_contracts_header_parameters(key):
    """The two optional headers of the clients (4.1.3, table 4.10), on every operation."""
    assert outside_purpose(parameter_differences(key, ("header",))) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_header_parameter_has_the_contracts_form(key):
    """Type and bounds of the two headers, by the rules of form. The service never validates
    them; this compares what the document says of them."""
    assert outside_purpose(header_parameter_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_operation_has_the_contracts_status_codes(key):
    """Every error answer of the contract is declared, and no answer the service never sends,
    such as the framework's own 422 for a request it refuses (the service answers that 400)."""
    assert outside_purpose(status_code_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_request_body_is_the_contracts_with_its_required_fields(key):
    assert outside_purpose(request_body_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_response_the_code_declares_has_the_contracts_schema(key):
    assert outside_purpose(response_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_response_declares_the_contracts_headers(key):
    """Retry-After on every 429 and 503, Location and Retry-After on the 202 of POST /checks, and
    no header the contract does not give, each by the rules of form."""
    assert outside_purpose(response_header_differences(key)) == []


def test_every_object_schema_of_the_contract_is_generated():
    assert outside_purpose(missing_schema_differences()) == []


def test_the_code_generates_no_object_schema_the_contract_lacks():
    assert outside_purpose(extra_schema_differences()) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_schema_has_the_contracts_properties_and_enumerations(name):
    assert outside_purpose(property_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_schema_has_the_contracts_required_fields(name):
    """A field the contract requires in a response is one a client may count on being given."""
    assert outside_purpose(required_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_property_has_the_contracts_form(name):
    """Type, format, pattern, bounds and null, by the rules of form."""
    assert outside_purpose(form_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_property_has_the_contracts_default(name):
    """A default where the contract writes one, with its value, and none elsewhere."""
    assert outside_purpose(default_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_schema_and_property_is_deprecated_where_the_contract_says_and_nowhere_else(name):
    """AuditDay.leaves_before, always 0 since each day has a tree of its own (4.1.8.7), stays
    because a version of the contract only adds fields (4.1.3.8); both documents mark it
    deprecated, and nothing else."""
    assert outside_purpose(deprecated_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_only_the_request_bodies_say_additional_properties_false(name):
    """The contract writes it on the five request bodies only: an answer may gain a field within
    a major version, and a client ignores a field it does not know (4.1.3)."""
    assert outside_purpose(additional_properties_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_schema_says_what_the_contract_says_of_the_whole_object(name):
    """CheckRequest: exactly one of url and text, and page_text only beside a url. Check: each
    status comes with its field."""
    assert outside_purpose(whole_object_differences(name)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_path_and_query_parameter_has_the_contracts_form_and_default(key):
    assert outside_purpose(parameter_schema_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_operation_has_the_contracts_name_tags_security_and_extensions(key):
    assert outside_purpose(operation_field_differences(key)) == []


def test_the_document_has_the_contracts_version_title_and_api_version():
    assert outside_purpose(document_differences()) == []


def test_the_tags_are_the_contracts_in_its_order():
    assert outside_purpose(tag_differences()) == []


def test_the_security_schemes_are_the_contracts():
    assert outside_purpose(security_scheme_differences()) == []


# The `security` list a route declares, by the dependency through which it takes a token
# (api/routes.py): the optional identity, the required one, or Cloud Scheduler's check.
TOKEN_OF_DEPENDENCY = {
    "identity": document.OPTIONAL_TOKEN,
    "signed_in": document.REQUIRED_TOKEN,
    "scheduled": document.SCHEDULER_TOKEN,
}


def token_taken(route: APIRoute) -> list[dict]:
    """The `security` list of the token `route` takes, read from its own dependencies: no
    dependency that reads a token is NO_TOKEN."""
    taken = [
        TOKEN_OF_DEPENDENCY[dependency.call.__name__]
        for dependency in route.dependant.dependencies
        if dependency.call.__name__ in TOKEN_OF_DEPENDENCY
    ]
    assert len(taken) <= 1, route.path
    return taken[0] if taken else document.NO_TOKEN


def test_each_route_declares_the_security_of_the_token_it_takes():
    """The declaration cannot drift from the code: a route that takes the optional identity
    declares the optional token, one that takes the required identity the required token, one
    behind the scheduler's check the scheduler's token, and one that takes none no token."""
    routes = [route for route in APP.routes if isinstance(route, APIRoute)]
    assert len(routes) == len(GENERATED_OPERATIONS)
    for route in routes:
        for method in route.methods:
            declared = GENERATED["paths"][route.path][method.lower()]["security"]
            assert declared == token_taken(route), f"{method} {route.path}"


def test_every_keyword_is_either_compared_or_left_out():
    """No keyword is in both lists of one kind of object."""
    assert {kind: COMPARED[kind] & set(LEFT_OUT.get(kind, {})) for kind in COMPARED} == {
        kind: set() for kind in COMPARED
    }
    assert set(LEFT_OUT) <= set(COMPARED)


@pytest.mark.parametrize("doc", [SPEC, GENERATED], ids=["contract", "code"])
def test_every_keyword_of_both_documents_is_compared_or_left_out_with_a_reason(doc):
    """A keyword in neither list is a statement of the document the comparison has not been
    taught to look at: decide it, compare it or leave it out with its reason, before this
    passes."""
    undecided = {
        kind: sorted(used - COMPARED.get(kind, set()) - set(LEFT_OUT.get(kind, {})))
        for kind, used in keywords(doc).items()
    }
    assert {kind: words for kind, words in undecided.items() if words} == {}


def test_every_difference_on_purpose_is_still_a_difference():
    """An entry of ON_PURPOSE whose difference is gone is removed with it."""
    found = every_difference()
    assert [difference for difference in ON_PURPOSE if difference not in found] == []


def test_null_is_left_out_of_the_enumerations_of_both_forms():
    """The generator's nullable form and the contract's compare as the same."""
    generated = {"anyOf": [{"enum": ["real", "fake"], "type": "string"}, {"type": "null"}]}
    contract = {"type": ["string", "null"], "enum": ["real", "fake", None]}
    assert enumeration({}, generated) == enumeration({}, contract) == {'"real"', '"fake"'}


# ---- the rules of form, each on the two ways of writing one thing


def test_rule_one_follows_a_named_string_and_keeps_an_object_by_its_name():
    doc = {
        "components": {
            "schemas": {
                "Hex64": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "Score": {"type": "object", "properties": {"band": {"type": "string"}}},
            }
        }
    }
    named = {"$ref": "#/components/schemas/Hex64"}
    in_place = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    assert form(doc, named) == form(doc, in_place)
    assert form(doc, {"$ref": "#/components/schemas/Score"}) == (False, ['{"object": "Score"}'])


def test_rule_two_reads_an_all_of_of_one_schema_as_that_schema():
    contract = {"allOf": [{"type": "integer", "minimum": 0}], "description": "A count."}
    assert form({}, contract) == form({}, {"type": "integer", "minimum": 0})


def test_rule_three_reads_the_three_ways_of_writing_null_as_one():
    by_type = {"type": ["integer", "null"], "minimum": 1}
    by_branch = {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]}
    by_one_of = {"oneOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]}
    by_enumeration = {"type": ["integer", "null"], "minimum": 1, "enum": [1, 2, None]}
    assert form({}, by_type) == form({}, by_branch) == form({}, by_one_of)
    assert form({}, by_enumeration) == form({}, by_type)
    assert form({}, by_type)[0] is True
    assert form({}, {"type": "integer", "minimum": 1})[0] is False


def test_rule_four_reads_a_whole_float_bound_as_the_whole_number():
    generated, contract = {"type": "integer", "minimum": 0.0}, {"type": "integer", "minimum": 0}
    assert form({}, generated) == form({}, contract)
    half, one = {"type": "number", "maximum": 0.5}, {"type": "number", "maximum": 1}
    assert form({}, half) != form({}, one)


# ---- what the service serves and answers, unchanged by its document


def test_the_document_the_service_serves_is_the_corrected_one(client):
    served = client.get("/openapi.json").json()
    assert served == client.app.openapi()
    assert "HTTPValidationError" not in json.dumps(served)
    for key, operation in operations(served).items():
        headers = parameters(served, operation, ("header",))
        assert headers == {
            ("X-Client-Version", "header", False),
            ("X-Client-Recognition-Failures", "header", False),
        }, key


def test_a_request_outside_the_contract_is_still_answered_400_invalid_request(client):
    url = "https://x.com/a/status/1845"
    for body in (
        {},
        {"url": url, "text": "both"},
        {"text": ""},
        {"url": url, "page_text": ""},
        {"url": None, "text": None},
    ):
        response = client.post("/checks", json=body)
        assert response.status_code == 400, body
        assert response.json()["code"] == "invalid_request"


def another_client(**settings) -> TestClient:
    """A service made as the `client` fixture makes one, with a store of its own and the given
    settings."""
    app = create_app(
        Settings(firebase_project_id="test", **settings),
        FakeVerifier(),
        store=make_store(),
        pipeline=Pipeline(reader=ReadingStub()),
        scheduler=FakeScheduler(),
        clock=still_clock(),
    )
    return TestClient(app)


SAMPLE_URL = "https://x.com/a/status/1845"
SAMPLE_TEXT = "From next month all city buses will be free on weekends."


def is_malformed(response) -> bool:
    """Whether `response` is the answer to a request outside the contract (4.1.3)."""
    return response.status_code == 400 and response.json() == {
        "code": "invalid_request",
        "message": "The request is malformed.",
        "reason": None,
        "retry_after": None,
    }


@pytest.mark.parametrize(
    "body",
    [
        {"url": None, "text": SAMPLE_TEXT},
        {"url": SAMPLE_URL, "text": None},
        {"url": SAMPLE_URL, "page_text": None},
        {"url": SAMPLE_URL, "text": None, "page_text": None},
        {"url": None, "text": SAMPLE_TEXT, "page_text": None},
    ],
)
def test_a_null_field_of_a_check_request_is_refused_and_the_field_left_out_served(client, body):
    """The contract gives url, text and page_text the type string, so a null in any of them, alone
    or with the others, is a request outside the contract (4.1.3); the same request with the null
    fields left out is served."""
    assert is_malformed(client.post("/checks", json=body))
    without = {key: value for key, value in body.items() if value is not None}
    assert another_client().post("/checks", json=without).status_code == 200


def test_a_check_request_of_three_nulls_is_refused(client):
    body = {"url": None, "text": None, "page_text": None}
    assert is_malformed(client.post("/checks", json=body))


# The six operations whose path names a post, each with a body the contract accepts.
POST_OPERATIONS = [
    ("GET", "/posts/{}", None),
    ("GET", "/posts/{}/history", None),
    ("GET", "/posts/{}/explanation", None),
    ("POST", "/posts/{}/vote", {"vote": "real"}),
    ("POST", "/posts/{}/feedback", {"helpful": True}),
    ("POST", "/posts/{}/reports", {"option": "other"}),
]
MALFORMED_POST_IDS = ["abc", "x:abc", "x:", "text:abc", "text:" + "A" * 64, "y:1845"]


@pytest.mark.parametrize(("method", "path", "body"), POST_OPERATIONS)
@pytest.mark.parametrize("post_id", MALFORMED_POST_IDS)
def test_a_post_id_outside_the_contracts_pattern_is_refused(client, method, path, body, post_id):
    """The path parameter post_id has the contract's PostId pattern: an ID of another form is a
    request outside the contract (4.1.3), like a malformed day."""
    response = client.request(method, path.format(post_id), json=body, headers=auth("tok-bob"))
    assert is_malformed(response)


@pytest.mark.parametrize(("method", "path", "body"), POST_OPERATIONS)
@pytest.mark.parametrize("post_id", ["x:7", "text:" + "0" * 64])
def test_a_post_id_of_the_contracts_form_that_names_no_post_is_still_not_found(
    client, method, path, body, post_id
):
    response = client.request(method, path.format(post_id), json=body, headers=auth("tok-bob"))
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_a_malformed_post_id_is_checked_after_the_token_and_with_the_body(client):
    """The framework reads the token (the route's dependencies) before it validates the path and
    the body: a missing or refused token is still 401 whatever the ID; a malformed ID with a body
    outside the contract is one 400."""
    assert client.post("/posts/abc/vote", json={"vote": "real"}).status_code == 401
    assert client.get("/posts/abc", headers=auth("tok-nobody")).status_code == 401
    assert is_malformed(client.post("/posts/abc/vote", json={"vote": "?"}, headers=auth("tok-bob")))


def test_a_malformed_post_id_is_refused_before_the_rate_limit_and_not_counted():
    """The routes count a request against its limit after the request is validated, so a
    malformed ID is answered 400 even once the limit is reached, and is not counted, as a body
    outside the contract is not (the API layer validates first, 4.1.3)."""
    client = another_client(reports_per_minute=1)
    assert client.post("/posts/abc/reports", json={"option": "other"}).status_code == 400
    assert client.post("/posts/x:7/reports", json={"option": "other"}).status_code == 404
    assert is_malformed(client.post("/posts/abc/reports", json={"option": "other"}))
    assert client.post("/posts/x:7/reports", json={"option": "other"}).status_code == 429


def test_an_answer_with_a_field_no_model_has_is_still_refused(client):
    """The answers' schemas leave `additionalProperties` out, but each model still refuses a field
    it does not have, so the service never sends one: the route answers 503 (FR-HS-9)."""
    with pytest.raises(ValidationError):
        models.Health.model_validate(
            {"status": "ok", "version": "v", "model_loaded": True, "extra": 1}
        )
    service = client.app.state.service
    service.health = lambda: {"status": "ok", "version": "v", "model_loaded": True, "extra": 1}
    response = TestClient(client.app, raise_server_exceptions=False).get("/health")
    assert response.status_code == 503
    assert "extra" not in response.text


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/checks", {"url": SAMPLE_URL, "override_gate": None}),
        ("/posts/x:1845/vote", {"vote": None}),
        ("/posts/x:1845/feedback", {"helpful": None}),
        ("/posts/x:1845/reports", {"option": None}),
        ("/posts/x:1845/reports", {"option": "other", "note": None}),
        ("/me/consent", {"version": None}),
    ],
)
def test_the_other_fields_of_the_request_bodies_are_still_refused_as_null(client, path, body):
    client.post("/checks", json={"url": SAMPLE_URL})
    response = client.post(path, json=body, headers=auth("tok-alice"))
    assert response.status_code == 400
    assert response.json() == {
        "code": "invalid_request",
        "message": "The request is malformed.",
        "reason": None,
        "retry_after": None,
    }


def test_a_recognition_header_that_is_no_count_is_still_ignored_and_the_request_served(client):
    events = client.app.state.service.metrics
    for value in ("abc", "0", "100", "1.5"):
        response = client.get("/health", headers={"X-Client-Recognition-Failures": value})
        assert response.status_code == 200, value
    assert events.snapshot().get("client_recognition_failures", 0) == 0


def test_a_running_check_still_sends_typical_seconds_though_the_model_gives_it_a_default(client):
    """The contract requires `stage` alone; the service sends `typical_seconds` on every running
    check, null until there are enough checks to give a median (4.1.3)."""
    service = client.app.state.service
    started = iso(service.now())
    running = CheckRecord("check-1", "x:1845", "running", started, started)
    service.store.put_check(running)
    progress = client.get("/checks/check-1").json()["progress"]
    assert progress == {"stage": "reading", "typical_seconds": None}
