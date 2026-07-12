from datetime import date
from uuid import uuid4
from zoneinfo import ZoneInfo

from market_pulse_agents.agents.brief_writer_agent import BriefWriterAgent
from market_pulse_agents.agents.fundamental_analyst_agent import FundamentalAnalystAgent
from market_pulse_agents.agents.news_analyst_agent import NewsAnalystAgent
from market_pulse_agents.agents.news_collector_agent import NewsCollectorAgent
from market_pulse_agents.config.settings import Settings
from market_pulse_agents.jobs.calendar import calculate_premarket_window
from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.job import PremarketRunResult
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import SourceTool, ToolRunContext
from market_pulse_agents.tools.finance_news.sample import SampleStableNewsTool
from market_pulse_agents.tools.stock_context.service import StockContextService
from market_pulse_agents.workflows.langgraph_premarket import (
    LangGraphPremarketWorkflow,
    PremarketLLM,
)
from market_pulse_agents.workflows.llm_provider import create_premarket_llm


class PremarketWorkflow:
    def __init__(
        self,
        stock_context_service: StockContextService,
        collector: NewsCollectorAgent,
        news_analyst: NewsAnalystAgent,
        fundamental_analyst: FundamentalAnalystAgent,
        brief_writer: BriefWriterAgent,
        tz: ZoneInfo | None = None,
    ) -> None:
        self._stock_context_service = stock_context_service
        self._collector = collector
        self._news_analyst = news_analyst
        self._fundamental_analyst = fundamental_analyst
        self._brief_writer = brief_writer
        self._tz = tz or ZoneInfo("Asia/Shanghai")

    async def run(
        self,
        stock_code: str,
        trading_date: date | None = None,
        stock_context: StockContext | None = None,
    ) -> PremarketRunResult:
        target_date = trading_date or date.today()
        window = calculate_premarket_window(target_date, tz=self._tz)
        stock_context = stock_context or self._stock_context_service.get_context(stock_code)
        tool_ctx = ToolRunContext(
            trace_id=str(uuid4()),
            window_start=window.window_start,
            window_end=window.window_end,
            stock_context=stock_context,
        )
        collector_result = await self._collector.collect({"stock_code": stock_context.code}, tool_ctx)
        news_analysis = self._news_analyst.analyze(stock_context, collector_result.evidence)
        fundamental = self._fundamental_analyst.analyze(stock_context, collector_result.evidence)
        brief = self._brief_writer.write(
            stock_context,
            news_analysis,
            fundamental,
            collector_result.evidence,
            window,
            warnings=collector_result.warnings,
        )
        return PremarketRunResult(
            status="completed" if collector_result.evidence else "degraded",
            stock_code=stock_context.code,
            trading_date=target_date,
            window=window,
            evidence=collector_result.evidence,
            warnings=collector_result.warnings,
            brief=brief,
        )

    def list_evidence(self) -> list[Evidence]:
        return []


def create_default_workflow(
    use_live_sources: bool = False,
    *,
    llm: PremarketLLM | None = None,
) -> LangGraphPremarketWorkflow:
    tools: list[SourceTool] = []
    if use_live_sources:
        from market_pulse_agents.tools.finance_news.cninfo import CninfoAnnouncementTool
        from market_pulse_agents.tools.finance_news.eastmoney import EastmoneyGlobalNewsTool, EastmoneyStockNewsTool
        from market_pulse_agents.tools.finance_news.tencent import TencentQuoteTool
        from market_pulse_agents.tools.finance_news.ths import ThsRealtimeNewsTool

        tools.extend(
            [
                TencentQuoteTool(),
                EastmoneyStockNewsTool(),
                CninfoAnnouncementTool(),
                EastmoneyGlobalNewsTool(),
                ThsRealtimeNewsTool(),
            ]
        )
    else:
        tools.append(SampleStableNewsTool())

    repository = InMemoryEvidenceRepository()
    settings = Settings.from_env()
    resolved_llm = llm or _create_default_llm(settings)
    stock_context_service = StockContextService() if use_live_sources else StockContextService(live_lookup=None)
    return LangGraphPremarketWorkflow(
        tools=tools,
        repository=repository,
        stock_context_service=stock_context_service,
        llm=resolved_llm,
    )


def _create_default_llm(settings: Settings):
    return create_premarket_llm(settings)
