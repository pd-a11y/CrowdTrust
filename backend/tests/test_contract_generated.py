"""System design 4.1.1 rule two and table 4.12 (NFR-MT-1): the OpenAPI document the code generates
(`app.openapi()`) is compared with the contract file docs/api/openapi.yaml, item by item.

The two documents are first brought to one form. A `$ref` is followed to what it names, in either
document. A nullable field is written by the generator as `anyOf` with a `null` branch and by the
contract as a `null` type or a `null` among the enumeration's values: null is left out of every
enumeration, so the two compare as the same. What is compared:

- each operation's parameters in the path and the query: name, place and whether required;
- each request body: whether required, its schema, and that schema's required fields;
- the schema of each success response the code declares;
- every object schema of the contract: its properties, and the values of every enumeration in
  them (in a property, in its `anyOf` or `oneOf` branches, or in an array's items);
- every object schema's required fields, but for a schema named in REQUIRED_DIFFERS.

Types, formats, patterns, bounds and descriptions are not compared. A difference the two documents
have on purpose is named in ON_PURPOSE with the reason."""

import json

import pytest

from backend.main import create_app

from .conftest import SPEC, FakeVerifier

GENERATED = create_app(verifier=FakeVerifier()).openapi()
METHODS = ("get", "put", "post", "delete", "patch", "options", "head")

# A difference found below that the two documents have on purpose, and why.
ON_PURPOSE: dict[str, str] = {}

# An object schema whose required fields differ in the code from the contract by a defect of the
# code that is not corrected yet, and that one difference as `required_differences` words it; its
# comparison is left out until the code is corrected.
REQUIRED_DIFFERS: dict[str, str] = {
    "Progress": "Progress required: contract ['stage'], code ['stage', 'typical_seconds']",
}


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


def success_responses(doc: dict, operation: dict) -> dict[str, str | None]:
    """The schema name of each 2xx response of the operation, by its status code."""
    return {
        str(code): schema_name(doc, response)
        for code, response in operation["responses"].items()
        if str(code).startswith("2")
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


def outside_purpose(differences: list[str]) -> list[str]:
    return [difference for difference in differences if difference not in ON_PURPOSE]


CONTRACT_OPERATIONS = operations(SPEC)
GENERATED_OPERATIONS = operations(GENERATED)


# ---- the comparisons: each gives its differences, one sentence each


def parameter_differences(key: str) -> list[str]:
    places = ("path", "query")
    contract = parameters(SPEC, CONTRACT_OPERATIONS[key], places)
    generated = parameters(GENERATED, GENERATED_OPERATIONS[key], places)
    if contract == generated:
        return []
    return [f"{key} parameters: contract {sorted(contract)}, code {sorted(generated)}"]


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


def success_response_differences(key: str) -> list[str]:
    """The success responses the code declares: each is one of the contract's, with its schema."""
    contract = success_responses(SPEC, CONTRACT_OPERATIONS[key])
    generated = success_responses(GENERATED, GENERATED_OPERATIONS[key])
    return [
        f"{key} {code}: contract {contract.get(code, 'no such response')}, code {name}"
        for code, name in generated.items()
        if contract.get(code, "no such response") != name
    ]


def missing_schema_differences() -> list[str]:
    missing = sorted(object_schemas(SPEC) - object_schemas(GENERATED))
    return [f"{name} is not generated" for name in missing]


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


def every_difference() -> list[str]:
    found = missing_schema_differences()
    for key in sorted(CONTRACT_OPERATIONS):
        found += parameter_differences(key)
        found += request_body_differences(key)
        found += success_response_differences(key)
    for name in sorted(object_schemas(SPEC) & object_schemas(GENERATED)):
        found += property_differences(name)
        found += required_differences(name)
    return found


# ---- the tests


def test_the_two_documents_have_the_same_operations():
    assert sorted(GENERATED_OPERATIONS) == sorted(CONTRACT_OPERATIONS)


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_operation_takes_the_contracts_path_and_query_parameters(key):
    assert outside_purpose(parameter_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_request_body_is_the_contracts_with_its_required_fields(key):
    assert outside_purpose(request_body_differences(key)) == []


@pytest.mark.parametrize("key", sorted(CONTRACT_OPERATIONS))
def test_each_success_response_the_code_declares_has_the_contracts_schema(key):
    assert outside_purpose(success_response_differences(key)) == []


def test_every_object_schema_of_the_contract_is_generated():
    assert outside_purpose(missing_schema_differences()) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC)))
def test_each_schema_has_the_contracts_properties_and_enumerations(name):
    assert outside_purpose(property_differences(name)) == []


@pytest.mark.parametrize("name", sorted(object_schemas(SPEC) - set(REQUIRED_DIFFERS)))
def test_each_schema_has_the_contracts_required_fields(name):
    """A field the contract requires in a response is one a client may count on being given."""
    assert outside_purpose(required_differences(name)) == []


def test_every_known_required_difference_is_the_one_named():
    """An entry of REQUIRED_DIFFERS names the one difference its schema has. Once the code is
    corrected the entry is removed, so that the comparison above runs again; and another
    difference of the same schema is not hidden behind it."""
    found = {name: required_differences(name) for name in REQUIRED_DIFFERS}
    assert found == {name: [difference] for name, difference in REQUIRED_DIFFERS.items()}


def test_every_difference_on_purpose_is_still_a_difference():
    """An entry of ON_PURPOSE whose difference is gone is removed with it."""
    found = every_difference()
    assert [difference for difference in ON_PURPOSE if difference not in found] == []


def test_null_is_left_out_of_the_enumerations_of_both_forms():
    """The generator's nullable form and the contract's compare as the same."""
    generated = {"anyOf": [{"enum": ["real", "fake"], "type": "string"}, {"type": "null"}]}
    contract = {"type": ["string", "null"], "enum": ["real", "fake", None]}
    assert enumeration({}, generated) == enumeration({}, contract) == {'"real"', '"fake"'}
