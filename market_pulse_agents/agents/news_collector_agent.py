import asyncio
from pydantic import BaseModel, Field

from market_pulse_agents.repositories.evidence_repository import EvidenceRepository
from market_pulse_agents.schemas.evidence import Evidence, EvidenceDraft
from market_pulse_agents.tools.base import SourceTool, ToolRunContext


class CollectorResult(BaseModel):
    evidence: list[Evidence] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class NewsCollectorAgent:
    def __init__(
        self,
        tools: list[SourceTool[dict, list[EvidenceDraft]]],
        repository: EvidenceRepository,
    ) -> None:
        self._tools = tools
        self._repository = repository

    async def collect(self, input: dict, ctx: ToolRunContext) -> CollectorResult:
        serial_tools = [tool for tool in self._tools if getattr(tool, "serial", False)]
        parallel_tools = [tool for tool in self._tools if not getattr(tool, "serial", False)]

        outcomes = []
        for tool in serial_tools:
            outcomes.append(await self._run_tool(tool, input, ctx))
        if parallel_tools:
            outcomes.extend(
                await asyncio.gather(
                    *(self._run_tool(tool, input, ctx) for tool in parallel_tools),
                    return_exceptions=False,
                )
            )

        drafts: list[EvidenceDraft] = []
        warnings: list[str] = []
        for outcome in outcomes:
            if isinstance(outcome, str):
                warnings.append(outcome)
            else:
                drafts.extend(outcome)

        evidence = self._repository.upsert_many(drafts)
        return CollectorResult(evidence=evidence, warnings=warnings)

    async def _run_tool(
        self,
        tool: SourceTool[dict, list[EvidenceDraft]],
        input: dict,
        ctx: ToolRunContext,
    ) -> list[EvidenceDraft] | str:
        try:
            result = await tool.run(input, ctx)
        except Exception as exc:  # noqa: BLE001 - tool failures must degrade the job
            return f"{tool.name}: exception {exc}"

        if not result.ok:
            if result.error is None:
                return f"{result.source}: unknown error"
            return f"{result.source}: {result.error.code} {result.error.message}"
        return result.data or []
