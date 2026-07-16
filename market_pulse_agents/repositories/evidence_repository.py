from collections.abc import Iterable
from datetime import datetime, timezone
from hashlib import sha256
from typing import Protocol

from market_pulse_agents.schemas.evidence import Evidence, EvidenceDraft


class EvidenceRepository(Protocol):
    def upsert_many(self, drafts: Iterable[EvidenceDraft]) -> list[Evidence]:
        ...

    def list_all(self) -> list[Evidence]:
        ...


def evidence_hash(draft: EvidenceDraft) -> str:
    normalized = "\n".join(
        [
            draft.source.strip().lower(),
            draft.title.strip(),
            " ".join(draft.text.split()),
            ",".join(sorted(draft.stock_codes)),
        ]
    )
    return sha256(normalized.encode("utf-8")).hexdigest()


def evidence_identity(draft: EvidenceDraft, content_hash: str) -> str:
    return draft.url.strip() if draft.url else content_hash


def make_evidence(draft: EvidenceDraft, fetched_at: datetime | None = None) -> Evidence:
    content_hash = evidence_hash(draft)
    identity = evidence_identity(draft, content_hash)
    evidence_id = f"ev_{sha256(identity.encode('utf-8')).hexdigest()[:12]}"
    return Evidence(
        **draft.model_dump(),
        id=evidence_id,
        fetched_at=fetched_at or datetime.now(timezone.utc),
        hash=content_hash,
    )


class InMemoryEvidenceRepository:
    def __init__(self) -> None:
        self._by_identity: dict[str, Evidence] = {}

    def upsert_many(self, drafts: Iterable[EvidenceDraft]) -> list[Evidence]:
        evidence_items: list[Evidence] = []
        result_indexes: dict[str, int] = {}
        for draft in drafts:
            content_hash = evidence_hash(draft)
            identity = evidence_identity(draft, content_hash)
            if identity in self._by_identity:
                existing = self._by_identity[identity]
                merged = existing.model_copy(
                    update={
                        "stock_codes": list(dict.fromkeys([*existing.stock_codes, *draft.stock_codes])),
                        "boards": list(dict.fromkeys([*existing.boards, *draft.boards])),
                        "relevance_score": max(existing.relevance_score, draft.relevance_score),
                        "credibility_score": max(existing.credibility_score, draft.credibility_score),
                    }
                )
                self._by_identity[identity] = merged
                if identity in result_indexes:
                    evidence_items[result_indexes[identity]] = merged
                else:
                    result_indexes[identity] = len(evidence_items)
                    evidence_items.append(merged)
                continue
            evidence = make_evidence(draft)
            self._by_identity[identity] = evidence
            result_indexes[identity] = len(evidence_items)
            evidence_items.append(evidence)
        return evidence_items

    def list_all(self) -> list[Evidence]:
        return list(self._by_identity.values())
