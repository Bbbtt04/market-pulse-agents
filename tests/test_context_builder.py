from market_pulse_agents.config.settings import Settings
from market_pulse_agents.schemas.chat import AgentChatRequest, ChatMessage
from market_pulse_agents.schemas.rag import RAGChunkMatch
from market_pulse_agents.services.agent_tools import AgentExternalResult
from market_pulse_agents.services.context_builder import ContextBuilder


def _match(identifier: str, content: str) -> RAGChunkMatch:
    return RAGChunkMatch(
        id=identifier,
        document_id="doc-1",
        knowledge_base_id="kb-1",
        title=f"Evidence {identifier}",
        content=content,
        source="Public source",
        source_type="announcement",
        similarity=0.9,
    )


def test_context_builder_labels_sources_and_obeys_budget():
    builder = ContextBuilder(
        Settings(
            agent_context_token_budget=512,
            agent_history_token_budget=80,
            agent_context_item_max_chars=400,
        )
    )
    request = AgentChatRequest(
        message="What did the announcement say?",
        history=[
            ChatMessage(role="user", content="Earlier question " * 20),
            ChatMessage(role="assistant", content="Earlier answer " * 20),
        ],
    )
    built = builder.build(
        request,
        [_match("a", "A" * 500), _match("b", "B" * 500)],
        [AgentExternalResult(title="Web", content="W" * 500, source="Web", kind="web")],
    )

    assert built.manifest.token_estimate <= built.manifest.token_budget
    assert any(item.kind == "evidence" for item in built.manifest.included)
    assert "[E1] Evidence a" in built.messages[-1][1]
    assert all("persistent_private_memory" not in item.preview for item in built.manifest.included if item.kind != "task_state")


def test_context_builder_keeps_most_recent_history_within_its_budget():
    builder = ContextBuilder(
        Settings(
            agent_context_token_budget=1000,
            agent_history_token_budget=20,
            agent_context_item_max_chars=500,
        )
    )
    request = AgentChatRequest(
        message="new question",
        history=[
            ChatMessage(role="user", content="old " * 40),
            ChatMessage(role="assistant", content="recent"),
        ],
    )

    built = builder.build(request, [], [])

    assert ("assistant", "recent") in built.messages
    assert not any(message[1].startswith("old") for message in built.messages)
