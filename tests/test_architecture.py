"""The dependency rule of the package: dependencies point inward.

The rule, in words:

* `run` and `definitions` are the two bounded contexts. They hold the domain.
  They never import `adapters`, `cli` or `docs`, and they never import each
  other: they share the tier table only.
* `shared` holds what the two contexts share: the tier table. It imports no
  other layer, so every layer may import it.
* `docs` is the docs tooling: the reference generator and the neutrality check.
  It reads the other layers, and none of them imports it.
* `ports` holds the interfaces that the domain drives. It imports neither
  `adapters`, `cli` nor `docs`.
* `adapters` implement the ports, and `cli` drives the domain. Both point
  inward. `cli` may import the contexts and the ports. `adapters` import the
  ports and `shared` only: they never import `run`, `cli` or `docs` (#333), so
  a policy, such as the choice of the run index, is in `cli`.
* `cli` holds the command-line drivers: the `delegate` umbrella command, `agent-definitions`,
  `verifier-brief`, `delegate run`, `delegate pause`, `delegate stop`, `delegate status`, `delegate watch` and `delegate docs`. A driver
  is the composition point: it parses its arguments, makes the adapters (the git
  backend of the version-control port, the harness adapter), calls a use case and
  prints the result. No module outside `cli` parses command-line arguments: no
  `ArgumentParser`, no `parse_args` and no `sys.argv` outside `cli`.
* The run context starts no process. It imports no `subprocess`, and it uses
  none of `os.system`, `os.popen`, `os.exec*`, `os.spawn*` and `os.posix_spawn*`.
  All its process work goes through the ports: git through the version-control
  port, the agent through the harness port, and a gate command through the gate
  port. Only an adapter starts a process. The rule is about imports, so a name
  that holds `"git"` or any other command cannot get round it.
* A moved name has one address. No file of the package keeps an import for
  compatibility: a `noqa: F401` comment, the mark of a re-export, fails the test.
* The domain module of the run context, `run/domain.py`, holds the rules of a run
  as functions of plain values. It imports nothing but `__future__`,
  `collections.abc` and `typing`: no module of the package, no git, no harness,
  no file system, no subprocess. `DOMAIN_ALLOWED` lists the modules it may import.
* The rules of the fleet lines of `delegate runs`, `run/fleet_rules.py`, are as pure as the domain module. They may
  import `dataclasses` and `datetime` too, for the plain values of a run. `PURE_MODULES` lists each pure module.
* The run state, `run/run_state.py`, is the one fold of the journal of a run (ADR 0009). It is as pure as the domain module,
  and it may import `dataclasses` for its frozen values.
* The scans of the events of a step, `run/step_scans.py` (#360), are as pure as the domain module. They may import `typing`
  (already allowed) for a named tuple.

The rules are in `FORBIDDEN`, the one place to change when a later ticket grows
the rule. The test reads the import statements with the `ast` module of the
standard library. It runs no code of the package and needs no other tool.

A layer is a subpackage directory of the package. A flat module is not part of a
layer. It joins the layer when a later ticket moves it into the subpackage. An
import is a violation by the name of its target, so `from delegate import
adapters` breaks the rule whether `adapters` is a module or a subpackage.
"""

import ast
import re
import shutil
import tomllib
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "delegate"

# Layer -> the layers that its files never import.
FORBIDDEN = {
    "run": {"adapters", "cli", "docs", "definitions"},
    "definitions": {"adapters", "cli", "docs", "run"},
    "ports": {"adapters", "cli", "docs"},
    "adapters": {"cli", "docs", "run"},
    "shared": {"adapters", "cli", "docs", "run", "definitions", "ports"},
}

# The layers whose files start no process: they import no `subprocess` and use no `os` function that starts one.
PROCESS_FREE_LAYERS = {"run"}

# The functions of `os` that start a process, by the start of their names. `system` and `popen` are exact names.
OS_PROCESS_EXACT = {"system", "popen"}
OS_PROCESS_PREFIXES = ("exec", "spawn", "posix_spawn")

# The modules of the run context, by their path under the package.
RUN_MODULES = (
    "engine", "workflow", "journal", "lock", "reports", "brief", "guards", "runs", "status", "watch", "domain", "pause", "stop",
    "cleanup", "clean",
)

# The modules of the definitions context, by their path under the package. `guard` makes the guards of the agents,
# and `render` writes the agent files with them (#336).
DEFINITIONS_MODULES = ("declaration", "guard", "render", "validate", "bootstrap")

# The modules that the two contexts share: the tier table.
SHARED_MODULES = ("tiers",)

# The modules of the docs tooling, the supporting package that reads the code of the kit to write the docs and to check the kit.
DOCS_MODULES = ("reference", "neutrality")

# The modules of the command-line drivers, by their path under the package.
CLI_MODULES = ("delegate", "agent_definitions", "brief", "run_command", "pause", "stop", "status", "watch", "clean", "docs_command")

# The domain module of the run context: the rules of a run, as functions of plain values.
DOMAIN_MODULE = "run/domain.py"

# The only modules that the domain module imports. They hold no I/O. It imports nothing from the package.
DOMAIN_ALLOWED = {"__future__", "collections.abc", "typing"}

# Each pure module of the run context, with the modules that it may import: the domain module, and the rules of the
# fleet lines of `delegate runs` (#308), which also hold their values in a dataclass with datetimes.
FLEET_RULES_MODULE = "run/fleet_rules.py"
# The run state (#319), the one fold of the journal that the engine and the views decide from, is pure too. It holds its values in frozen dataclasses.
RUN_STATE_MODULE = "run/run_state.py"
# The scans of the events of a step (#360), which the engine calls, are pure too.
STEP_SCANS_MODULE = "run/step_scans.py"
PURE_MODULES = {
    DOMAIN_MODULE: DOMAIN_ALLOWED,
    FLEET_RULES_MODULE: DOMAIN_ALLOWED | {"dataclasses", "datetime"},
    RUN_STATE_MODULE: DOMAIN_ALLOWED | {"dataclasses"},
    STEP_SCANS_MODULE: DOMAIN_ALLOWED,
}


def layer_of(parts: tuple[str, ...]) -> str | None:
    """The layer of a file by its module path, or None for a file outside any layer."""
    return parts[1] if len(parts) > 2 else None


def targets(node: ast.AST, package: tuple[str, ...], name: str) -> list[tuple[str, ...]]:
    """The module paths that one import statement names."""
    if isinstance(node, ast.Import):
        return [tuple(alias.name.split(".")) for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        base = tuple(node.module.split(".")) if node.module else ()
        if node.level:
            base = package[: len(package) - (node.level - 1)] + base
        # `from delegate import adapters` imports the submodule `adapters`.
        return [base] + [base + (alias.name,) for alias in node.names]
    return []


def violations(package_dir: Path) -> list[str]:
    """Every import in the package that breaks `FORBIDDEN`, as `file:line: layer imports layer`."""
    name = package_dir.name
    found = []
    for path in sorted(package_dir.rglob("*.py")):
        relative = path.relative_to(package_dir.parent).with_suffix("")
        parts = relative.parts
        layer = layer_of(parts)
        rules = FORBIDDEN.get(layer) if layer else None
        if rules is None:
            continue
        package = parts[:-1]
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            for target in targets(node, package, name):
                if len(target) > 1 and target[0] == name and target[1] in rules:
                    found.append(f"{path.relative_to(package_dir.parent)}:{node.lineno}: {layer} imports {target[1]}")
    return sorted(set(found))


def _is_os_process_function(name: str) -> bool:
    """Tell whether `name` is a function of `os` that starts a process."""
    return name in OS_PROCESS_EXACT or name.startswith(OS_PROCESS_PREFIXES)


def process_starts(package_dir: Path) -> list[str]:
    """Every use of a process-starting module or function in a process-free layer, as `file:line: <layer> <what>`.

    `<what>` is `imports subprocess`, or `uses os.<function>`. It finds `import subprocess` and
    `from subprocess import ...` in any form and at any depth, and the use of `os.system`,
    `os.popen`, `os.exec*`, `os.spawn*` and `os.posix_spawn*` through any name of `os`, and by
    `from os import ...`. A command in a variable, in a constant or in a string does not matter:
    the rule reads imports and attribute names, never arguments.
    """
    found = []
    for path in sorted(package_dir.rglob("*.py")):
        parts = path.relative_to(package_dir.parent).with_suffix("").parts
        layer = layer_of(parts)
        if layer not in PROCESS_FREE_LAYERS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        os_names = {
            alias.asname or alias.name
            for node in ast.walk(tree) if isinstance(node, ast.Import)
            for alias in node.names if alias.name == "os"
        }
        where = path.relative_to(package_dir.parent)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(alias.name.split(".")[0] == "subprocess" for alias in node.names):
                found.append(f"{where}:{node.lineno}: {layer} imports subprocess")
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module and node.module.split(".")[0] == "subprocess":
                found.append(f"{where}:{node.lineno}: {layer} imports subprocess")
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module == "os":
                found += [
                    f"{where}:{node.lineno}: {layer} uses os.{alias.name}"
                    for alias in node.names if alias.name == "*" or _is_os_process_function(alias.name)
                ]
            elif (
                isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in os_names
                and _is_os_process_function(node.attr)
            ):
                found.append(f"{where}:{node.lineno}: {layer} uses os.{node.attr}")
    return sorted(set(found))


def planted_copy(tmp_path: Path, where: str, source: str) -> Path:
    """A copy of the real package with one extra file, so the real tree stays untouched."""
    copy = tmp_path / PACKAGE.name
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    planted = copy / where
    planted.parent.mkdir(parents=True, exist_ok=True)
    init = planted.parent / "__init__.py"
    if not init.exists():
        init.write_text("", encoding="utf-8")
    planted.write_text(source, encoding="utf-8")
    return copy


def test_the_package_follows_the_dependency_rule():
    assert violations(PACKAGE) == []


@pytest.mark.parametrize(
    ("where", "source", "layer", "forbidden"),
    [
        ("definitions/bad.py", "from delegate.adapters import Adapter\n", "definitions", "adapters"),
        ("definitions/bad.py", "from delegate import cli\n", "definitions", "cli"),
        ("definitions/bad.py", "import delegate.cli\n", "definitions", "cli"),
        ("definitions/bad.py", "from ..adapters import Adapter\n", "definitions", "adapters"),
        ("definitions/bad.py", "from .. import cli\n", "definitions", "cli"),
        ("definitions/bad.py", "from delegate.run import engine\n", "definitions", "run"),
        ("definitions/bad.py", "from delegate.run.domain import MODES\n", "definitions", "run"),
        ("definitions/bad.py", "from ..run import workflow\n", "definitions", "run"),
        ("definitions/bad.py", "from .. import run\n", "definitions", "run"),
        ("definitions/render.py", "from ..run.engine import run_workflow\n", "definitions", "run"),
        ("definitions/bad.py", "from delegate.docs import reference\n", "definitions", "docs"),
        ("shared/bad.py", "from delegate.run import domain\n", "shared", "run"),
        ("shared/bad.py", "from ..definitions import render\n", "shared", "definitions"),
        ("shared/bad.py", "from delegate.adapters import get\n", "shared", "adapters"),
        ("shared/bad.py", "from .. import cli\n", "shared", "cli"),
        ("shared/bad.py", "from delegate.ports import vcs\n", "shared", "ports"),
        ("shared/tiers.py", "from ..docs import reference\n", "shared", "docs"),
        ("run/bad.py", "from delegate.definitions import render\n", "run", "definitions"),
        ("run/bad.py", "from delegate.definitions.render import render_pair\n", "run", "definitions"),
        ("run/bad.py", "import delegate.definitions\n", "run", "definitions"),
        ("run/bad.py", "from ..definitions import validate\n", "run", "definitions"),
        ("run/bad.py", "from .. import definitions\n", "run", "definitions"),
        ("run/bad.py", "def late():\n    from ..definitions.bootstrap import bootstrap\n", "run", "definitions"),
        ("run/engine.py", "from ..definitions.declaration import load_declaration\n", "run", "definitions"),
        ("run/brief.py", "from delegate.definitions import declaration\n", "run", "definitions"),
        ("run/bad.py", "from delegate.docs import neutrality\n", "run", "docs"),
        ("adapters/bad.py", "from delegate.docs import reference\n", "adapters", "docs"),
        ("ports/bad.py", "from ..docs import reference\n", "ports", "docs"),
        ("run/bad.py", "from delegate.adapters import Adapter\n", "run", "adapters"),
        ("run/bad.py", "def late():\n    from ..cli import main\n", "run", "cli"),
        ("ports/bad.py", "from delegate.adapters import Adapter\n", "ports", "adapters"),
        ("ports/bad.py", "from .. import cli\n", "ports", "cli"),
        ("adapters/bad.py", "from delegate.run.fleet import older_reason\n", "adapters", "run"),
        ("adapters/bad.py", "from ..run import user_config\n", "adapters", "run"),
        ("adapters/bad.py", "def late():\n    from ..run.status import snapshot\n", "adapters", "run"),
        ("adapters/bad.py", "from delegate.cli import main\n", "adapters", "cli"),
        ("adapters/bad.py", "from .. import cli\n", "adapters", "cli"),
        ("run/engine.py", "from delegate.adapters import get\n", "run", "adapters"),
        ("run/engine.py", "from .. import adapters\n", "run", "adapters"),
        ("run/workflow.py", "from ..adapters import registered_names\n", "run", "adapters"),
        ("run/status.py", "from ..adapters.git import GitVersionControl\n", "run", "adapters"),
        ("run/watch.py", "from delegate.adapters.git import GitVersionControl\n", "run", "adapters"),
        ("run/brief.py", "from ..cli import main\n", "run", "cli"),
    ],
)
def test_a_planted_bad_import_fails_the_rule(tmp_path, where, source, layer, forbidden):
    copy = planted_copy(tmp_path, where, source)

    found = violations(copy)

    assert len(found) == 1
    assert found[0].endswith(f"{layer} imports {forbidden}")
    assert found[0].startswith(f"delegate/{where}:")


def test_an_inward_import_passes_the_rule(tmp_path):
    source = "from delegate.ports import something\nfrom ..shared import other\nfrom . import sibling\n"
    copy = planted_copy(tmp_path, "run/fine.py", source)

    assert violations(copy) == []


def test_an_outer_layer_may_import_inward(tmp_path):
    source = "from delegate.ports.harness import other\nfrom delegate.shared import tiers\n"
    copy = planted_copy(tmp_path, "adapters/fine.py", source)

    assert violations(copy) == []


@pytest.mark.parametrize(
    ("where", "source"),
    [
        ("run/fine.py", "from delegate.shared.tiers import Tiers\nfrom ..shared import tiers\n"),
        ("definitions/fine.py", "from delegate.shared.tiers import load_tiers\nfrom ..shared import tiers\n"),
        ("docs/fine.py", "from delegate.run import brief\nfrom delegate.definitions import render\nfrom delegate import cli\n"),
        ("adapters/fine.py", "from delegate.shared import tiers\n"),
    ],
)
def test_both_contexts_and_the_outer_layers_may_import_the_shared_tier_table(tmp_path, where, source):
    copy = planted_copy(tmp_path, where, source)

    assert violations(copy) == []


def test_the_definitions_context_holds_its_modules_and_the_templates():
    present = {path.stem for path in (PACKAGE / "definitions").glob("*.py")}

    assert set(DEFINITIONS_MODULES) <= present
    assert {path.name for path in (PACKAGE / "definitions" / "templates").glob("*.md")} >= {
        "claude-code-specialist.md",
        "claude-code-verifier.md",
        "context-skill-section.md",
        "context-skill.md",
        "opencode-specialist.md",
        "opencode-verifier.md",
    }


def test_the_tier_table_is_a_shared_module_with_its_data_beside_it():
    assert {path.name for path in (PACKAGE / "shared").iterdir()} >= {"tiers.py", "tiers.toml"}


def test_the_docs_tooling_is_its_own_package():
    present = {path.stem for path in (PACKAGE / "docs").glob("*.py")}

    assert set(DOCS_MODULES) <= present


def test_the_moved_modules_are_not_flat_modules_of_the_package_any_more():
    flat = {path.stem for path in PACKAGE.glob("*.py")}

    assert flat.isdisjoint({*DEFINITIONS_MODULES, *SHARED_MODULES, *DOCS_MODULES})
    assert not (PACKAGE / "templates").exists()
    assert not (PACKAGE / "tiers.toml").exists()


def test_every_package_of_the_source_tree_is_in_the_packages_list_of_the_build():
    pyproject = tomllib.loads((PACKAGE.parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    listed = set(pyproject["tool"]["setuptools"]["packages"])
    on_disk = {".".join(path.parent.relative_to(PACKAGE.parent).parts) for path in PACKAGE.rglob("__init__.py")}

    assert on_disk == listed


def test_the_ports_and_the_adapters_are_inside_the_layers_that_the_rule_covers():
    covered = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
        for layer in ("ports", "adapters")
        for path in (PACKAGE / layer).rglob("*.py")
    }

    assert {
        "delegate.ports.harness",
        "delegate.ports.vcs",
        "delegate.ports.gates",
        "delegate.ports.index",
        "delegate.ports.hosts",
        "delegate.adapters.claude_code",
        "delegate.adapters.opencode",
        "delegate.adapters.git",
        "delegate.adapters.shell",
        "delegate.adapters.run_index",
        "delegate.adapters.ssh_hosts",
    } <= covered


def test_the_run_context_starts_no_process():
    assert process_starts(PACKAGE) == []


@pytest.mark.parametrize(
    ("where", "source"),
    [
        ("run/engine.py", 'import subprocess\nsubprocess.run(["git", "-C", ".", "status"])\n'),
        ("run/engine.py", 'import subprocess as sp\nsp.check_output(["git", "log"])\n'),
        ("run/engine.py", 'from subprocess import run\nrun(["git", "log"])\n'),
        ("run/engine.py", 'from subprocess import run as go\n'),
        ("run/engine.py", 'from subprocess import *\n'),
        ("run/engine.py", 'import subprocess.something\n'),
        # A gate command is a process too: it goes through the gate port, never through `subprocess` in the run context.
        ("run/engine.py", 'import subprocess\nsubprocess.run(["bash", "-c", "python -m pytest"], cwd=".")\n'),
        # The mutant of the old rule: the command is in a constant, so no call names `git`.
        ("run/engine.py", 'import subprocess\n_TOOL = "git"\nsubprocess.run([_TOOL, "status"])\n'),
        ("run/guards.py", 'import subprocess\nTOOL = "gi" + "t"\nsubprocess.run([TOOL, "status"])\n'),
        ("run/brief.py", 'import subprocess\nCOMMAND = ["git", "diff"]\nsubprocess.run(COMMAND, capture_output=True)\n'),
        ("run/bad.py", 'def late():\n    import subprocess\n'),
        ("run/bad.py", 'def late():\n    from subprocess import Popen\n'),
    ],
)
def test_a_planted_subprocess_import_in_the_run_context_fails_the_rule(tmp_path, where, source):
    copy = planted_copy(tmp_path, where, source)

    found = process_starts(copy)

    assert len(found) == 1
    assert found[0].startswith(f"delegate/{where}:")
    assert found[0].endswith("run imports subprocess")


@pytest.mark.parametrize(
    ("source", "function"),
    [
        ('import os\nos.system("ls")\n', "system"),
        ('import os\nos.popen("ls")\n', "popen"),
        ('import os\nos.execvp("ls", ["ls"])\n', "execvp"),
        ('import os\nos.execv("/bin/ls", ["ls"])\n', "execv"),
        ('import os\nos.spawnl(os.P_WAIT, "/bin/ls", "ls")\n', "spawnl"),
        ('import os\nos.posix_spawn("/bin/ls", ["ls"], {})\n', "posix_spawn"),
        ('import os as o\no.system("ls")\n', "system"),
        ('from os import system\n', "system"),
        ('from os import path, execv as go\n', "execv"),
        ('from os import *\n', "*"),
        ('import os\ndef late():\n    os.system("ls")\n', "system"),
    ],
)
def test_a_planted_os_process_call_in_the_run_context_fails_the_rule(tmp_path, source, function):
    copy = planted_copy(tmp_path, "run/engine.py", source)

    found = process_starts(copy)

    assert len(found) == 1
    assert found[0].startswith("delegate/run/engine.py:")
    assert found[0].endswith(f"run uses os.{function}")


@pytest.mark.parametrize(
    "source",
    [
        "import os\nos.getpid()\nos.kill(1, 0)\nos.replace('a', 'b')\nos.environ.get('X')\n",
        "from os import getpid, path\n",
        "import os as o\no.path.join('a', 'b')\n",
        "import shutil\nimport tempfile\n",
        "SPAWNED = 'subprocess'\n",
    ],
)
def test_the_run_context_may_use_os_for_something_that_starts_no_process(tmp_path, source):
    copy = planted_copy(tmp_path, "run/engine.py", source)

    assert process_starts(copy) == []


@pytest.mark.parametrize("where", ["adapters/fine.py", "definitions/fine.py", "cli/fine.py", "docs/fine.py"])
def test_a_layer_outside_the_run_context_may_start_a_process(tmp_path, where):
    copy = planted_copy(tmp_path, where, 'import subprocess\nsubprocess.run(["git", "status"])\n')

    assert process_starts(copy) == []


def test_the_run_context_holds_its_modules():
    present = {path.stem for path in (PACKAGE / "run").glob("*.py")}

    assert set(RUN_MODULES) <= present


def pure_imports(package_dir: Path, module: str = DOMAIN_MODULE) -> list[str]:
    """Every import in the pure module `module` of the run context that is not on its list in `PURE_MODULES`, as `file:line: pure module imports <module>`.

    A relative import, and an import of `delegate`, are never allowed: a pure
    module imports nothing from the package, not even a module of its own context.
    """
    path = package_dir / module
    if not path.exists():
        return [f"{package_dir.name}/{module}: the pure module is missing"]
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = ["." * node.level + (node.module or "")]
        else:
            continue
        for imported in names:
            if imported not in PURE_MODULES[module]:
                found.append(f"{package_dir.name}/{module}:{node.lineno}: pure module imports {imported}")
    return sorted(set(found))


@pytest.mark.parametrize("module", sorted(PURE_MODULES))
def test_each_pure_module_of_the_run_context_imports_nothing_that_does_io(module):
    assert pure_imports(PACKAGE, module) == []


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess\n",
        "import os\n",
        "import shutil\n",
        "import json\n",
        "import tempfile\n",
        "from pathlib import Path\n",
        "from subprocess import run\n",
        "from delegate.ports import vcs\n",
        "from delegate.ports.harness import Adapter\n",
        "from delegate.adapters import git\n",
        "from ..ports import vcs\n",
        "from ..adapters.git import GitVersionControl\n",
        "from .engine import run_workflow\n",
        "from . import journal\n",
        "def late():\n    import subprocess\n",
    ],
)
@pytest.mark.parametrize("module", sorted(PURE_MODULES))
def test_a_planted_import_in_a_pure_module_fails_the_rule(tmp_path, source, module):
    copy = planted_copy(tmp_path, module, source)

    found = pure_imports(copy, module)

    assert len(found) == 1
    assert found[0].startswith(f"delegate/{module}:")
    assert " pure module imports " in found[0]


@pytest.mark.parametrize("module", sorted(PURE_MODULES))
def test_the_standard_library_modules_of_pure_values_pass_the_pure_rule(tmp_path, module):
    source = "from __future__ import annotations\nfrom collections.abc import Sequence\nimport typing\n"
    copy = planted_copy(tmp_path, module, source)

    assert pure_imports(copy, module) == []


def test_the_rules_of_the_fleet_may_hold_their_values_in_a_dataclass_with_datetimes_and_the_domain_module_may_not(tmp_path):
    source = "from dataclasses import dataclass\nfrom datetime import datetime\n"

    fleet = planted_copy(tmp_path / "fleet", FLEET_RULES_MODULE, source)
    domain = planted_copy(tmp_path / "domain", DOMAIN_MODULE, source)

    assert pure_imports(fleet, FLEET_RULES_MODULE) == []
    assert [line.split(": ")[1] for line in pure_imports(domain, DOMAIN_MODULE)] == ["pure module imports dataclasses", "pure module imports datetime"]


@pytest.mark.parametrize("module", sorted(PURE_MODULES))
def test_a_package_without_a_pure_module_fails_the_rule(tmp_path, module):
    copy = planted_copy(tmp_path, "run/other.py", "")
    (copy / module).unlink(missing_ok=True)

    assert pure_imports(copy, module) == [f"delegate/{module}: the pure module is missing"]


def test_the_run_modules_are_not_flat_modules_of_the_package_any_more():
    flat = {path.stem for path in PACKAGE.glob("*.py")}

    assert flat.isdisjoint({"engine", "workflow", "journal", "lock", "reports", "guards", "runs"})


def test_the_command_line_drivers_are_in_the_cli_package_and_no_flat_module_is_left():
    present = {path.stem for path in (PACKAGE / "cli").glob("*.py")}

    assert set(CLI_MODULES) <= present
    assert {path.stem for path in PACKAGE.glob("*.py")} == {"__init__"}


def parsing(package_dir: Path) -> list[str]:
    """Every place outside `cli` that parses command-line arguments, as `file:line: <layer> parses command-line arguments`.

    It finds a call of `ArgumentParser`, a call of `parse_args` or `parse_known_args`,
    and a read of `sys.argv`. A module that only reads a parser that `cli` built,
    such as the reference generator, does none of these.
    """
    found = []
    for path in sorted(package_dir.rglob("*.py")):
        parts = path.relative_to(package_dir.parent).with_suffix("").parts
        if layer_of(parts) == "cli":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            called = node.func if isinstance(node, ast.Call) else None
            name = called.attr if isinstance(called, ast.Attribute) else called.id if isinstance(called, ast.Name) else None
            reads_argv = isinstance(node, ast.Attribute) and node.attr == "argv" and isinstance(node.value, ast.Name) and node.value.id == "sys"
            if name in ("ArgumentParser", "parse_args", "parse_known_args") or reads_argv:
                found.append(f"{path.relative_to(package_dir.parent)}:{node.lineno}: {layer_of(parts) or 'a flat module'} parses command-line arguments")
    return sorted(set(found))


def test_no_module_outside_cli_parses_command_line_arguments():
    assert parsing(PACKAGE) == []


@pytest.mark.parametrize(
    ("where", "source", "layer"),
    [
        ("run/bad.py", "import argparse\nparser = argparse.ArgumentParser()\n", "run"),
        ("run/bad.py", "from argparse import ArgumentParser\nparser = ArgumentParser()\n", "run"),
        ("run/status.py", "def main(argv):\n    return build().parse_args(argv)\n", "run"),
        ("definitions/bad.py", "def late(parser):\n    parser.parse_known_args()\n", "definitions"),
        ("docs/reference.py", "import sys\nargs = sys.argv[1:]\n", "docs"),
        ("adapters/bad.py", "from sys import argv\nimport sys\nsys.argv\n", "adapters"),
        ("bad.py", "import argparse\nargparse.ArgumentParser(prog='x')\n", "a flat module"),
    ],
)
def test_a_planted_parser_outside_cli_fails_the_rule(tmp_path, where, source, layer):
    copy = planted_copy(tmp_path, where, source)

    found = parsing(copy)

    assert len(found) == 1
    assert found[0].startswith(f"delegate/{where}:")
    assert found[0].endswith(f"{layer} parses command-line arguments")


def test_a_parser_inside_cli_passes_the_rule(tmp_path):
    copy = planted_copy(tmp_path, "cli/fine.py", "import argparse\nargparse.ArgumentParser().parse_args()\n")

    assert parsing(copy) == []


def reexports(package_dir: Path) -> list[str]:
    """Every import in the package that a `noqa: F401` comment marks, as `file:line: <module> keeps an import for compatibility`.

    The comment tells the linter that an import is unused. In this package the
    only reason for it is a re-export: a name that moved, and that an old
    address still gives. A moved name has one address.
    """
    found = []
    for path in sorted(package_dir.rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"#\s*noqa:?\s*F401", line):
                found.append(f"{path.relative_to(package_dir.parent)}:{number}: keeps an import for compatibility")
    return sorted(found)


def test_no_module_keeps_an_import_for_compatibility():
    assert reexports(PACKAGE) == []


@pytest.mark.parametrize(
    ("where", "source"),
    [
        ("run/engine.py", "from .domain import MODES  # noqa: F401 - the modes live in `domain`\n"),
        ("cli/old.py", "from .delegate import main  # noqa:F401\n"),
        ("old.py", "from delegate.cli.delegate import main  #noqa: F401\n"),
    ],
)
def test_a_planted_reexport_fails_the_rule(tmp_path, where, source):
    copy = planted_copy(tmp_path, where, source)

    found = reexports(copy)

    assert len(found) == 1
    assert found[0].startswith(f"delegate/{where}:")


def test_an_ordinary_import_passes_the_reexport_rule(tmp_path):
    copy = planted_copy(tmp_path, "run/fine.py", "from .domain import MODES\nprint(MODES)  # noqa: T201\n")

    assert reexports(copy) == []


# The modules of the views of the run context: they read the journal and the state of a run, and they never drive a run. They find the
# state of a run through `run/state_location.py`, so a view does not load the engine (#331).
VIEW_MODULES = (
    "status", "status_model", "status_table", "status_picker", "status_activity", "status_chain", "runs", "fleet", "fleet_hosts",
    "fleet_model", "fleet_view", "watch", "live", "clean", "pause",
)


def engine_imports(package_dir: Path, modules: tuple[str, ...] = VIEW_MODULES) -> list[str]:
    """Every import of `run.engine` in a view module of the run context, as `file:line: view imports run.engine`."""
    found = []
    for module in modules:
        path = package_dir / "run" / f"{module}.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        package = ("delegate", "run")
        for node in ast.walk(tree):
            for target in targets(node, package, "delegate"):
                if target[:3] == ("delegate", "run", "engine"):
                    found.append(f"run/{module}.py:{node.lineno}: view imports run.engine")
    return sorted(set(found))


def test_no_view_module_of_the_run_context_imports_the_engine():
    assert engine_imports(PACKAGE) == []


@pytest.mark.parametrize(
    "source",
    ["from .engine import PAUSE_REQUEST_NAME\n", "from . import engine\n", "from delegate.run import engine\n", "import delegate.run.engine\n"],
)
def test_a_planted_engine_import_in_a_view_module_fails_the_rule(tmp_path, source):
    (tmp_path / "run").mkdir()
    for module in VIEW_MODULES:
        (tmp_path / "run" / f"{module}.py").write_text("")
    (tmp_path / "run" / "status.py").write_text(source)

    assert engine_imports(tmp_path) == ["run/status.py:1: view imports run.engine"]


def late_imports(package_dir: Path, layer: str) -> list[str]:
    """Every import inside a function body of a file of `layer`, as `file:line: <import>`. An import at the top of a file is not one of them."""
    found = []
    for path in sorted((package_dir / layer).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for function in ast.walk(tree):
            if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(function):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        found.append(f"{package_dir.name}/{path.relative_to(package_dir)}:{node.lineno}: {ast.unparse(node)}")
    return sorted(set(found))


def test_no_function_of_the_run_context_imports_a_module_inside_its_body():
    assert late_imports(PACKAGE, "run") == []


@pytest.mark.parametrize(
    "source",
    ["def hide():\n    from . import index\n", "def hide():\n    import json\n", "class A:\n    def hide(self):\n        from delegate.run import index\n"],
)
def test_a_planted_import_inside_a_function_of_the_run_context_fails_the_rule(tmp_path, source):
    copy = planted_copy(tmp_path, "run/planted.py", source)

    found = late_imports(copy, "run")

    assert len(found) == 1
    assert found[0].startswith("delegate/run/planted.py:")
