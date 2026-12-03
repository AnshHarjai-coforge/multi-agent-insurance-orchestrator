"""The case store: one SQLite file with the cases and case_events tables (PRD E.5)."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from src.schemas.case import CaseRecord, CaseStatus
from src.schemas.recommendation import Outcome
from src.schemas.trace import CaseEvent

# Each statement is safe to run on every start: it does nothing if the table exists.
CREATE_CASES = """
CREATE TABLE IF NOT EXISTS cases (
    case_id TEXT PRIMARY KEY,
    application_id TEXT NOT NULL,
    scenario_id TEXT,
    llm_mode TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    final_state TEXT,
    langsmith_run_id TEXT,
    status TEXT NOT NULL,
    outcome TEXT,
    decided_at TEXT
)
"""

# The primary key (case_id, seq) makes a repeated seq fail, so events are only
# ever appended, never replaced.
CREATE_CASE_EVENTS = """
CREATE TABLE IF NOT EXISTS case_events (
    case_id TEXT NOT NULL REFERENCES cases (case_id),
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    agent TEXT,
    attempt INTEGER,
    ts TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (case_id, seq)
)
"""

# Adds up the cost recorded on every event of a live (foundry) case. SUM skips
# events with no cost: a case event, or a call whose tokens are unknown (a timeout).
LIVE_SPEND = """
SELECT COALESCE(SUM(json_extract(case_events.payload, '$.cost_usd')), 0)
FROM case_events JOIN cases ON cases.case_id = case_events.case_id
WHERE cases.llm_mode = 'foundry'
"""


# The Python values this store passes to SQLite: text, whole numbers, or NULL.
SqlValue = str | int | None


def to_json(data: JsonValue) -> str:
    """Write data as JSON text, keeping letters such as "é" as they are."""
    return json.dumps(data, ensure_ascii=False)


def case_from_row(row: Any) -> CaseRecord:
    """Turn one row of the cases table, in column order, into a CaseRecord."""
    final_state = None
    if row[5] is not None:
        final_state = json.loads(row[5])
    return CaseRecord(
        case_id=row[0],
        application_id=row[1],
        scenario_id=row[2],
        llm_mode=row[3],
        submitted_at=row[4],
        final_state=final_state,
        langsmith_run_id=row[6],
        status=row[7],
        outcome=row[8],
        decided_at=row[9],
    )


class CaseStore:
    """Saves cases and their events in one SQLite file, and reads them back.

    A new connection is opened for each operation, so one store can be shared by
    several cases running on different threads (sqlite3 connections cannot be).
    """

    def __init__(self, database_path: Path) -> None:
        """Create the file, its folder and both tables if they do not exist yet."""
        self.database_path = database_path
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.write(CREATE_CASES, [])
        self.write(CREATE_CASE_EVENTS, [])

    def write(self, sql: str, values: list[SqlValue]) -> None:
        """Run one statement that changes the file, and save the change."""
        # closing() closes the connection even when the statement fails.
        with closing(sqlite3.connect(self.database_path)) as connection:
            # SQLite checks REFERENCES (an event's case must exist) only when
            # each connection asks it to.
            connection.execute("PRAGMA foreign_keys = ON")
            # "with connection" saves (commits) on success and undoes the
            # change (rolls back) on an error.
            with connection:
                connection.execute(sql, values)

    def read(self, sql: str, values: list[SqlValue]) -> list[Any]:
        """Run one query and return all its rows."""
        with closing(sqlite3.connect(self.database_path)) as connection:
            return connection.execute(sql, values).fetchall()

    def create_case(self, record: CaseRecord) -> None:
        """Add a new case row.

        Raises:
            sqlite3.IntegrityError: a case with this case_id already exists.
        """
        final_state = None
        if record.final_state is not None:
            final_state = to_json(record.final_state)
        decided_at = None
        if record.decided_at is not None:
            decided_at = record.decided_at.isoformat()
        self.write(
            "INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                record.case_id,
                record.application_id,
                record.scenario_id,
                record.llm_mode,
                record.submitted_at.isoformat(),
                final_state,
                record.langsmith_run_id,
                record.status,
                record.outcome,
                decided_at,
            ],
        )

    def save_final_state(self, case_id: str, final_state: dict[str, JsonValue]) -> None:
        """Store the graph's last state on the case, which marks it finished."""
        self.write(
            "UPDATE cases SET final_state = ? WHERE case_id = ?",
            [to_json(final_state), case_id],
        )

    def finish_case(
        self,
        case_id: str,
        final_state: dict[str, JsonValue],
        outcome: Outcome,
        decided_at: datetime,
    ) -> None:
        """Store the graph's last state and the decision, and mark the case DECIDED."""
        self.write(
            "UPDATE cases SET final_state = ?, status = ?, outcome = ?, decided_at = ?"
            " WHERE case_id = ?",
            [
                to_json(final_state),
                CaseStatus.DECIDED,
                outcome,
                decided_at.isoformat(),
                case_id,
            ],
        )

    def load_case(self, case_id: str) -> CaseRecord:
        """Read one case.

        Raises:
            KeyError: no case has this case_id.
        """
        rows = self.read("SELECT * FROM cases WHERE case_id = ?", [case_id])
        if not rows:
            raise KeyError(f"no case {case_id}")
        return case_from_row(rows[0])

    def list_cases(self, status: CaseStatus | None) -> list[CaseRecord]:
        """Return every case, or only those with the given status, oldest first."""
        if status is None:
            rows = self.read("SELECT * FROM cases ORDER BY submitted_at", [])
        else:
            rows = self.read(
                "SELECT * FROM cases WHERE status = ? ORDER BY submitted_at", [status]
            )
        records = []
        for row in rows:
            records.append(case_from_row(row))
        return records

    def append_event(self, event: CaseEvent) -> None:
        """Add one event to the end of a case's timeline.

        Raises:
            sqlite3.IntegrityError: the case already has an event with this seq.
        """
        self.write(
            "INSERT INTO case_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                event.case_id,
                event.seq,
                event.type,
                event.agent,
                event.attempt,
                event.ts.isoformat(),
                to_json(event.payload),
            ],
        )

    def load_events(self, case_id: str) -> list[CaseEvent]:
        """Read a case's events in the order they happened."""
        rows = self.read(
            "SELECT * FROM case_events WHERE case_id = ? ORDER BY seq", [case_id]
        )
        events = []
        for row in rows:
            events.append(
                CaseEvent(
                    case_id=row[0],
                    seq=row[1],
                    type=row[2],
                    agent=row[3],
                    attempt=row[4],
                    ts=row[5],
                    payload=json.loads(row[6]),
                )
            )
        return events

    def live_spend_usd(self) -> float:
        """Return the total measured cost of every live LLM call, in USD (PRD M.5)."""
        rows = self.read(LIVE_SPEND, [])
        return float(rows[0][0])
