"""How one case of a batch ended, for scripts/run_batch.py."""

from pydantic import BaseModel


class BatchCaseResult(BaseModel):
    """One case of a batch: the line to print, and whether it was decided.

    decided is False when the case stopped before a decision (a missing file,
    a bug, the spending cap). The script then exits with code 1, so a CI smoke
    run fails instead of printing "stopped" and passing.
    """

    line: str
    decided: bool
