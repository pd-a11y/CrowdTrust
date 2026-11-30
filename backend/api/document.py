"""The OpenAPI document the service serves (4.1.1, rule two; table 4.12, NFR-MT-1): the one the
framework generates from the routes and the models, corrected in the four places where the
framework cannot say what the contract docs/api/openapi.yaml says. Everything else the routes
and the models declare themselves: each operation's name, tag, `security` list and the
contract's extensions (api/routes.py), and each schema's whole-object statements (api/models.py).

1. The framework gives every operation that takes a parameter or a body a 422 answer of its own,
   with two component schemas for it. The service never sends that answer: a request outside the
   contract is answered 400 invalid_request with the Error schema (api/errors.py). So that 422
   and its two schemas are removed; a 422 a route declares itself, the unreadable post of
   POST /checks, names the Error schema and stays.
2. Every operation takes the two optional headers of the clients (4.1.3, table 4.10): the client's
   version and its count of the posts it failed to recognise. The application reads them before
   any route (api/routes.py), so no route names them; they are added here, written once. They
   are not typed parameters of the routes, since the framework would then refuse a count that
   is not a whole number from 1 to 99, which B.13 says is ignored and the request served.
3. The answers that ask the client to wait, a 429 or a 503 and the 202 of POST /checks, declare
   the Retry-After header (api/routes.py), and the contract writes that header once, under
   components.headers. The framework builds no components.headers, so that one is added here.
4. Each route declares the contract's `security` list (api/routes.py). The framework builds
   components.securitySchemes only from its own security dependencies, which cannot say that a
   token is optional; the routes read the token themselves, so the two schemes are added here."""

from fastapi import FastAPI

# The framework's own validation answer and the schemas only it uses.
FRAMEWORK_ANSWER = "#/components/schemas/HTTPValidationError"
FRAMEWORK_SCHEMAS = ("HTTPValidationError", "ValidationError")

# The two headers, as the contract's components.parameters writes them.
CLIENT_HEADERS = {
    "ClientVersion": {
        "name": "X-Client-Version",
        "in": "header",
        "required": False,
        "description": "The client's version; its first 64 characters go to the log line (4.1.3).",
        "schema": {"type": "string"},
    },
    "ClientRecognitionFailures": {
        "name": "X-Client-Recognition-Failures",
        "in": "header",
        "required": False,
        "description": (
            "How many posts the client failed to recognise since its last answered request "
            "(table 4.10, B.13); any other value is ignored."
        ),
        "schema": {"type": "integer", "minimum": 1, "maximum": 99},
    },
}

# The header of the answers that ask the client to wait, as the contract's components.headers
# writes it, and the reference a response declares it by.
RESPONSE_HEADERS = {
    "RetryAfter": {
        "description": "Seconds to wait before trying again.",
        "schema": {"type": "integer", "minimum": 1},
    },
}
RETRY_AFTER = {"Retry-After": {"$ref": "#/components/headers/RetryAfter"}}

# Who may call an operation, the contract's `security` list of each, one kind per way a route
# takes its token (api/routes.py): none; an optional Firebase ID token (the `identity`
# dependency); a required one (`signed_in`); Cloud Scheduler's OIDC token (`scheduled`).
NO_TOKEN = [{}]
OPTIONAL_TOKEN = [{}, {"firebaseIdToken": []}]
REQUIRED_TOKEN = [{"firebaseIdToken": []}]
SCHEDULER_TOKEN = [{"schedulerOidc": []}]

# The two schemes the lists name, as the contract's components.securitySchemes writes them.
SECURITY_SCHEMES = {
    "firebaseIdToken": {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": (
            "Firebase ID token from the client SDK. The server verifies it on every request that "
            "carries it."
        ),
    },
    "schedulerOidc": {
        "type": "openIdConnect",
        "openIdConnectUrl": "https://accounts.google.com/.well-known/openid-configuration",
        "description": (
            "Google-signed OIDC token that Cloud Scheduler attaches, with this service's URL as "
            "the audience. Only the scheduler's service account is accepted (NFR-SC-5)."
        ),
    },
}

# The contract's tags, in its order; each route names its own (api/routes.py).
TAGS = ("checks", "posts", "votes", "account", "audit", "internal", "ops")

METHODS = ("get", "put", "post", "delete", "patch", "options", "head")


def each_operation(document: dict):
    """Every operation object of the document."""
    for item in document["paths"].values():
        for method in METHODS:
            if method in item:
                yield item[method]


def is_framework_answer(response: dict) -> bool:
    """Whether a response is the framework's validation answer (it names its own schema)."""
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    return schema.get("$ref") == FRAMEWORK_ANSWER


def remove_framework_answer(document: dict) -> None:
    """Removes the framework's 422 from every operation, and the two schemas it uses."""
    for operation in each_operation(document):
        answer = operation["responses"].get("422")
        if answer is not None and is_framework_answer(answer):
            del operation["responses"]["422"]
    schemas = document.get("components", {}).get("schemas", {})
    for name in FRAMEWORK_SCHEMAS:
        schemas.pop(name, None)


def add_client_headers(document: dict) -> None:
    """Adds the two optional headers to the components and to every operation's parameters."""
    document.setdefault("components", {}).setdefault("parameters", {}).update(CLIENT_HEADERS)
    for operation in each_operation(document):
        parameters = operation.setdefault("parameters", [])
        for name in CLIENT_HEADERS:
            parameters.append({"$ref": f"#/components/parameters/{name}"})


def add_response_headers(document: dict) -> None:
    """Adds the Retry-After header the responses name to the components."""
    document.setdefault("components", {}).setdefault("headers", {}).update(RESPONSE_HEADERS)


def add_security_schemes(document: dict) -> None:
    """Adds the two security schemes the operations' `security` lists name to the components."""
    document.setdefault("components", {}).setdefault("securitySchemes", {}).update(SECURITY_SCHEMES)


def contract_document(app: FastAPI) -> dict:
    """The framework's document for `app`, corrected as the module's header says."""
    document = FastAPI.openapi(app)
    remove_framework_answer(document)
    add_client_headers(document)
    add_response_headers(document)
    add_security_schemes(document)
    return document


def install(app: FastAPI) -> None:
    """The application serves the corrected document at its OpenAPI address. The framework keeps
    the document it built in `openapi_schema` and builds it once; so does this."""

    def openapi() -> dict:
        if app.openapi_schema is None:
            app.openapi_schema = contract_document(app)
        return app.openapi_schema

    app.openapi = openapi
