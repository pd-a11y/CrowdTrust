"""A stand-in for the part of `gcloud` that infra/06-monitoring.sh calls, over a JSON file of what
the project holds: log-based metrics, alert policies, notification channels, uptime checks and
budgets; and the SDK's own list of its components. tests/deploy/test_monitoring.py runs the script
against it.

    python fake_gcloud.py STATE CALLS ARG...

STATE is the JSON file of the project, read and written back; CALLS gets one JSON line per call
(the arguments as a list). Flags come as --name=value, as the script writes them. A command it
does not know succeeds and does nothing, as `services enable` does here. A `describe` of what is
missing, or a `create` of what exists, fails, which is the behaviour the script must not rely on
being otherwise. `monitoring uptime create` refuses a flag that takes a value and is given none,
as gcloud does.

Two environment variables make it misbehave, for the tests of what the script does then. Each
names commands by their words, as in `monitoring policies list`, separated by semicolons:
FAKE_GCLOUD_FAILS, the commands that fail (exit status 1, nothing done, nothing printed), and
FAKE_GCLOUD_SILENT, the commands that work and print nothing.
"""

import json
import os
import pathlib
import re
import sys

PROJECT = "projects/crowdtrust-test"


def flags(args: list[str]) -> dict[str, str]:
    """The --name=value flags; a flag given twice keeps its last value."""
    found = {}
    for arg in args:
        if arg.startswith("--") and "=" in arg:
            name, value = arg[2:].split("=", 1)
            found[name] = value
    return found


def words(args: list[str]) -> list[str]:
    return [arg for arg in args if not arg.startswith("--")]


def named_in(variable: str, args: list[str]) -> bool:
    """Whether the environment variable names the command of this call."""
    called = " ".join(words(args))
    commands = [command for command in os.environ.get(variable, "").split(";") if command]
    return any(called.startswith(command) for command in commands)


def quoted(filter_text: str, field: str) -> str | None:
    """The value a filter compares `field` with, as in displayName="X"."""
    found = re.search(field + r'="([^"]*)"', filter_text)
    return found.group(1) if found else None


def metrics(state, command, args):
    name = words(args)[3]
    held = state["metrics"]
    if command == "describe":
        return (0, json.dumps(held[name])) if name in held else (1, "")
    body = json.loads(pathlib.Path(flags(args)["config-from-file"]).read_text(encoding="utf-8"))
    if (command == "create") == (name in held):
        return 1, ""
    held[name] = body
    return 0, ""


def policies(state, command, args):
    held = state["policies"]
    given = flags(args)
    if command == "list":
        wanted = quoted(given.get("filter", ""), "displayName")
        names = [name for name, body in held.items() if body["displayName"] == wanted]
        return 0, "\n".join(names)
    if command == "describe":
        return 0, str(held[words(args)[3]]["enabled"])
    if command == "create":
        name = f"{PROJECT}/alertPolicies/{len(held) + 1}"
        held[name] = json.loads(pathlib.Path(given["policy-from-file"]).read_text(encoding="utf-8"))
        return 0, f"Created alert policy [{name}]."
    if command == "update":
        name = words(args)[3]
        if "policy-from-file" in given:
            path = pathlib.Path(given["policy-from-file"])
            held[name] = json.loads(path.read_text(encoding="utf-8"))
        if "--enabled" in args:
            held[name]["enabled"] = True
        if "--no-enabled" in args:
            held[name]["enabled"] = False
        return 0, ""
    return 0, ""


def channels(state, command, args):
    """A channel has a name and a type; an email channel has its address too. `list` takes the
    two filters the script writes: on the type, and on the type and the address."""
    held = state["channels"]
    given = flags(args)
    if command == "list":
        kind = quoted(given.get("filter", ""), "type")
        address = quoted(given.get("filter", ""), "labels.email_address")
        found = [
            channel
            for channel in held
            if kind in (None, channel["type"]) and address in (None, channel.get("address"))
        ]
        return 0, "\n".join(channel["name"] for channel in found)
    if command == "create":
        address = given["channel-labels"].removeprefix("email_address=")
        name = f"{PROJECT}/notificationChannels/{len(held) + 1}"
        held.append({"name": name, "type": given["type"], "address": address})
    return 0, ""


# The flags of `monitoring uptime create` that take a value, as the SDK's help text lists them
# (--name=VALUE). gcloud stops at one given without its value. The script writes every flag as
# --name=value, so here such a flag without `=` is refused whatever follows it; gcloud itself would
# also take the next argument as the value, a form the script never uses.
UPTIME_VALUE_FLAGS = {
    "synthetic-target",
    "group-id",
    "group-type",
    "resource-labels",
    "resource-type",
    "body",
    "content-type",
    "custom-content-type",
    "headers",
    "mask-headers",
    "password",
    "path",
    "pings-count",
    "port",
    "protocol",
    "request-method",
    "service-agent-auth",
    "username",
    "validate-ssl",
    "status-classes",
    "status-codes",
    "matcher-content",
    "matcher-type",
    "json-path",
    "json-path-matcher-type",
    "period",
    "regions",
    "timeout",
    "user-labels",
}


def uptime(state, command, args):
    held = state["uptime"]
    if command == "list-configs":
        wanted = quoted(flags(args).get("filter", ""), "displayName")
        return 0, "\n".join(c["name"] for c in held if c["displayName"] == wanted)
    if command == "create":
        for arg in args:
            if arg.startswith("--") and arg[2:] in UPTIME_VALUE_FLAGS:
                sys.stderr.write(
                    "ERROR: (gcloud.monitoring.uptime.create) argument "
                    f"{arg}: expected one argument\n"
                )
                return 2, ""
        number = len(held) + 1
        held.append(
            {
                "name": f"{PROJECT}/uptimeCheckConfigs/crowdtrust-get-health-{number}",
                "displayName": words(args)[3],
                "args": args[4:],
            }
        )
    return 0, ""


def budgets(state, command, args):
    """A budget is held with its name, its display name, the projects its filter names and the
    arguments it was created with. `list` prints the account's budgets as JSON, each with the
    Budget API's fields the script reads."""
    held = state["budgets"]
    given = flags(args)
    if command == "list":
        listed = [
            {
                "name": budget["name"],
                "displayName": budget["displayName"],
                "budgetFilter": {"projects": budget["projects"]},
            }
            for budget in held
        ]
        return 0, json.dumps(listed, indent=2)
    if command == "create":
        held.append(
            {
                "name": f"billingAccounts/{given['billing-account']}/budgets/{len(held) + 1}",
                "displayName": given["display-name"],
                "projects": given["filter-projects"].split(","),
                "args": args[2:],
            }
        )
    return 0, ""


def answer(state, args):
    """The exit status and the output of one call."""
    group = " ".join(words(args)[:2])
    command = words(args)[2] if len(words(args)) > 2 else ""
    if group == "logging metrics":
        return metrics(state, command, args)
    if group == "monitoring policies":
        return policies(state, command, args)
    if group == "beta monitoring" and command == "channels":
        return channels(state, words(args)[3], args)
    if group == "monitoring uptime":
        return uptime(state, command, args)
    if group == "billing budgets":
        return budgets(state, command, args)
    if group == "components list":
        return components(args)
    return 0, ""


def components(args):
    """The SDK here has its beta component: `components list --only-local-state` with the filter
    on its id prints it. FAKE_GCLOUD_SILENT makes it an SDK without one, FAKE_GCLOUD_FAILS an SDK
    without a component manager."""
    asked = flags(args).get("filter") == "id=beta" and "--only-local-state" in args
    return 0, "beta" if asked else ""


def main() -> int:
    state_path, calls_path, args = (
        pathlib.Path(sys.argv[1]),
        pathlib.Path(sys.argv[2]),
        sys.argv[3:],
    )
    with calls_path.open("a", encoding="utf-8") as calls:
        calls.write(json.dumps(args) + "\n")
    if named_in("FAKE_GCLOUD_FAILS", args):
        sys.stderr.write("ERROR: (gcloud) the stand-in was told to fail this command\n")
        return 1
    state = json.loads(state_path.read_text(encoding="utf-8"))
    status, output = answer(state, args)
    state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")
    if output and not named_in("FAKE_GCLOUD_SILENT", args):
        print(output)
    return status


if __name__ == "__main__":
    sys.exit(main())
