"""Start the Streamlit app in the browser (PRD L).

Usage: uv run python scripts/run_app.py [--server.port 8502]
LLM_MODE decides whether cases run live (foundry, costs money) or offline (fake):
LLM_MODE=fake uv run python scripts/run_app.py
Any other flag is passed on to `streamlit run`.
"""

import subprocess
import sys

from src.config import PROJECT_ROOT


def main() -> None:
    """Run `streamlit run src/ui/app.py` and pass its exit code on."""
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(PROJECT_ROOT / "src/ui/app.py"),
        # Streamlit sends anonymous usage statistics unless told not to.
        "--browser.gatherUsageStats",
        "false",
        # Hides Streamlit's "Deploy" button, which has no use here.
        "--client.toolbarMode",
        "minimal",
    ]
    command = command + sys.argv[1:]
    sys.exit(subprocess.run(command, cwd=PROJECT_ROOT).returncode)


if __name__ == "__main__":
    main()
