from market_pulse_agents.schemas.analysis import KeyEvent, NewsAnalysis
from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.schemas.stock import StockContext


class NewsAnalystAgent:
    def analyze(self, stock_context: StockContext, evidence: list[Evidence]) -> NewsAnalysis:
        ranked = sorted(
            evidence,
            key=lambda item: (_ranking_score(item), item.published_at or item.fetched_at),
            reverse=True,
        )
        selected = _select_key_evidence(ranked)
        events = [self._to_event(stock_context, item) for item in selected]
        return NewsAnalysis(stock_code=stock_context.code, key_events=events)

    def _to_event(self, stock_context: StockContext, evidence: Evidence) -> KeyEvent:
        event_type = infer_event_type(evidence)
        sentiment = infer_sentiment(evidence)
        confidence = "high" if evidence.credibility_score >= 0.8 else "medium" if evidence.credibility_score >= 0.55 else "low"
        summary = evidence.text.strip()[:160] or evidence.title
        impact_path = f"{stock_context.name}相关信息来自{evidence.source}，需结合板块、同业和公告交叉验证。"
        return KeyEvent(
            title=evidence.title,
            event_type=event_type,
            summary=summary,
            impact_path=impact_path,
            sentiment=sentiment,
            confidence=confidence,
            evidence_ids=[evidence.id],
        )


def _ranking_score(evidence: Evidence) -> float:
    return evidence.relevance_score * 0.6 + evidence.credibility_score * 0.4


def _select_key_evidence(ranked: list[Evidence], limit: int = 5) -> list[Evidence]:
    selected = ranked[:limit]
    wide_news = next(
        (
            item
            for item in ranked
            if item.source_type in {SourceType.NEWS, SourceType.SOCIAL} and item.relevance_score >= 0.7
        ),
        None,
    )
    selected = _include_candidate(selected, wide_news, ranked, limit, protected={SourceType.MARKET_DATA})
    market_snapshot = next((item for item in ranked if item.source_type == SourceType.MARKET_DATA), None)
    selected = _include_candidate(selected, market_snapshot, ranked, limit, protected={SourceType.NEWS, SourceType.SOCIAL})
    return _sort_like_ranked(selected, ranked)


def _include_candidate(
    selected: list[Evidence],
    candidate: Evidence | None,
    ranked: list[Evidence],
    limit: int,
    *,
    protected: set[SourceType],
) -> list[Evidence]:
    if candidate is None or any(item.id == candidate.id for item in selected):
        return selected
    if len(selected) < limit:
        return [*selected, candidate]

    replaceable = [index for index, item in enumerate(selected) if item.source_type not in protected]
    if not replaceable:
        replaceable = list(range(len(selected)))
    replace_index = min(replaceable, key=lambda index: (_ranking_score(selected[index]), -_rank_position(selected[index], ranked)))
    output = list(selected)
    output[replace_index] = candidate
    return output


def _sort_like_ranked(selected: list[Evidence], ranked: list[Evidence]) -> list[Evidence]:
    return sorted(selected, key=lambda item: _rank_position(item, ranked))


def _rank_position(evidence: Evidence, ranked: list[Evidence]) -> int:
    for index, item in enumerate(ranked):
        if item.id == evidence.id:
            return index
    return len(ranked)


def infer_event_type(evidence: Evidence) -> str:
    text = f"{evidence.title} {evidence.text}"
    if evidence.source_type == SourceType.MARKET_DATA:
        return "sentiment"
    if any(word in text for word in ["异常波动", "严重异常波动", "减持", "权益变动", "诉讼", "处罚"]):
        return "risk"
    if evidence.source_type == SourceType.ANNOUNCEMENT or "公告" in text:
        return "announcement"
    if any(word in text for word in ["业绩", "财报", "预告"]):
        return "earnings"
    if any(word in text for word in ["政策", "监管", "补贴"]):
        return "policy"
    if any(word in text for word in ["订单", "供应链", "产能"]):
        return "supply_chain"
    if any(word in text for word in ["减持", "诉讼", "处罚", "风险"]):
        return "risk"
    if evidence.source_type == SourceType.SOCIAL:
        return "sentiment"
    return "other"


def infer_sentiment(evidence: Evidence) -> str:
    text = f"{evidence.title} {evidence.text}"
    if any(word in text for word in ["异常波动", "严重异常波动", "减持", "权益变动", "诉讼", "处罚"]):
        return "negative"
    if any(word in text for word in ["下跌", "跌停", "回落", "大跌"]):
        return "negative"
    if any(word in text for word in ["上涨", "涨停", "走强", "大涨"]):
        return "positive"
    if any(word in text for word in ["减持", "诉讼", "处罚", "下滑", "亏损", "风险"]):
        return "negative"
    if any(word in text for word in ["增长", "订单", "中标", "回购", "突破", "上调"]):
        return "positive"
    return "neutral"
