"""Small, explicit builders for test data. Each returns a fresh object every call."""

import json
import threading
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pydantic import BaseModel, JsonValue

from src.config import PROJECT_ROOT, Settings
from src.evidence.dataset import load_scenario_application
from src.evidence.source_store import SourceStore
from src.llm.client import LLMResult
from src.llm.fake import FakeLLMClient, load_offline_answers
from src.observability.recorder import TraceRecorder
from src.orchestration.context import RunContext
from src.rules.intake_rules import run_intake_rules
from src.rules.policy import UnderwritingPolicy, load_policy
from src.schemas.application import NormalizedApplication
from src.schemas.case import CaseRecord, CaseStatus, Escalation
from src.schemas.common import AgentName, Fact, Issue, IssueSeverity, IssueType
from src.schemas.enrichment import (
    Conflict,
    ConflictSeverity,
    ConflictType,
    EnrichmentResult,
    Lookup,
    LookupStatus,
)
from src.schemas.evidence import EvidenceRef, EvidenceStatus
from src.schemas.intake import IntakeResult, Processability
from src.schemas.recommendation import (
    GateId,
    GateResult,
    Outcome,
    ReasonCode,
    Recommendation,
)
from src.schemas.risk import RiskAssessment, RiskBand, RiskFactor
from src.schemas.scenario import Scenario, ScenarioCatalogue
from src.schemas.sources import SourceType
from src.schemas.trace import CaseEvent, EventType
from src.service.build import Components
from src.service.case_service import submit_case
from src.storage.case_store import CaseStore

# Fixed paths into the repo, so tests never depend on a local .env file.
POLICY_PATH = PROJECT_ROOT / "data/policy/underwriting_policy.toml"
SYNTHETIC_DIR = PROJECT_ROOT / "data/synthetic"
AGENT_IO_DIR = PROJECT_ROOT / "tests/fixtures/agent_io"


def minimal_raw_application() -> dict:
    """Return the smallest application payload that is structurally valid."""
    return {
        "application_id": "APP-9001",
        "submitted_at": "2026-11-02T14:05:00Z",
        "applicant": {},
        "vehicle": {},
    }


def make_evidence_ref() -> EvidenceRef:
    """Return an evidence reference to a claims record field."""
    return EvidenceRef(source_id="CLM-88213", field_path="/claims/0/fault")


def make_intake_result() -> IntakeResult:
    """Return a PARTIAL intake result with one fact and one missing-field issue."""
    fact = Fact(
        fact_id="F-001",
        name="annual_mileage",
        value=12000,
        evidence=[
            EvidenceRef(source_id="APP-9001", field_path="/vehicle/annual_mileage")
        ],
        evidence_status=EvidenceStatus.VERIFIED,
    )
    issue = Issue(
        issue_id="I-001",
        agent=AgentName.INTAKE,
        issue_type=IssueType.MISSING,
        severity=IssueSeverity.CRITICAL,
        field_path="/applicant/date_of_birth",
        message="Date of birth is missing.",
        evidence=[],
    )
    return IntakeResult(
        application=None,
        processability=Processability.PARTIAL,
        facts=[fact],
        issues=[issue],
    )


def make_enrichment_result() -> EnrichmentResult:
    """Return an enrichment result with one claims hit, one fact and one conflict."""
    lookup = Lookup(
        source_type=SourceType.CLAIMS,
        lookup_key={"license_number": "RE447192", "date_of_birth": "1991-06-03"},
        status=LookupStatus.HIT,
        record_id="CLM-88213",
    )
    fact = Fact(
        fact_id="R-003",
        name="at_fault_accidents",
        value=1,
        evidence=[make_evidence_ref()],
        evidence_status=EvidenceStatus.VERIFIED,
    )
    conflict = Conflict(
        conflict_id="CF-01",
        conflict_type=ConflictType.UNDISCLOSED_ACCIDENT,
        severity=ConflictSeverity.HIGH,
        description="Disclosed 0 accidents; claims history shows 1 at fault.",
        evidence=[make_evidence_ref()],
    )
    return EnrichmentResult(
        lookups=[lookup],
        source_snapshots={"CLM-88213": {"record_id": "CLM-88213", "claims": []}},
        record_facts=[fact],
        conflicts=[conflict],
        data_gaps=[],
    )


def make_risk_assessment() -> RiskAssessment:
    """Return a risk assessment of 32 points with one at-fault accident factor."""
    factor = RiskFactor(
        factor_id="RF-01",
        rule_id="R-ACCIDENT-AT-FAULT",
        label="At-fault accident in the last 36 months",
        points=12,
        input_fact_ids=["R-003"],
        evidence=[make_evidence_ref()],
    )
    return RiskAssessment(
        score=32,
        band=RiskBand.APPROVE,
        base_points=20,
        factors=[factor],
        knockouts=[],
        referrals=[],
        missing_inputs=[],
        policy_version="2026.12-illustrative",
    )


def make_recommendation() -> Recommendation:
    """Return a REFER recommendation where a HIGH conflict fired gate G3."""
    gate = GateResult(
        gate_id=GateId.G3,
        reason_code=ReasonCode.MATERIAL_CONFLICT,
        detail="CF-01 is unresolved.",
    )
    return Recommendation(
        outcome=Outcome.REFER,
        allowed_outcomes=[Outcome.REFER],
        gates_fired=[gate],
        reason_codes=[ReasonCode.MATERIAL_CONFLICT],
        llm_proposed_outcome=Outcome.REFER,
        override_reason=None,
        rationale="The undisclosed accident needs a human look.",
        key_factors=["RF-01"],
        cited_evidence=[make_evidence_ref()],
        cited_evidence_status=EvidenceStatus.VERIFIED,
        unresolved_issues=["CF-01 is unresolved."],
        limitations=[],
        reviewer_checklist=["Ask the applicant about claim C-5521."],
        rejected_llm_items=[],
    )


def make_source_store() -> SourceStore:
    """Return a source store over the real synthetic source files."""
    return SourceStore(SYNTHETIC_DIR / "sources")


def load_application_raw(application_id: str) -> dict:
    """Return one synthetic application file as the plain dict a case receives."""
    path = SYNTHETIC_DIR / "applications" / f"{application_id}.json"
    return json.loads(path.read_text())


def load_agent_io(agent: str, name: str) -> dict:
    """Return one scripted LLM answer from tests/fixtures/agent_io/<agent>/."""
    path = AGENT_IO_DIR / agent / f"{name}.json"
    return json.loads(path.read_text())


def make_app_1004_snapshots() -> dict:
    """Return APP-1004's claims record as it would be snapshotted into the case."""
    claims = make_source_store().find_claims("RE447192", date(1991, 6, 3))
    assert claims is not None
    return {"CLM-88213": claims.model_dump(mode="json")}


def make_policy() -> UnderwritingPolicy:
    """Return the real underwriting policy."""
    return load_policy(POLICY_PATH)


def make_normalized_application(application_id: str) -> NormalizedApplication:
    """Return a synthetic application after the Python half of Intake has run."""
    result = run_intake_rules(load_application_raw(application_id), make_policy())
    assert result.application is not None
    return result.application


def find_fact(facts: list[Fact], name: str) -> Fact:
    """Return the one fact with this name; fail the test if there is none."""
    for fact in facts:
        if fact.name == name:
            return fact
    raise AssertionError(f"no fact named {name}")


def make_fact(
    name: str,
    value: JsonValue,
    status: EvidenceStatus = EvidenceStatus.VERIFIED,
    fact_id: str = "R-001",
) -> Fact:
    """Return one fact with one evidence pointer, verified unless told otherwise."""
    return Fact(
        fact_id=fact_id,
        name=name,
        value=value,
        evidence=[EvidenceRef(source_id="MVR-OH-TEST", field_path=f"/{name}")],
        evidence_status=status,
    )


def load_scenarios() -> list[Scenario]:
    """Return every scenario in the catalogue, in file order."""
    path = SYNTHETIC_DIR / "scenarios.json"
    return ScenarioCatalogue.model_validate_json(path.read_text()).scenarios


def scenario_ids() -> list[str]:
    """Return every scenario ID, for naming parametrized test cases."""
    ids = []
    for scenario in load_scenarios():
        ids.append(scenario.scenario_id)
    return ids


class PromptCapturingClient:
    """Passes each call on to another client and keeps the user prompt it was sent."""

    def __init__(self, inner):
        self.inner = inner
        self.user_prompts = []

    def complete(self, agent, deployment, effort, system, user, output_type):
        self.user_prompts.append(user)
        return self.inner.complete(agent, deployment, effort, system, user, output_type)


class SampleOutput(BaseModel):
    """A tiny stand-in for an agent's LLM-facing model, for the LLM gateway tests."""

    summary: str
    flagged: bool


# A fixed moment, so tests never depend on the real clock.
FIXED_TIME = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)


def make_case_record(
    case_id: str = "C-1", llm_mode: str = "fake", submitted_at: datetime = FIXED_TIME
) -> CaseRecord:
    """Return a new, unfinished (RUNNING) case for SCN-01's application."""
    return CaseRecord(
        case_id=case_id,
        application_id="APP-1001",
        scenario_id="SCN-01",
        llm_mode=llm_mode,
        submitted_at=submitted_at,
        final_state=None,
        langsmith_run_id=None,
        status=CaseStatus.RUNNING,
        outcome=None,
        decided_at=None,
    )


def make_succeeded_event(
    case_id: str = "C-1", seq: int = 1, cost_usd: float | None = 0.01
) -> CaseEvent:
    """Return a successful intake attempt event whose LLM call cost cost_usd."""
    return CaseEvent(
        case_id=case_id,
        seq=seq,
        type=EventType.ATTEMPT_SUCCEEDED,
        agent=AgentName.INTAKE,
        attempt=1,
        ts=FIXED_TIME,
        payload={"deployment": "claude-sonnet-5", "cost_usd": cost_usd},
    )


def make_failure_escalation(
    agent: AgentName = AgentName.RISK_SCORING,
    reason_code: ReasonCode = ReasonCode.PIPELINE_FAILURE,
) -> Escalation:
    """Return the escalation the error handler writes after an agent's 3 timeouts."""
    error_type = "timeout"
    if reason_code == ReasonCode.MODEL_REFUSAL:
        error_type = "refusal"
    return Escalation(
        reason_code=reason_code,
        failed_agent=agent,
        error_type=error_type,
        attempts=3,
    )


def make_settings(**changes) -> Settings:
    """Return settings with fixed values that no env file or variable can change.

    Arguments replace the fixed values, for example make_settings(us_data_zone=True).
    """
    # Passed in directly, these win over environment variables, so a developer's
    # own LLM_MODE or prices can never change a test's result.
    values = {
        "llm_mode": "fake",
        "opus_deployment": "claude-opus-5",
        "sonnet_deployment": "claude-sonnet-5",
        "model_intake": "sonnet",
        "model_enrichment": "sonnet",
        "model_risk_scoring": "sonnet",
        "model_recommendation": "opus",
        "effort_intake": "low",
        "effort_enrichment": "low",
        "effort_risk_scoring": "medium",
        "effort_recommendation": "medium",
        "opus_price_input_per_mtok": 5.0,
        "opus_price_output_per_mtok": 25.0,
        "sonnet_price_input_per_mtok": 2.0,
        "sonnet_price_output_per_mtok": 10.0,
        "us_data_zone": False,
        "us_data_zone_price_multiplier": 1.1,
        "max_budget_usd": 350.0,
        # No waits between retries, so retry tests stay fast.
        "max_attempts": 3,
        "retry_initial_seconds": 0.0,
        "retry_backoff_factor": 2.0,
        "retry_max_seconds": 10.0,
        "retry_jitter": False,
        "policy_path": POLICY_PATH,
        "synthetic_data_dir": SYNTHETIC_DIR,
        "langsmith_tracing": False,
    }
    for name in changes:
        values[name] = changes[name]
    return Settings(_env_file=None, **values)


def make_llm_result(
    deployment: str = "claude-opus-5",
    input_tokens: int = 1_000,
    output_tokens: int = 200,
) -> LLMResult:
    """Return a successful LLM call's details, with a tiny sample answer."""
    return LLMResult[SampleOutput](
        output=SampleOutput(summary="Clean record.", flagged=False),
        deployment=deployment,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=1_500,
        stop_reason="end_turn",
        request_id="req_1",
    )


class FixedClock:
    """A clock for tests: each call returns the next of the given times."""

    def __init__(self, times):
        self.times = list(times)

    def __call__(self):
        return self.times.pop(0)


def make_run_context(tmp_path, scenario_id: str = "SCN-01", llm=None) -> RunContext:
    """Return a run context for case C-1 with the scenario's offline LLM answers.

    The case store is a fresh file in the test's folder, and the case row exists;
    stored_events(tmp_path) reads back what the run recorded.
    Pass llm to use another client instead of the offline answers.
    """
    if llm is None:
        llm = FakeLLMClient(load_offline_answers(SYNTHETIC_DIR, scenario_id))
    store = CaseStore(tmp_path / "underwriting.sqlite")
    store.create_case(make_case_record("C-1"))
    settings = make_settings()
    clock = FixedClock([FIXED_TIME] * 50)
    recorder = TraceRecorder(store.append_event, "C-1", settings, clock)
    return RunContext(llm, make_source_store(), make_policy(), recorder, settings)


def load_scenario_raw(scenario_id: str) -> dict:
    """Return the submitted application of a scenario, as plain JSON data."""
    return load_scenario_application(SYNTHETIC_DIR, scenario_id)


def make_components(tmp_path) -> Components:
    """Return the run parts with a fresh case store in the test's folder."""
    store = CaseStore(tmp_path / "underwriting.sqlite")
    return Components(store, make_source_store(), make_policy(), None)


def submit_scenario(
    components: Components,
    scenario_id: str = "SCN-01",
    llm=None,
    settings: Settings | None = None,
) -> CaseRecord:
    """Submit a scenario's application with a fixed clock; return the case.

    llm defaults to the scenario's offline answers, settings to make_settings().
    """
    if llm is None:
        llm = offline_llm(scenario_id)
    if settings is None:
        settings = make_settings()
    clock = FixedClock([FIXED_TIME] * 50)
    raw = load_scenario_raw(scenario_id)
    return submit_case(raw, scenario_id, llm, components, settings, clock)


def offline_llm(scenario_id: str = "SCN-01") -> FakeLLMClient:
    """Return a fake client with a scenario's offline answers."""
    return FakeLLMClient(load_offline_answers(SYNTHETIC_DIR, scenario_id))


class FailingLLMClient:
    """Wraps an LLM client; one agent's first calls raise the given errors, in order.

    Once the errors are used up, that agent's calls are passed on like the others.
    """

    def __init__(self, inner, agent, errors):
        self.inner = inner
        self.agent = agent
        self.errors = list(errors)

    def complete(self, agent, deployment, effort, system, user, output_type):
        if agent == self.agent and self.errors:
            raise self.errors.pop(0)
        return self.inner.complete(agent, deployment, effort, system, user, output_type)


class ExplodingLLMClient:
    """An LLM client that must never be called."""

    def complete(self, agent, deployment, effort, system, user, output_type):
        raise AssertionError("no LLM call was expected")


class LangSmithStandInHandler(BaseHTTPRequestHandler):
    """Answers LangSmith's requests with {} and keeps each request body.

    It inherits from the standard library's handler because that is how
    http.server is used. Answering /info with {} also keeps the client from
    compressing, so the bodies can be searched as text.
    """

    def reply(self):
        length = int(self.headers.get("Content-Length", 0))
        self.server.bodies.append(self.rfile.read(length))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def do_GET(self):
        self.reply()

    def do_POST(self):
        self.reply()

    def do_PATCH(self):
        self.reply()

    def log_message(self, *args):
        """Keep the test output quiet."""


def start_langsmith_stand_in() -> ThreadingHTTPServer:
    """Start a local LangSmith stand-in on a free port; nothing leaves the machine."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), LangSmithStandInHandler)
    server.bodies = []
    # A short poll interval makes shutdown() return quickly at the end of a test.
    thread = threading.Thread(target=server.serve_forever, args=[0.05], daemon=True)
    thread.start()
    return server


def stand_in_url(server: ThreadingHTTPServer) -> str:
    """Return the address of a running stand-in server."""
    return f"http://127.0.0.1:{server.server_address[1]}"


def stored_events(tmp_path) -> list[CaseEvent]:
    """Return the events a make_run_context run stored for case C-1."""
    return CaseStore(tmp_path / "underwriting.sqlite").load_events("C-1")
