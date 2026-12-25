"""Guard rails for import-time hygiene.

Background: the repository once shipped a top-level `signal.py`. It shadowed
the Python standard library `signal` module, so `from signal import
extract_signals` resolved to whichever came first on `sys.path`. On CI the
repository root happened to win; in any environment where it did not, nine
test modules failed at import time. Import correctness must not depend on
path ordering luck, so no module may be named after a stdlib module.
"""
from __future__ import annotations

import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 仓库根、运维脚本目录，以及所有含 __init__.py 的包目录。模块迁入包后必须
# 仍被同名标准库守卫覆盖，否则「换个目录就绕过检查」。
SCAN_DIRS = ("", "scripts") + tuple(
    sorted(p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").is_file())
)


class ModuleHygieneTests(unittest.TestCase):
    def test_no_module_shadows_the_standard_library(self):
        stdlib = getattr(sys, "stdlib_module_names", None)
        if not stdlib:
            self.skipTest("sys.stdlib_module_names is unavailable")

        offenders = []
        for relative in SCAN_DIRS:
            directory = ROOT / relative if relative else ROOT
            for path in sorted(directory.glob("*.py")):
                if path.stem in stdlib:
                    offenders.append(str(path.relative_to(ROOT)))

        self.assertEqual(
            offenders,
            [],
            "modules named after stdlib modules break imports when the "
            "repository root is not ahead of the stdlib on sys.path; "
            "rename them instead of relying on path ordering",
        )

    def test_intelligence_signal_is_importable_by_name(self):
        spec = importlib.util.find_spec("engine.intelligence_signal")
        self.assertIsNotNone(spec, "engine.intelligence_signal must be importable")
        assert spec is not None
        self.assertEqual(Path(spec.origin).resolve(), (ROOT / "engine" / "intelligence_signal.py").resolve())

    def test_stdlib_signal_is_not_masked(self):
        """The stdlib `signal` module must resolve to the stdlib, not to us."""
        spec = importlib.util.find_spec("signal")
        self.assertIsNotNone(spec)
        assert spec is not None and spec.origin is not None
        self.assertNotIn("insureai", spec.origin)
        self.assertNotEqual(Path(spec.origin).resolve(), (ROOT / "engine" / "intelligence_signal.py").resolve())


def _workflow_python_targets() -> list[tuple[str, str]]:
    """Collect the `.py` paths that workflows compile or execute."""
    targets: list[tuple[str, str]] = []
    workflows = ROOT / ".github" / "workflows"
    if not workflows.is_dir():
        return targets
    for workflow in sorted(workflows.glob("*.yml")):
        for line in workflow.read_text(encoding="utf-8").splitlines():
            if "py_compile" in line or re.match(r"^\s*run: python3 [\w./-]+\.py", line):
                for token in re.findall(r"[\w][\w./-]*\.py", line):
                    targets.append((str(workflow.relative_to(ROOT)), token))
            # `python3 -m pkg.mod` 形式同样要校验目标文件存在；只认本仓库的包
            # （首段目录含 __init__.py），避免把 unittest / py_compile 等标准库模块当目标。
            for dotted in re.findall(r"python3\s+-m\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)", line):
                parts = dotted.split(".")
                if len(parts) >= 2 and (ROOT / parts[0] / "__init__.py").is_file():
                    targets.append((str(workflow.relative_to(ROOT)), "/".join(parts) + ".py"))
    return targets


class WorkflowReferenceTests(unittest.TestCase):
    """Renaming or deleting a module must not leave stale workflow references.

    After `signal.py` was renamed, `intelligence-contract.yml` still compiled
    the old name and the workflow failed on its next run.
    """

    def test_workflows_reference_existing_python_files(self):
        targets = _workflow_python_targets()
        self.assertTrue(targets, "expected to find python targets in workflows")

        missing = [
            f"{workflow}: {target}"
            for workflow, target in targets
            if not (ROOT / target).is_file()
        ]
        self.assertEqual(
            missing,
            [],
            "workflows reference python files that no longer exist; update the "
            "workflow whenever a module is renamed or removed",
        )


if __name__ == "__main__":
    unittest.main()
