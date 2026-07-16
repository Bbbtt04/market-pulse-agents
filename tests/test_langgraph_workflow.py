import asyncio
from datetime import date, datetime

import pytest

from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.repositories.evidence_repository import make_evidence
from market_pulse_agents.schemas.analysis import KeyEvent, NewsAnalysis
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.rag import RAGChunkMatch, RAGIngestionSummary, RAGSearchResponse
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.finance_news.sample import SampleStableNewsTool
from market_pulse_agents.workflows.langgraph_premarket import (
    LangGraphPremarketWorkflow,
    OpenAIPremarketLLM,
    PremarketLLMOutput,
    create_premarket_graph,
    render_fact_only_brief,
    select_evidence_for_prompt,
)
from market_pulse_agents.config.settings import Settings
from market_pulse_agents.workflows.llm_provider import (
    LLMProviderConfigurationError,
    create_chat_llm,
    create_premarket_llm,
)
from market_pulse_agents.workflows.premarket_workflow import _create_default_llm
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.services.rag_trace import default_rag_trace_store


class FakePremarketLLM:
    def __init__(self) -> None:
        self.called = False

    def summarize(self, stock_context, evidence, window) -> PremarketLLMOutput:
        self.called = True
        return PremarketLLMOutput(
            title=f"{stock_context.name}盘前消息",
            analysis=NewsAnalysis(
                stock_code=stock_context.code,
                key_events=[
                    KeyEvent(
                        title="公开消息摘要",
                        event_type="announcement",
                        summary="公司披露公开公告，需以原文为准。",
                        impact_path="仅整理公开信息，不构成投资建议。",
                        sentiment="neutral",
                        confidence="high",
                        evidence_ids=[evidence[0].id],
                    )
                ],
            ),
            factual_markdown="## 今日公开消息\n- 公司披露公开公告，需以原文为准。",
        )


class FakeRAGService:
    def __init__(self) -> None:
        self.ingested = 0

    def ingest_evidence(self, evidence, trace_id, stock_code=None):
        self.ingested = len(evidence)
        return RAGIngestionSummary(
            trace_id=trace_id,
            knowledge_base_id="kb-1",
            documents_seen=len(evidence),
            documents_created=len(evidence),
            chunks_created=len(evidence),
            embeddings_created=len(evidence),
        )

    def search(self, query, trace_id, stock_code=None, **kwargs):
        self.search_stock_code = stock_code
        self.search_kwargs = kwargs
        return RAGSearchResponse(
            query=query,
            stock_code=stock_code,
            trace_id=trace_id,
            matches=[
                RAGChunkMatch(
                    id="chunk-1",
                    document_id="doc-1",
                    knowledge_base_id="kb-1",
                    title="RAG 关联交易公告",
                    content="RAG 检索到的关联交易公告正文。",
                    source="RAG 测试库",
                    source_type="announcement",
                    stock_codes=[stock_code] if stock_code else [],
                    similarity=0.91,
                )
            ],
        )

    match_to_evidence = staticmethod(RAGService.match_to_evidence)


def test_langgraph_premarket_graph_contains_expected_nodes():
    graph = create_premarket_graph()

    assert graph.get_graph().nodes.keys() >= {
        "prepare_context",
        "collect_sources",
        "persist_documents",
        "retrieve_context",
        "summarize_with_llm",
        "compliance_check",
        "write_brief",
    }


def test_default_llm_factory_uses_openai_when_key_is_configured():
    llm = _create_default_llm(
        Settings(
            llm_provider="openai",
            openai_api_key="test-key",
            openai_model="gpt-4.1-mini",
        )
    )

    assert isinstance(llm, OpenAIPremarketLLM)


def test_llm_provider_uses_deepseek_openai_compatible_defaults(monkeypatch):
    captured = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema):
            return object()

    monkeypatch.setattr("langchain_openai.ChatOpenAI", FakeChatOpenAI)

    llm = create_premarket_llm(Settings(llm_provider="deepseek", deepseek_api_key="test-key"))

    assert isinstance(llm, OpenAIPremarketLLM)
    assert captured == {
        "api_key": "test-key",
        "model": "deepseek-chat",
        "temperature": 0,
        "base_url": "https://api.deepseek.com",
        "model_kwargs": {"response_format": {"type": "json_object"}},
    }


def test_chat_llm_disables_deepseek_json_response_mode(monkeypatch):
    captured = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def with_structured_output(self, schema):
            return object()

    monkeypatch.setattr("langchain_openai.ChatOpenAI", FakeChatOpenAI)

    llm = create_chat_llm(Settings(llm_provider="deepseek", deepseek_api_key="test-key"))

    assert isinstance(llm, OpenAIPremarketLLM)
    assert captured == {
        "api_key": "test-key",
        "model": "deepseek-chat",
        "temperature": 0,
        "base_url": "https://api.deepseek.com",
    }


def test_llm_provider_requires_api_key_for_deepseek():
    with pytest.raises(LLMProviderConfigurationError, match="DEEPSEEK_API_KEY"):
        create_premarket_llm(Settings(llm_provider="deepseek"))


def test_llm_provider_rejects_unknown_provider():
    with pytest.raises(LLMProviderConfigurationError, match="Unsupported LLM_PROVIDER"):
        create_premarket_llm(Settings(llm_provider="rule"))


def test_langgraph_workflow_uses_llm_output_for_fact_only_brief():
    llm = FakePremarketLLM()
    workflow = LangGraphPremarketWorkflow(
        tools=[SampleStableNewsTool()],
        repository=InMemoryEvidenceRepository(),
        llm=llm,
    )

    result = asyncio.run(
        workflow.run(
            stock_code="603629",
            trading_date=date(2026, 7, 6),
            stock_context=StockContext(code="603629", name="利通电子", concepts=["AI算力"]),
        )
    )

    assert llm.called is True
    assert result.status == "completed"
    assert result.brief is not None
    assert result.brief.stock_name == "利通电子"
    assert "今日公开消息" in result.brief.markdown
    assert "不构成投资建议" in result.brief.markdown


def test_langgraph_persists_and_retrieves_rag_context_with_trace():
    llm = FakePremarketLLM()
    rag = FakeRAGService()
    workflow = LangGraphPremarketWorkflow(
        tools=[SampleStableNewsTool()],
        repository=InMemoryEvidenceRepository(),
        llm=llm,
    )

    result = asyncio.run(
        workflow.run(
            stock_code="603629",
            trading_date=date(2026, 7, 6),
            stock_context=StockContext(code="603629", name="利通电子"),
            rag_service=rag,
        )
    )

    assert rag.ingested >= 3
    assert rag.search_stock_code == "603629"
    assert rag.search_kwargs["restrict_stock_code"] is False
    assert result.rag_trace_id
    assert result.brief is not None
    assert any(item.id == "rag_chunk-1" for item in result.evidence)
    trace = default_rag_trace_store.get(result.rag_trace_id)
    assert trace is not None
    step_names = [step.name for step in trace.steps]
    assert step_names[0] == "prepare_context"
    assert "source:sample_stable_news" in step_names
    assert step_names[-6:] == [
        "collect_sources",
        "persist_documents",
        "retrieve_context",
        "summarize_with_llm",
        "compliance_check",
        "write_brief",
    ]


def test_langgraph_compliance_removes_investment_advice_words():
    llm = FakePremarketLLM()
    llm.summarize = lambda stock_context, evidence, window: PremarketLLMOutput(
        title=f"{stock_context.name}盘前消息",
        analysis=NewsAnalysis(stock_code=stock_context.code),
        factual_markdown="建议买入，目标价 100 元。公告原文显示公司披露业务进展。",
    )
    workflow = LangGraphPremarketWorkflow(
        tools=[SampleStableNewsTool()],
        repository=InMemoryEvidenceRepository(),
        llm=llm,
    )

    result = asyncio.run(
        workflow.run(
            stock_code="603629",
            trading_date=date(2026, 7, 6),
            stock_context=StockContext(code="603629", name="利通电子"),
        )
    )

    assert result.brief is not None
    assert "建议买入" not in result.brief.markdown
    assert "目标价" not in result.brief.markdown
    assert "不构成投资建议" in result.brief.markdown


def test_render_brief_related_tags_skip_generic_market_labels():
    markdown = render_fact_only_brief(
        stock_context=StockContext(
            code="603629",
            name="利通电子",
            industry="消费电子零部件及组装",
            concepts=["电子", "消费电子", "江苏板块", "军工", "云计算", "沪股通", "人工智能", "算力概念"],
        ),
        window=PremarketWindow(
            trading_date=date(2026, 7, 6),
            window_start=datetime(2026, 7, 3, 15, 0),
            window_end=datetime(2026, 7, 6, 9, 15),
        ),
        llm_markdown="## 今日公开消息\n- 未发现新的高可信公开消息。",
        analysis=NewsAnalysis(stock_code="603629"),
        evidence=[],
        warnings=[],
    )

    related_line = markdown.split("## 相关标签\n", 1)[1].splitlines()[0]

    assert related_line == "- 消费电子零部件及组装、消费电子、军工、云计算、人工智能"
