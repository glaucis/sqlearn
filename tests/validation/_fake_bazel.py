"""A stand-in for Bazel, for the bench queue's tests (``SQ_BAZEL``).

It answers the four commands ``validation._bench`` gives Bazel, from a state
file beside it: ``info execution_root``; ``build`` (``--check_up_to_date``
fails for a label the state calls stale, ``stale``); and ``cquery``, which prints each
label the state holds for the command's ``--config`` with its files, as
``_bench``'s Starlark expression does. Every command is logged, so a test sees
what was asked. Nothing is built and nothing runs.
"""

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_SCRIPT = """import json, sys
from pathlib import Path
here = Path(__file__).parent
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]
with (here / "calls.log").open("a") as log:
    log.write(json.dumps(args) + "\\n")
config = next((a.split("=", 1)[1] for a in args if a.startswith("--config=")), "dev")
if args[:2] == ["info", "execution_root"]:
    print(state["execution_root"])
    sys.exit(0)
if args[:1] == ["build"]:
    if "--check_up_to_date" in args:
        sys.exit(1 if set(args) & set(state["stale"]) else 0)
    sys.exit(0)
if args[:1] == ["cquery"]:
    if state["broken"]:
        print("ERROR: the stand-in's analysis failed", file=sys.stderr)
        sys.exit(1)
    for label, files in state["outputs"].get(config, {}).items():
        print("\\t".join(["@@" + label, *files]))
    sys.exit(0)
sys.exit(2)
"""


@dataclass
class FakeBazel:
    """The stand-in's state: what each flavour builds, and where.

    Attributes
    ----------
    root : Path
        The scratch checkout.
    execroot : Path
        Bazel's execution root, where its outputs are.
    folder : Path
        The stand-in's own folder: its program, state and log.
    """

    root: Path
    execroot: Path
    folder: Path
    outputs: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    stale: list[str] = field(default_factory=list)
    broken: bool = False

    def save(self) -> None:
        """Write the state the program reads."""
        state: dict[str, Any] = {
            "execution_root": str(self.execroot),
            "outputs": self.outputs,
            "stale": self.stale,
            "broken": self.broken,
        }
        (self.folder / "state.json").write_text(json.dumps(state))

    def output(self, flavor: str, label: str, name: str, data: bytes) -> Path:
        """Make `label`'s one file in `flavor`'s folder, holding `data`."""
        relative = f"bazel-out/{flavor}/bin/{name}"
        path = self.execroot / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o755)
        self.outputs.setdefault(flavor, {})[label] = [relative]
        self.save()
        return path

    def not_built(self, flavor: str, label: str) -> None:
        """Make `label` one Bazel leaves out here: listed with no file."""
        self.outputs.setdefault(flavor, {})[label] = []
        self.save()

    def groups(self, **depends: tuple[str, ...]) -> None:
        """Write the manifest of the groups (``//engine:groups``), each with
        its group dependencies, and a stand-in archive of each in release."""
        manifest = {
            "groups": [
                {
                    "bench": [],
                    "depends": list(on),
                    "dir": f"engine/src/{name}",
                    "name": name,
                    "python_tests": [],
                    "validation": [],
                }
                for name, on in depends.items()
            ],
            "shared": ["engine/src/bindings", "engine/extension"],
        }
        self.output(
            "release",
            "//engine:groups",
            "engine/groups.json",
            json.dumps(manifest).encode(),
        )
        for name in depends:
            self.archive(name, b"objects of " + name.encode())

    def archive(self, group: str, data: bytes) -> Path:
        """Make `group`'s archive in release hold `data`."""
        return self.output(
            "release",
            f"//engine/src/{group}:{group}_module",
            f"engine/src/{group}/lib{group}_module.lo",
            data,
        )

    def program(
        self, flavor: str, name: str, text: str = "#!/bin/sh\nexit 0\n"
    ) -> Path:
        """Make the program `name` in `flavor`, and its source in engine/bench."""
        source = self.root / "engine" / "bench" / f"{name}.cpp"
        source.parent.mkdir(parents=True, exist_ok=True)
        if not source.exists():
            source.write_text("int main() {}\n")
        return self.output(
            flavor, f"//engine/bench:{name}", f"engine/bench/{name}", text.encode()
        )

    def calls(self) -> list[list[str]]:
        """Return every command the stand-in was given, in order."""
        log = self.folder / "calls.log"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]


def make(tmp_path: Path, monkeypatch: Any) -> FakeBazel:
    """Return a scratch git checkout with the stand-in as ``SQ_BAZEL``.

    Groups ``a`` and ``b`` (``b`` on ``a``) are in the manifest, each with an
    archive in release, and ``build/module/`` holds a stand-in module.
    """
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_text("__pycache__/\n")
    folder = tmp_path / "bazel"
    folder.mkdir()
    program = folder / "bazel"
    program.write_text(f"#!{sys.executable}\n{_SCRIPT}")
    program.chmod(0o755)
    monkeypatch.setenv("SQ_BAZEL", str(program))
    fake = FakeBazel(root=root, execroot=tmp_path / "execroot", folder=folder)
    fake.groups(a=(), b=("a",))
    module = root / "build" / "module" / "_duckdb.abi3.so"
    module.parent.mkdir(parents=True)
    module.write_bytes(b"the module")
    return fake
