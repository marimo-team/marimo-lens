from __future__ import annotations

import pydoc
import subprocess
import sys
import tempfile
from importlib import import_module
from importlib.metadata import distribution
from pathlib import Path

import agent_plugins as ap
import marimo._code_mode as code_mode
import marimo_lens
from marimo_lens import Lens, LensError, Request, __version__, evaluation, files, types

PUBLIC_NAMES = [
    "Author",
    "Lens",
    "LensError",
    "Mark",
    "Request",
    "__version__",
    "add_lens_cell",
    "automatic_lens",
    "connect",
    "files",
    "mount",
    "mounted",
    "skill",
    "types",
]
NOTEBOOK = """\
import marimo

app = marimo.App()


@app.cell
def revenue_chart():
    total = 42
    return (total,)
"""


def verify_installed(expected_version: str) -> None:
    installed_distribution = distribution("marimo-lens")
    installed_version = installed_distribution.version
    if installed_version != expected_version:
        raise SystemExit(
            f"Installed marimo-lens version {installed_version} does not match "
            f"release {expected_version}"
        )
    if __version__ != installed_version:
        raise SystemExit(
            f"marimo_lens.__version__ {__version__} does not match installed "
            f"distribution {installed_version}"
        )

    requirements = installed_distribution.requires or ()
    if "agent-plugins>=0.2.4" not in requirements:
        raise SystemExit("marimo-lens must require agent-plugins>=0.2.4")

    capabilities = [
        entry_point
        for entry_point in installed_distribution.entry_points
        if entry_point.group == "marimo.agent.capability"
    ]
    if [(entry.name, entry.value) for entry in capabilities] != [
        ("lens", "marimo_lens._capability")
    ]:
        raise SystemExit("marimo-lens has an invalid agent capability entry point")
    capability = capabilities[0].load()
    if capability is not import_module("marimo_lens._capability"):
        raise SystemExit("The Lens capability does not load marimo_lens._capability")
    if capability.__all__ != []:
        raise SystemExit("The Lens capability must expose its instruction briefing")
    if code_mode.capabilities().get("lens") != "marimo_lens._capability":
        raise SystemExit("Marimo code mode cannot discover the Lens capability")

    plugin = ap.locate("marimo-lens")
    skill = marimo_lens.skill()
    if plugin.manifest.name != "marimo-lens":
        raise SystemExit("The installed Agent Plugin manifest is not marimo-lens")
    if plugin.path.name != f"marimo_lens-{installed_version}.agent-plugin":
        raise SystemExit(f"Unexpected installed Agent Plugin path: {plugin.path}")
    if skill not in plugin.skills or skill.path.name != "marimo-lens":
        raise SystemExit("The installed Agent Plugin cannot resolve the Lens skill")
    expected_skill_files = {
        "SKILL.md",
        "agents/openai.yaml",
        "references/setup.md",
        "references/targets.md",
        "references/selections.md",
        "references/workflow.md",
        "references/notebook-files.md",
    }
    if {
        path.relative_to(skill.path).as_posix() for path in skill.files
    } != expected_skill_files:
        raise SystemExit(
            "The installed Lens skill inventory does not match its authored resources"
        )
    if skill.frontmatter.splitlines()[0] != "name: marimo-lens":
        raise SystemExit("The installed Lens skill has invalid frontmatter")
    help_text = pydoc.plain(pydoc.render_doc(capability))
    if len(help_text) >= 10_000:
        raise SystemExit("Lens capability help exceeds its 10,000-character budget")
    if any(line.strip() not in help_text for line in skill.body.splitlines()):
        raise SystemExit(
            "Lens capability help must expose the complete installed skill"
        )
    briefing = ap.read("marimo-lens")
    if skill.source not in briefing:
        raise SystemExit("The installed Agent Plugin briefing omits the Lens skill")
    cli = subprocess.run(
        [sys.executable, "-m", "agent_plugins", "read", "marimo-lens"],
        capture_output=True,
        text=True,
        check=True,
    )
    if cli.stdout != briefing:
        raise SystemExit("Lens CLI and Python briefings differ")

    license_paths = [
        path
        for path in installed_distribution.files or ()
        if path.name == "LICENSE" and path.parent.name == "licenses"
    ]
    if len(license_paths) != 1:
        raise SystemExit(
            f"Installed marimo-lens contains {len(license_paths)} license files, "
            "expected one"
        )
    installed_license = Path(
        str(installed_distribution.locate_file(license_paths[0]))
    ).read_bytes()
    repository_license = (Path(__file__).resolve().parents[3] / "LICENSE").read_bytes()
    if installed_license != repository_license:
        raise SystemExit(
            "Installed marimo-lens license does not match the repository license"
        )

    if marimo_lens.__all__ != PUBLIC_NAMES:
        raise SystemExit(
            f"marimo-lens exports {marimo_lens.__all__}, expected {PUBLIC_NAMES}"
        )
    invalid_types = [
        public_type.__name__
        for public_type in (
            Lens,
            LensError,
            Request,
            files.FileLens,
            types.Requests,
        )
        if not isinstance(public_type, type)
    ]
    if invalid_types:
        raise SystemExit(
            f"marimo-lens exports are not classes: {', '.join(invalid_types)}"
        )
    if not all(
        callable(function)
        for function in (
            marimo_lens.add_lens_cell,
            marimo_lens.connect,
            marimo_lens.skill,
            files.read,
            files.resolve,
        )
    ):
        raise SystemExit("marimo-lens agent and file entry points are not callable")
    try:
        marimo_lens.connect()
    except LensError as error:
        if error.code != "lens_unavailable":
            raise SystemExit(f"connect() outside marimo raised {error.code}") from None
    else:
        raise SystemExit("connect() outside marimo returned a Lens")

    if marimo_lens.mounted() is not None:
        raise SystemExit("mounted() outside marimo returned a Lens")
    try:
        marimo_lens.mount()
    except LensError as error:
        if error.code != "lens_unavailable":
            raise SystemExit(f"mount() outside marimo raised {error.code}") from None
    else:
        raise SystemExit("mount() outside marimo returned a Lens")

    with tempfile.TemporaryDirectory() as folder:
        notebook = Path(folder) / "sales.py"
        notebook.write_text(NOTEBOOK, encoding="utf-8")
        file_lens = files.read(
            notebook,
            files.Selection(cell="revenue_chart", note="Check the total"),
        )
        request = file_lens.current
        if request is None or request.label != "S1":
            raise SystemExit(f"files.read() opened {request!r}, expected S1")
        brief = file_lens.brief()
        if not brief.startswith("# Request S1 (selection)"):
            raise SystemExit("files.read() did not render the selection's brief")
        cut = evaluation.cut(file_lens, request)
        if cut is None or evaluation.render_brief(cut) != brief:
            raise SystemExit("The evaluation cut did not reproduce the file brief")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python packages/marimo-lens/tests/smoke_installed.py VERSION"
        )

    expected_version = sys.argv[1]
    verify_installed(expected_version)
    print(f"Verified marimo-lens {expected_version}")


if __name__ == "__main__":
    main()
