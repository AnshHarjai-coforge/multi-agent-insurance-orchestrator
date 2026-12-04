"""Simulated LLM timeouts for the failure demo and tests (PRD N, lab Part 5)."""

from pydantic import BaseModel

from src.config import Effort
from src.llm.client import LLMClient, LLMResult
from src.llm.errors import RetryableError
from src.schemas.common import AgentName
from src.schemas.scenario import FaultPlan


class FaultInjectingLLMClient:
    """Wraps any LLM client and makes the planned agent's first calls time out.

    It wraps the fake client or the real Foundry client, so the failure demo also
    runs against the live model. One instance serves one case, so the count of
    calls starts at zero for every case.
    """

    def __init__(self, inner: LLMClient, plan: FaultPlan) -> None:
        """Keep the client to pass calls on to and the plan of timeouts."""
        self.inner = inner
        self.plan = plan
        # Counts only the planned agent's calls, so other agents never use up
        # the planned timeouts.
        self.planned_agent_calls = 0

    def complete[OutputT: BaseModel](
        self,
        agent: AgentName,
        deployment: str,
        effort: Effort,
        system: str,
        user: str,
        output_type: type[OutputT],
    ) -> LLMResult[OutputT]:
        """Raise a simulated timeout if planned, or else pass the call on.

        Raises:
            RetryableError: a simulated timeout, with unknown token counts like a
                real one. Any error from the wrapped client is passed on unchanged.
        """
        if agent == self.plan.agent:
            self.planned_agent_calls = self.planned_agent_calls + 1
            if self.planned_agent_calls <= self.plan.timeouts:
                raise RetryableError(
                    "timeout", "simulated timeout (fault plan)", None, None
                )
        return self.inner.complete(agent, deployment, effort, system, user, output_type)


def parse_fault_flag(text: str) -> FaultPlan | None:
    """Read a --fault flag: "risk_scoring:2" is a plan, "none" is no fault."""
    raise NotImplementedError
