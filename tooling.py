"""
tooling.py — the deterministic ground-truth stage.

Unlike the model stages (opinions), these run REAL tools on the generated code:
  ruff   -> lint + style + many bug classes
  mypy   -> static type checking
  pytest -> run any generated tests

This is what keeps the agent honest: a model can claim the code is correct, but
ruff/mypy don't have opinions. If they're not installed, the step degrades to a
clear "skipped" rather than crashing.
"""

import shutil
import subprocess


def _run(cmd, cwd):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120)
        out = (p.stdout + p.stderr).strip()
        return {"tool": cmd[0], "exit": p.returncode,
                "passed": p.returncode == 0, "output": out[:4000]}
    except FileNotFoundError:
        return {"tool": cmd[0], "exit": None, "passed": None,
                "output": f"{cmd[0]} not installed — step skipped"}
    except subprocess.TimeoutExpired:
        return {"tool": cmd[0], "exit": None, "passed": False, "output": "timed out"}


def run_checks(workspace):
    """Run ruff, mypy, and pytest against the workspace. Returns a list of results."""
    results = []
    if shutil.which("ruff"):
        results.append(_run(["ruff", "check", "."], workspace))
    else:
        results.append({"tool": "ruff", "passed": None, "output": "ruff not installed"})

    if shutil.which("mypy"):
        # --explicit-package-bases: lets mypy resolve packages relative to the
        # workspace root without requiring __init__.py in every folder.
        # --ignore-missing-imports: generated code often imports third-party
        # packages not installed in the container (fastapi, sqlalchemy, etc).
        results.append(_run(
            ["mypy", "--ignore-missing-imports", "--explicit-package-bases", "."],
            workspace))
    else:
        results.append({"tool": "mypy", "passed": None, "output": "mypy not installed"})

    # Only run pytest if there's something that looks like a test.
    import glob, os
    has_tests = any(glob.glob(os.path.join(workspace, "**", "test_*.py"), recursive=True))
    if has_tests and shutil.which("pytest"):
        results.append(_run(["pytest", "-q"], workspace))
    else:
        results.append({"tool": "pytest", "passed": None,
                        "output": "no test_*.py found" if not has_tests else "pytest not installed"})
    return results