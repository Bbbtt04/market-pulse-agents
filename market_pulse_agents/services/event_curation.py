from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from market_pulse_agents.schemas.evidence import Evidence, SourceType


class EventCurationResult(BaseModel):
    raw_count: int
    event_count: int
    duplicates_removed: int
    routine_events_skipped: int = 0
    events: list[Evidence] = Field(default_factory=list)


class MarketEventCurator:
    def __init__(self, *, max_news_chars: int = 1200, window_hours: int = 36) -> None:
        self.max_news_chars = max_news_chars
        self.window_seconds = window_hours * 3600

    def curate(self, evidence: list[Evidence]) -> EventCurationResult:
        if not evidence:
            return EventCurationResult(raw_count=0, event_count=0, duplicates_removed=0, routine_events_skipped=0)
        parent = list(range(len(evidence)))

        def find(index: int) -> int:
            while parent[index] != index:
                parent[index] = parent[parent[index]]
                index = parent[index]
            return index

        def union(left: int, right: int) -> None:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parent[right_root] = left_root

        titles = [_normalize_title(item.title) for item in evidence]
        grams = [_ngrams(title) for title in titles]
        exact_seen: dict[tuple[str, str], int] = {}
        gram_index: dict[str, set[int]] = defaultdict(set)

        for index, item in enumerate(evidence):
            exact_keys = _exact_keys(item, titles[index])
            for key in exact_keys:
                previous = exact_seen.get(key)
                if previous is not None:
                    union(index, previous)
                else:
                    exact_seen[key] = index

            candidates: set[int] = set()
            for gram in grams[index]:
                candidates.update(gram_index[gram])
            for previous in candidates:
                if find(index) == find(previous):
                    continue
                if not _within_window(item, evidence[previous], self.window_seconds):
                    continue
                if not _compatible_stocks(item, evidence[previous]):
                    continue
                if SourceType.ANNOUNCEMENT in {item.source_type, evidence[previous].source_type}:
                    continue
                similarity = _jaccard(grams[index], grams[previous])
                threshold = 0.68 if _stock_overlap(item, evidence[previous]) else 0.82
                if similarity >= threshold:
                    union(index, previous)
            for gram in grams[index]:
                gram_index[gram].add(index)

        clusters: dict[int, list[Evidence]] = defaultdict(list)
        for index, item in enumerate(evidence):
            clusters[find(index)].append(item)
        all_events = [self._event_from_cluster(items) for items in clusters.values()]
        events = [item for item in all_events if _is_vector_worthy(item)]
        events.sort(key=lambda item: item.published_at or item.fetched_at, reverse=True)
        return EventCurationResult(
            raw_count=len(evidence),
            event_count=len(events),
            duplicates_removed=len(evidence) - len(all_events),
            routine_events_skipped=len(all_events) - len(events),
            events=events,
        )

    def _event_from_cluster(self, members: list[Evidence]) -> Evidence:
        canonical = max(members, key=_canonical_score)
        stock_codes = sorted({code for item in members for code in item.stock_codes})
        boards = sorted({board for item in members for board in item.boards})
        sources = list(dict.fromkeys(item.source for item in sorted(members, key=_canonical_score, reverse=True)))
        source_urls = list(dict.fromkeys(item.url for item in members if item.url))
        body = _clean_body(canonical.title, canonical.text)
        if canonical.source_type not in {SourceType.ANNOUNCEMENT, SourceType.PDF}:
            body = body[: self.max_news_chars].rstrip()
        parts = [f"事件标题：{canonical.title.strip()}"]
        if stock_codes:
            parts.append(f"相关股票：{'、'.join(stock_codes)}")
        if boards:
            parts.append(f"相关板块：{'、'.join(boards)}")
        if body:
            parts.append(f"事实内容：{body}")
        event_text = "\n".join(parts)
        published = canonical.published_at or min(
            (item.published_at for item in members if item.published_at),
            default=canonical.fetched_at,
        )
        identity = "|".join(
            [
                _normalize_title(canonical.title),
                published.date().isoformat() if published else "",
                ",".join(stock_codes),
            ]
        )
        event_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return Evidence(
            id=f"event_{event_hash[:16]}",
            hash=event_hash,
            source=canonical.source,
            source_type=canonical.source_type,
            title=canonical.title.strip(),
            text=event_text,
            url=canonical.url,
            author=canonical.author,
            published_at=published,
            fetched_at=max(item.fetched_at for item in members),
            stock_codes=stock_codes,
            boards=boards,
            query=canonical.query,
            credibility_score=max(item.credibility_score for item in members),
            relevance_score=max(item.relevance_score for item in members),
            credential_used=any(item.credential_used for item in members),
            raw_meta={
                "curated_event": True,
                "curation_method": "exact+ngram",
                "duplicate_count": len(members),
                "sources": sources,
                "source_urls": source_urls,
                "member_hashes": [item.hash for item in members],
                "canonical_evidence_id": canonical.id,
                "canonical_source_type": canonical.source_type.value,
            },
        )


def _normalize_title(value: str) -> str:
    normalized = value.strip().lower()
    normalized = re.sub(r"^【[^】]{1,30}】", "", normalized)
    normalized = re.sub(r"[（(](更新|快讯|修订|补充)[^）)]*[）)]$", "", normalized)
    normalized = re.sub(r"^(证券代码|股票代码)[:：]?\d{6}", "", normalized)
    normalized = normalized.replace("签署", "签订").replace("暨", "及")
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", normalized)


def _normalize_body(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", value.lower())


def _canonical_url(value: str | None) -> str:
    if not value:
        return ""
    parsed = urlsplit(value)
    query = [
        (key, item)
        for key, item in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith(("utm_", "spm", "from", "source"))
    ]
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), urlencode(query), ""))


def _exact_keys(item: Evidence, normalized_title: str) -> list[tuple[str, str]]:
    keys = [("hash", item.hash)]
    url = _canonical_url(item.url)
    if url:
        keys.append(("url", url))
    if len(normalized_title) >= 8:
        keys.append(("title", normalized_title))
    body = _normalize_body(item.text)
    if len(body) >= 30:
        keys.append(("body", hashlib.sha256(body.encode("utf-8")).hexdigest()))
    return keys


def _ngrams(value: str, size: int = 3) -> set[str]:
    if len(value) <= size:
        return {value} if value else set()
    return {value[index : index + size] for index in range(len(value) - size + 1)}


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _within_window(left: Evidence, right: Evidence, seconds: int) -> bool:
    left_time = left.published_at or left.fetched_at
    right_time = right.published_at or right.fetched_at
    return abs((left_time - right_time).total_seconds()) <= seconds


def _compatible_stocks(left: Evidence, right: Evidence) -> bool:
    if not left.stock_codes or not right.stock_codes:
        return True
    return bool(set(left.stock_codes) & set(right.stock_codes))


def _stock_overlap(left: Evidence, right: Evidence) -> bool:
    return bool(set(left.stock_codes) & set(right.stock_codes))


def _canonical_score(item: Evidence) -> tuple[float, float, int, float]:
    authority = 0.0
    source = item.source.lower()
    if item.source_type in {SourceType.ANNOUNCEMENT, SourceType.PDF}:
        authority += 5.0
    if any(keyword in source for keyword in ("巨潮", "交易所", "证监会", "公司公告")):
        authority += 4.0
    elif any(keyword in source for keyword in ("同花顺", "东方财富", "腾讯", "新浪")):
        authority += 2.0
    published = (item.published_at or item.fetched_at).timestamp()
    return authority, item.credibility_score, min(len(item.text), 5000), -published


def _clean_body(title: str, text: str) -> str:
    body = re.sub(r"\r\n?", "\n", text or "").strip()
    if body.startswith(title.strip()):
        body = body[len(title.strip()) :].lstrip("\n ：:")
    body = re.sub(r"本公司董事会及全体董事保证[^。；]*[。；]", "", body)
    body = re.sub(r"本公司及董事会全体成员保证[^。；]*[。；]", "", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


_MATERIAL_ANNOUNCEMENT = re.compile(
    r"业绩|预告|快报|亏损|盈利|增长|下降|订单|中标|合同|协议|合作|投资|项目|产能|产品|研发|专利|许可|"
    r"收购|出售|并购|重组|资产置换|关联交易|增持|减持|回购|质押|解押|冻结|拍卖|控制人|股东变动|"
    r"权益变动|分红|派息|利润分配|担保|授信|融资|发行|定增|可转债|诉讼|仲裁|处罚|立案|调查|"
    r"风险|异常波动|停牌|复牌|退市|债务|违约|破产|重整|解禁|限售|激励|员工持股|重大事项|"
    r"内幕消息|运营数据|监管问询|问询函|回复公告"
)

_ROUTINE_ANNOUNCEMENT = re.compile(
    r"董事名单|角色与职能|董事会会议日期|翌日披露报表|月报表|公司章程|管理制度|管理办法|工作细则|"
    r"议事规则|法律意见书|法律意见|核查意见|专项核查|审计报告|审阅报告|评估报告|股东会通知|会议通知|"
    r"董事会决议|监事会决议|股东会决议|独立董事|社会责任报告|环境社会及管治|内部控制评价"
)

_MARKET_RELEVANT_NEWS = re.compile(
    r"上市公司|a股|港股|美股|证券|基金|债券|银行|保险|央行|利率|汇率|人民币|融资|经济|gdp|cpi|pmi|"
    r"政策|法规|国务院|发改委|工信部|商务部|财政部|关税|补贴|采购|出口|进口|订单|合同|中标|投资|"
    r"并购|重组|芯片|半导体|算力|人工智能|ai|新能源|光伏|储能|锂|稀土|医药|创新药|机器人|汽车|"
    r"房地产|钢铁|煤炭|原油|天然气|黄金|有色|化工|航运|集装箱|港口|船舶|军工|农业|消费|白酒|"
    r"供应|短缺|产量|销量|涨价|降价|价格|制裁|霍尔木兹|上市|股份|科技集团|运营数据"
)

_CLEARLY_NON_MARKET_NEWS = re.compile(
    r"世界杯|足球|篮球|网球|比分|球员|战胜.*晋级|暴雨预警|台风预警|解除.*预警|地震死亡|枪击事件|"
    r"演唱会|电影票房|综艺节目|体育赛事"
)


def _is_vector_worthy(event: Evidence) -> bool:
    if event.source_type == SourceType.MARKET_DATA:
        return False
    if event.source_type not in {SourceType.ANNOUNCEMENT, SourceType.PDF}:
        content = f"{event.title}\n{event.text}".lower()
        if _MARKET_RELEVANT_NEWS.search(content):
            return True
        if _CLEARLY_NON_MARKET_NEWS.search(content):
            return False
        return bool(event.title.strip() or event.text.strip())
    title = event.title.strip()
    if _MATERIAL_ANNOUNCEMENT.search(title):
        return True
    if _ROUTINE_ANNOUNCEMENT.search(title):
        return False
    body = _clean_body(title, event.text)
    return len(body) >= 300
