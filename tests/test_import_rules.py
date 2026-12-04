"""Enforce the one-way import direction from the PRD (section P.3).

scripts/, src/ui/ -> src/service/ -> src/orchestration/ -> src/agents/
    -> src/rules/, src/evidence/, src/llm/ -> src/schemas/, src/config.py
src/observability/ and src/storage/ are used only by src/service/ and
src/orchestration/.

Folders that do not exist yet are skipped, so this passes today and guards later
phases. Relative imports (`from . import x`) are not checked; the project uses
absolute imports only.
"""

import ast
from pathlib import Path

from src.config import PROJECT_ROOT

# Frameworks and infrastructure that the pure layers (agents, rules, evidence,
# schemas) must not touch.
INFRASTRUCTURE = ["langgraph", "streamlit", "sqlite3", "anthropic", "langsmith"]

# Each path maps to the module prefixes that code under it must never import.
FORBIDDEN_IMPORTS = {
    "src/schemas": INFRASTRUCTURE
    + [
        "src.rules",
        "src.evidence",
        "src.llm",
        "src.agents",
        "src.orchestration",
        "src.observability",
        "src.storage",
        "src.service",
        "src.ui",
    ],
    "src/rules": INFRASTRUCTURE
    + [
        "src.agents",
        "src.orchestration",
        "src.observability",
        "src.storage",
        "src.service",
        "src.ui",
    ],
    "src/evidence": INFRASTRUCTURE
    + [
        "src.agents",
        "src.orchestration",
        "src.observability",
        "src.storage",
        "src.service",
        "src.ui",
    ],
    # The LLM gateway is the one place allowed to use the anthropic SDK and
    # LangSmith's @traceable.
    "src/llm": [
        "langgraph",
        "streamlit",
        "sqlite3",
        "src.agents",
        "src.orchestration",
        "src.observability",
        "src.storage",
        "src.service",
        "src.ui",
    ],
    "src/agents": INFRASTRUCTURE
    + [
        "src.orchestration",
        "src.observability",
        "src.storage",
        "src.service",
        "src.ui",
    ],
    "src/orchestration": ["streamlit", "src.service", "src.ui"],
    # Observability and storage are used only by the service and orchestration
    # layers, so neither may import the other (CLAUDE.md).
    "src/observability": ["src.storage", "src.orchestration", "src.service", "src.ui"],
    "src/storage": [
        "src.observability",
        "src.orchestration",
        "src.service",
        "src.ui",
    ],
    "src/service": ["streamlit", "src.ui"],
    # The app talks only to the service (PRD L); it may also read the shapes the
    # service returns (src.schemas) and the settings (src.config).
    "src/ui": [
        "langgraph",
        "sqlite3",
        "anthropic",
        "langsmith",
        "src.storage",
        "src.observability",
        "src.orchestration",
        "src.agents",
        "src.rules",
        "src.evidence",
        "src.llm",
    ],
    # Configuration sits at the bottom, so it may not import anything from the project.
    "src/config.py": ["src"],
}


def python_files(path: Path) -> list[Path]:
    """Return the file itself, every .py file in a folder, or none if missing."""
    if not path.exists():
        return []
    if path.is_file():
        return [path]
    files = []
    for file in sorted(path.rglob("*.py")):
        files.append(file)
    return files


def imported_modules(file: Path) -> list[str]:
    """Return the names of the modules a Python file imports with absolute imports."""
    tree = ast.parse(file.read_text())
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.append(alias.name)
        if isinstance(node, ast.ImportFrom):
            # level 0 means an absolute import; module is None for "from . import x".
            if node.level == 0 and node.module is not None:
                modules.append(node.module)
    return modules


def is_forbidden(module: str, forbidden: list[str]) -> bool:
    """Tell whether a module is a forbidden one or lives inside a forbidden one."""
    for prefix in forbidden:
        # Compare whole name parts, so "langgraph.graph" matches "langgraph"
        # but "langgraphx" does not.
        if module == prefix or module.startswith(prefix + "."):
            return True
    return False


def find_forbidden_imports(path: Path, forbidden: list[str]) -> list[str]:
    """List every forbidden import under a path as "file: module"."""
    violations = []
    for file in python_files(path):
        for module in imported_modules(file):
            if is_forbidden(module, forbidden):
                violations.append(f"{file}: {module}")
    return violations


def test_no_layer_imports_a_forbidden_module():
    violations = []

    for relative_path in FORBIDDEN_IMPORTS:
        path = PROJECT_ROOT / relative_path
        forbidden = FORBIDDEN_IMPORTS[relative_path]
        violations = violations + find_forbidden_imports(path, forbidden)

    assert violations == []


def test_finder_reports_a_forbidden_import(tmp_path):
    bad_file = tmp_path / "agent.py"
    bad_file.write_text("from langgraph.graph import StateGraph\n")

    violations = find_forbidden_imports(tmp_path, ["langgraph"])

    assert violations == [f"{bad_file}: langgraph.graph"]


def test_finder_ignores_an_allowed_import(tmp_path):
    good_file = tmp_path / "agent.py"
    good_file.write_text("import pydantic\n")

    violations = find_forbidden_imports(tmp_path, ["langgraph"])

    assert violations == []
