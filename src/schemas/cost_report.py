"""The rows of the cost and latency report (PRD M.4): per case, per agent, and totals.

Only decided live cases are measured. A timed-out call's tokens are unknown, so
its cost is not included; the report counts such attempts instead (R7).
"""

from pydantic import BaseModel

from src.schemas.common import AgentName
from src.schemas.recommendation import Outcome


class CaseCostRow(BaseModel):
    """One case: how long it took, where the time went, and what it cost."""

    case_id: str
    scenario_id: str | None
    outcome: Outcome
    # Submit to system decision, as the person waiting sees it.
    wall_ms: int
    # The agents' attempts added up; the rest of wall_ms is the graph and store.
    agent_ms: int
    # The part of agent_ms spent waiting for the model; the rest is Python.
    llm_ms: int
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    # Attempts beyond each agent's first, added up over the agents.
    retries: int
    # For each agent that retried, the time from its first attempt's start to
    # its last attempt's start: the failed attempts and the waits between them.
    retry_overhead_ms: int
    # The measured cost of each agent's attempts before its last one.
    retry_cost_usd: float
    # Failed attempts with no token count (a timeout); their cost is unknown and
    # is not in cost_usd.
    unknown_token_attempts: int


class AgentCostRow(BaseModel):
    """One agent across all the cases: its attempt times, tokens and cost share."""

    agent: AgentName
    attempts: int
    mean_ms: float
    p50_ms: int
    p95_ms: int
    # The mean time of the model call alone, over the attempts that made one.
    mean_llm_ms: float
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    # This agent's part of the cost of all agents, from 0 to 1.
    cost_share: float


class CostSummary(BaseModel):
    """All the cases together: latency and cost, mean, p95 and total."""

    cases: int
    mean_wall_ms: float
    p50_wall_ms: int
    p95_wall_ms: int
    total_cost_usd: float
    mean_cost_usd: float
    p95_cost_usd: float
    # Cases decided per hour, from the first submission to the last decision.
    # It measures a batch's throughput only when the cases came from one batch.
    cases_per_hour: float
