"""Application logging: one line per message to the console and the log file (ADR-0004).

Logs are for process health. Case data stays in the case store; the recorder logs
only the event type, agent, attempt and case ID.
"""

import logging
from pathlib import Path


def setup_logging(log_path: Path, level: str) -> None:
    """Send log messages at level and above to the console and to log_path.

    Call it once at program start. Calling it again replaces the earlier setup
    instead of adding a second copy of each line.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # force=True removes handlers set up earlier, so lines are never doubled.
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path)],
        force=True,
    )
    # LangGraph logs every retry at INFO with the whole traceback attached. The
    # recorder already logs each failed attempt on one line, so only LangGraph's
    # warnings and errors are kept, unless DEBUG asks for every line.
    if level != "DEBUG":
        logging.getLogger("langgraph").setLevel(logging.WARNING)
    else:
        # NOTSET makes it follow the root level again, in case an earlier setup
        # in this process raised it.
        logging.getLogger("langgraph").setLevel(logging.NOTSET)
