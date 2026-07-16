from pydantic import BaseModel, Field


class QueryPlan(BaseModel):
    direct_queries: list[str] = Field(default_factory=list)
    sector_queries: list[str] = Field(default_factory=list)
    peer_queries: list[str] = Field(default_factory=list)
    risk_queries: list[str] = Field(default_factory=list)
    source_specific_queries: dict[str, list[str]] = Field(default_factory=dict)

    def flatten(self) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        groups = [
            self.direct_queries,
            self.sector_queries,
            self.peer_queries,
            self.risk_queries,
            *self.source_specific_queries.values(),
        ]
        for group in groups:
            for query in group:
                normalized = " ".join(query.split())
                if normalized and normalized not in seen:
                    seen.add(normalized)
                    result.append(normalized)
        return result
