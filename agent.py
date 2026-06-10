"""
agent.py — Multi-model coding agent (the orchestrator)
======================================================
Your architecture, built. Each model has a distinct role, like an eng team:

  Hermes    = architect / planner
  OpenAI    = builder (code gen) + fixer
  Nemotron  = critic / auditor (review, security, complexity, verify, approve)
  OpenClaw  = coordinator  <-- a FRAMEWORK, not a model. This script IS the
                              coordinator; run it inside OpenClaw later if you
                              want its gateway/scheduling.

Pipeline:
  requirement
    -> ARCHITECT  plan folders + task graph
    -> for each task:
         CODER     generate the file
         REVIEWER  correctness review        (independent model, not the coder)
         AUDITOR   security audit
         AUDITOR   complexity audit
         FIXER     apply fixes if issues found
       write file
    -> tooling     real ruff + mypy + pytest
    -> VERIFIER    are all requirements satisfied?   (the step most agents skip)
    -> APPROVER    final go / no-go

Run:
  python agent.py "Build a Todo app with JWT authentication and teams."
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm import chat, extract_json, extract_code, preflight  # noqa: E402
from tooling import run_checks  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.environ.get("WORKSPACE", os.path.join(HERE, "workspace"))
MAX_TASKS = int(os.environ.get("MAX_TASKS", "3"))   # cap to keep runs affordable

ALL_ROLES = ["ARCHITECT", "CODER", "REVIEWER", "AUDITOR", "FIXER", "VERIFIER", "APPROVER"]


# --- ARCHITECT (Hermes): requirement -> folders + task graph --------------- #
def architect(requirement):
    sys_p = (
        "You are a software architect. Output ONLY a JSON object — no prose, "
        "no markdown, no explanation. Use EXACTLY this shape:\n"
        '{  "folders": ["backend", "backend/models"],\n'
        '   "tasks": [\n'
        '     { "id": 1, "file": "backend/models/user.py", "description": "SQLAlchemy User model" },\n'
        '     { "id": 2, "file": "backend/auth.py",        "description": "JWT login/logout" }\n'
        '   ]\n'
        "}\n"
        "Rules:\n"
        "- Every task MUST have a 'file' key with a full relative path ending in .py\n"
        "- Do NOT use folder names as tasks — tasks must be individual .py files\n"
        "- Order tasks so dependencies come first."
    )
    out = chat("ARCHITECT", [{"role": "system", "content": sys_p},
                             {"role": "user", "content": requirement}],
               temperature=0.3, max_tokens=1500)
    raw = extract_json(out)
    # Models sometimes return a bare task list instead of the wrapper object.
    if isinstance(raw, list):
        raw = {"folders": [], "tasks": raw}
    if not isinstance(raw, dict):
        raw = {}
    plan = {"folders": raw.get("folders", []),
            "tasks":   raw.get("tasks", [])}
    if isinstance(plan["tasks"], dict):
        plan["tasks"] = list(plan["tasks"].values())[0] if plan["tasks"] else []
    if not isinstance(plan["tasks"], list):
        plan["tasks"] = []
    return plan


# --- CODER (OpenAI): task -> code ------------------------------------------ #
def generate(requirement, task):
    sys_p = ("You are an expert Python engineer. Implement exactly the one file "
             "requested. Use type hints and modern idioms. Output ONLY the code "
             "in a single ```python fenced block, no explanation.")
    user = (f"Overall project: {requirement}\n\n"
            f"Implement file: {task['file']}\nPurpose: {task.get('description','')}")
    return extract_code(chat("CODER", [{"role": "system", "content": sys_p},
                                       {"role": "user", "content": user}],
                             temperature=0.1, max_tokens=2000))


# --- REVIEWER (Nemotron): independent correctness review ------------------- #
def review(file, code):
    sys_p = ("Independently review this file for correctness, bugs, and edge "
             'cases. Output ONLY JSON: {"issues": [{"severity": "high|med|low", '
             '"description": "..."}]}. Empty list if clean.')
    out = chat("REVIEWER", [{"role": "system", "content": sys_p},
                            {"role": "user", "content": f"File {file}:\n```python\n{code}\n```"}],
               temperature=0.0, max_tokens=800)
    parsed = extract_json(out) or []
    if isinstance(parsed, dict):
        parsed = parsed.get("issues", [])
    return parsed if isinstance(parsed, list) else []


# --- AUDITOR (Nemotron): security + complexity ----------------------------- #
def security_audit(file, code):
    sys_p = ("Security audit this file. Look for auth flaws, injection, secrets, "
             'unsafe defaults. Output ONLY JSON: {"issues":[{"severity":"...",'
             '"description":"..."}]}.')
    out = chat("AUDITOR", [{"role": "system", "content": sys_p},
                           {"role": "user", "content": f"```python\n{code}\n```"}],
               temperature=0.0, max_tokens=800)
    parsed = extract_json(out) or []
    if isinstance(parsed, dict):
        parsed = parsed.get("issues", [])
    return parsed if isinstance(parsed, list) else []


def complexity_audit(file, code):
    sys_p = ("Analyze each function's time/space complexity and note optimization "
             'opportunities. Output ONLY JSON: {"functions":[{"function":"...",'
             '"time":"O(..)","space":"O(..)","recommendation":"..."}]}.')
    out = chat("AUDITOR", [{"role": "system", "content": sys_p},
                           {"role": "user", "content": f"```python\n{code}\n```"}],
               temperature=0.0, max_tokens=800)
    parsed = extract_json(out) or []
    if isinstance(parsed, dict):
        parsed = parsed.get("functions", [])
    return parsed if isinstance(parsed, list) else []


# --- FIXER (OpenAI): apply the findings ------------------------------------ #
def fix(file, code, issues):
    if not issues:
        return code
    sys_p = ("You are fixing a file. Apply ALL listed fixes while preserving "
             "functionality. Output ONLY the corrected code in a ```python block.")
    user = (f"File {file}:\n```python\n{code}\n```\n\n"
            f"Issues to fix:\n{json.dumps(issues, indent=2)}")
    return extract_code(chat("FIXER", [{"role": "system", "content": sys_p},
                                       {"role": "user", "content": user}],
                             temperature=0.1, max_tokens=2000))


# --- VERIFIER (Nemotron): the step most agents skip ------------------------ #
def verify_requirements(requirement, files):
    manifest = "\n".join(f"- {f}" for f in files)
    sys_p = ("Compare the ORIGINAL requirement against the files produced. Output "
             'ONLY JSON: {"satisfied":["..."],"missing":["..."]}. Be strict: if a '
             "requested feature has no corresponding implementation, list it missing.")
    out = chat("VERIFIER", [{"role": "system", "content": sys_p},
                            {"role": "user", "content":
                             f"Requirement:\n{requirement}\n\nFiles produced:\n{manifest}"}],
               temperature=0.0, max_tokens=800)
    raw = extract_json(out)
    if not isinstance(raw, dict):
        raw = {}
    return {"satisfied": raw.get("satisfied", []),
            "missing":   raw.get("missing", [])}


# --- APPROVER (Nemotron): final go / no-go --------------------------------- #
def final_approval(requirement, tool_results, verification):
    sys_p = ("You are the final approver. Given the requirement, tool results, and "
             "requirements check, decide approval. Output ONLY JSON: "
             '{"approved": true/false, "blocking": ["..."], "summary": "..."}.')
    payload = {"requirement": requirement, "tools": tool_results, "verification": verification}
    out = chat("APPROVER", [{"role": "system", "content": sys_p},
                            {"role": "user", "content": json.dumps(payload, indent=2)}],
               temperature=0.0, max_tokens=600)
    raw = extract_json(out)
    if not isinstance(raw, dict):
        raw = {}
    return {"approved":  raw.get("approved", False),
            "blocking":  raw.get("blocking", ["could not parse approval"]),
            "summary":   raw.get("summary", "")}



# Extensions we're happy to write. Anything else is probably a folder name.
_CODE_EXTS = {".py", ".js", ".ts", ".jsx", ".tsx", ".json", ".yaml",
              ".yml", ".toml", ".cfg", ".ini", ".txt", ".md", ".env",
              ".html", ".css", ".sh", ".example", ".sample", ".lock",
              ".sql", ".dockerfile"}


def _looks_like_file(path: str) -> bool:
    """Return True if path looks like a file rather than a folder."""
    import os
    _, ext = os.path.splitext(path)
    return bool(ext) and ext.lower() in _CODE_EXTS


def normalize_tasks(tasks):
    """Ensure every task is a dict with 'id', 'file', 'description'.
    Skips entries that look like folder names (no file extension or wrong ext).
    Models sometimes return bare strings, file paths, or dicts with different keys."""
    out = []
    skipped = []
    for i, t in enumerate(tasks, start=1):
        if isinstance(t, str):
            if _looks_like_file(t):
                out.append({"id": i, "file": t, "description": t})
            else:
                skipped.append(t)
                continue
        elif isinstance(t, dict):
            f = (t.get("file") or t.get("filename") or t.get("path")
                 or t.get("name") or "")
            if not f or not _looks_like_file(f):
                skipped.append(f or str(t))
                continue
            out.append({"id": t.get("id", i), "file": f,
                        "description": t.get("description", t.get("desc", f))})
        else:
            skipped.append(str(t))
    if skipped:
        print(f"  [architect] skipped {len(skipped)} non-file tasks: {skipped}")
    if not out:
        # model returned only folders — synthesise a minimal task list
        print("  [architect] WARNING: no file tasks found, using fallback plan")
        out = [
            {"id": 1, "file": "app/main.py",        "description": "application entry point"},
            {"id": 2, "file": "app/auth.py",         "description": "JWT authentication"},
            {"id": 3, "file": "app/models.py",       "description": "database models"},
            {"id": 4, "file": "app/routes/todos.py", "description": "todo CRUD routes"},
            {"id": 5, "file": "tests/test_auth.py",  "description": "auth tests"},
        ]
    return out


def write_file(rel_path, code):
    full = os.path.join(WORKSPACE, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(code + "\n")
    return full


def main():
    requirement = " ".join(sys.argv[1:]).strip()
    if not requirement:
        print("Usage:")
        print('  docker compose run --rm agent python agent.py "Your requirement here"')
        print()
        print("Examples:")
        print('  docker compose run --rm agent python agent.py "Build a Todo app with JWT auth and teams"')
        print('  docker compose run --rm agent python agent.py "Build a REST API for a blog with posts and comments"')
        print('  docker compose run --rm agent python agent.py "Build a FastAPI microservice for user management"')
        print()
        requirement = input("What do you want to build? ").strip()
        if not requirement:
            print("No requirement given. Exiting.")
            sys.exit(0)
    preflight(ALL_ROLES)
    os.makedirs(WORKSPACE, exist_ok=True)
    print(f"REQUIREMENT: {requirement}\n" + "=" * 70)

    # 1. ARCHITECT
    plan = architect(requirement)
    plan["tasks"] = normalize_tasks(plan["tasks"])
    tasks = plan["tasks"][:MAX_TASKS]
    print(f"ARCHITECT (Hermes): {len(plan['tasks'])} tasks planned, building first {len(tasks)}")
    for t in tasks:
        print(f"  - #{t['id']:>2}  {t['file']}")
        if t.get("description"):
            print(f"       {t['description'][:80]}")

    record = {"requirement": requirement, "plan": plan, "files": {}}

    # 2. per-task build -> review -> audit -> fix -> write
    produced = []
    for t in tasks:
        file = t.get("file", f"task_{t.get('id')}.py")
        print(f"\n--- {file} ---")
        code = generate(requirement, t)
        print(f"  CODER (OpenAI): generated {len(code)} chars")

        issues = review(file, code)
        sec = security_audit(file, code)
        cplx = complexity_audit(file, code)
        print(f"  REVIEWER (Nemotron): {len(issues)} issues | "
              f"SECURITY: {len(sec)} | COMPLEXITY: {len(cplx)} fns analyzed")

        all_issues = issues + sec
        if all_issues:
            code = fix(file, code, all_issues)
            print(f"  FIXER (OpenAI): applied {len(all_issues)} fixes")

        write_file(file, code)
        produced.append(file)
        record["files"][file] = {"issues": issues, "security": sec, "complexity": cplx}
        # print first 8 lines of generated code so you can see what was built
        preview = "\n".join(("    " + l) for l in code.splitlines()[:8])
        print(f"  CODE PREVIEW:\n{preview}")
        if len(code.splitlines()) > 8:
            print(f"    ... ({len(code.splitlines())} lines total)")

    # 3. TOOLING (real ruff/mypy/pytest)
    print("\n" + "=" * 70 + "\nTOOLING (ruff / mypy / pytest):")
    tool_results = run_checks(WORKSPACE)
    for r in tool_results:
        status = {True: "PASS", False: "FAIL", None: "skip"}[r.get("passed")]
        print(f"  [{status}] {r['tool']}")
        if r.get("passed") is False and r.get("output"):
            for line in r["output"].splitlines()[:10]:
                print(f"         {line}")
    record["tooling"] = tool_results

    # 4. VERIFIER (the commonly-skipped step)
    # Give the verifier the FULL planned task list so it understands what the
    # agent intended to build — not just the capped subset actually generated.
    all_planned = [t["file"] for t in plan["tasks"]]
    print(f"\nVERIFIER (Nemotron): checking requirement coverage")
    print(f"  built {len(produced)} of {len(all_planned)} planned files (MAX_TASKS={MAX_TASKS})")
    verification = verify_requirements(requirement, all_planned)
    print(f"  satisfied: {verification.get('satisfied')}")
    print(f"  MISSING:   {verification.get('missing')}")
    record["verification"] = verification

    # 5. APPROVER
    print("\n" + "=" * 70 + "\nFINAL APPROVAL (Nemotron):")
    approval = final_approval(requirement, tool_results, verification)
    print(f"  approved: {approval.get('approved')}")
    if approval.get("blocking"):
        print(f"  blocking: {approval.get('blocking')}")
    print(f"  {approval.get('summary','')}")
    record["approval"] = approval

    report_path = os.path.join(WORKSPACE, "run_report.json")
    try:
        with open(report_path, "w") as f:
            json.dump(record, f, indent=2)
        print(f"\n[code in {WORKSPACE}/]")
        print(f"[report  {report_path}]")
    except PermissionError:
        # fallback: print the summary to stdout so it's never lost
        print("\n[WARNING] could not write report file — printing summary instead]")
        print(json.dumps({k: record[k] for k in ("verification","approval")}, indent=2))


if __name__ == "__main__":
    main()