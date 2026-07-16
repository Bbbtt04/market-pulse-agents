from datetime import datetime, timezone

from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType


def _draft(title: str, text: str, url: str | None = None) -> EvidenceDraft:
    return EvidenceDraft(
        source="unit-test",
        source_type=SourceType.NEWS,
        title=title,
        text=text,
        url=url,
        published_at=datetime(2026, 7, 5, 8, 0, tzinfo=timezone.utc),
        stock_codes=["300750"],
        boards=["battery"],
        query="300750",
        credibility_score=0.8,
        relevance_score=0.9,
        credential_used=False,
    )


def test_repository_deduplicates_by_url_and_content_hash():
    repo = InMemoryEvidenceRepository()

    inserted = repo.upsert_many(
        [
            _draft("same title", "same body", "https://example.test/a"),
            _draft("same title", "same body", "https://example.test/a"),
            _draft("same title", "same body", "https://example.test/b"),
        ]
    )

    assert len(inserted) == 2
    assert len(repo.list_all()) == 2
    assert all(item.id.startswith("ev_") for item in repo.list_all())


def test_repository_returns_existing_evidence_for_repeated_upsert():
    repo = InMemoryEvidenceRepository()
    draft = _draft("repeat title", "repeat text", "https://example.test/a")

    first = repo.upsert_many([draft])
    second = repo.upsert_many([draft])

    assert len(first) == 1
    assert len(second) == 1
    assert second[0].id == first[0].id
    assert len(repo.list_all()) == 1
