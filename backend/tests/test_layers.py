"""The layers of figure 4.1 as packages, and the rule its caption states: "Dependencies point
downwards only: routes call the service, the service calls the pipeline and the store, modules are
called through their interfaces, and each external service is reached only through its adapter."

Top to bottom: `main` (the composition root), `api`, `service`, `pipeline`, `adapters`, and the
shared modules every layer may use (`settings`, `logs`, `metrics`, `times`, `rounding`). A module
imports from its own package and from the layers below it, never from one above.
"""

import ast
import pathlib

BACKEND = pathlib.Path(__file__).resolve().parents[1]
# Lowest first: a module may import from a layer of the same or a lower rank.
RANK = {"shared": 0, "adapters": 1, "pipeline": 2, "service": 3, "api": 4, "main": 5}
SHARED = {"settings", "logs", "metrics", "times", "rounding"}
# The service has no HTTP; modules are reached through the pipeline; each external service only
# through its adapter (and the identity providers through the API layer's verifiers).
HTTP = ("api/", "main.py")
CROWD = ("pipeline/",)
EXTERNAL = ("adapters/", "api/verifier.py")


def sources() -> list[pathlib.Path]:
    """Every module of the backend but its tests and the package's own __init__.py."""
    return sorted(
        path
        for path in BACKEND.rglob("*.py")
        if not {"tests", "__pycache__"} & set(path.relative_to(BACKEND).parts)
        and path != BACKEND / "__init__.py"
    )


def where(path: pathlib.Path) -> str:
    return path.relative_to(BACKEND).as_posix()


def module_name(path: pathlib.Path) -> str:
    parts = ["backend", *path.relative_to(BACKEND).with_suffix("").parts]
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path: pathlib.Path) -> list[tuple[int, str]]:
    """(line, absolute module name) of every import in the file, at any depth, relative ones
    resolved; in `from package import name`, each name counts as `package.name`."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    own = module_name(path)
    package = own if path.name == "__init__.py" else own.rpartition(".")[0]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                prefix = ".".join(base + ([node.module] if node.module else []))
            else:
                prefix = node.module or ""
            if node.module is None or prefix == "backend":
                found += [(node.lineno, f"{prefix}.{alias.name}") for alias in node.names]
            else:
                found.append((node.lineno, prefix))
    return found


def layer(module: str) -> str | None:
    """The layer of a `backend.*` module, or None for one that belongs to no layer."""
    parts = module.split(".")
    if len(parts) < 2:
        return None
    if parts[1] in SHARED:
        return "shared"
    if parts[1] in RANK and parts[1] != "shared":
        return parts[1]
    return None


def allowed_places(top: str) -> tuple[str, ...] | None:
    """Where a third-party package may be imported, or None when anywhere may."""
    if top in ("fastapi", "starlette"):
        return HTTP
    if top == "crowd":
        return CROWD
    if top in ("firebase_admin", "google", "web3") or top.startswith("eth_"):
        return EXTERNAL
    return None


def test_every_module_belongs_to_a_layer():
    stray = [where(path) for path in sources() if layer(module_name(path)) is None]
    assert stray == [], f"modules outside the layers of figure 4.1: {stray}"


def test_dependencies_point_downwards_only():
    wrong = []
    for path in sources():
        own = layer(module_name(path))
        for line, target in imports(path):
            if target != "backend" and not target.startswith("backend."):
                continue
            theirs = layer(target)
            if theirs is None:
                wrong.append(f"{where(path)}:{line} imports {target}, which is in no layer")
            elif own is not None and RANK[theirs] > RANK[own]:
                wrong.append(f"{where(path)}:{line} ({own}) imports {target} ({theirs}): upwards")
    assert wrong == [], "\n".join(wrong)


def test_third_party_packages_are_imported_only_where_their_layer_is():
    wrong = []
    for path in sources():
        name = where(path)
        for line, target in imports(path):
            places = allowed_places(target.split(".")[0])
            if places is None:
                continue
            inside = any(
                name.startswith(place) if place.endswith("/") else name == place for place in places
            )
            if not inside:
                wrong.append(f"{name}:{line} imports {target}; only {', '.join(places)} may")
    assert wrong == [], "\n".join(wrong)
