from __future__ import annotations

from collections.abc import Callable

from market_pulse_agents.schemas.query import QueryPlan
from market_pulse_agents.schemas.stock import BoardRef, PeerRef, StockContext, StockSeed


DEFAULT_SEEDS = [
    StockSeed(
        code="300750",
        name="宁德时代",
        aliases=["CATL"],
        industry="电池",
        concepts=["动力电池", "储能", "锂电池"],
        peers=[
            PeerRef(code="002594", name="比亚迪", reason="动力电池同业"),
            PeerRef(code="300014", name="亿纬锂能", reason="锂电池同业"),
            PeerRef(code="002074", name="国轩高科", reason="动力电池同业"),
        ],
    ),
    StockSeed(
        code="600519",
        name="贵州茅台",
        aliases=["茅台"],
        industry="白酒",
        concepts=["食品饮料", "白酒"],
        peers=[
            PeerRef(code="000858", name="五粮液", reason="白酒同业"),
            PeerRef(code="000568", name="泸州老窖", reason="白酒同业"),
        ],
    ),
]

LiveStockContextLookup = Callable[[str], StockContext | None]
_DEFAULT_LIVE_LOOKUP = object()
_LIVE_LOOKUP_ATTEMPTS = 2


class StockContextService:
    def __init__(
        self,
        seeds: list[StockSeed] | None = None,
        live_lookup: LiveStockContextLookup | None | object = _DEFAULT_LIVE_LOOKUP,
    ) -> None:
        source = seeds if seeds is not None else DEFAULT_SEEDS
        self._seeds = {seed.code: seed for seed in source}
        self._live_lookup = eastmoney_stock_context if live_lookup is _DEFAULT_LIVE_LOOKUP else live_lookup
        self._live_cache: dict[str, StockContext] = {}

    def get_context(self, stock_code: str) -> StockContext:
        code = normalize_stock_code(stock_code)
        seed = self._seeds.get(code)
        if seed is not None:
            return self._context_from_seed(seed)

        fallback = StockContext(code=code, name=code, search_queries=[code, f"{code} 公告"])
        return self.enrich_context(fallback)

    def enrich_context(self, context: StockContext) -> StockContext:
        code = normalize_stock_code(context.code)
        if context.industry and context.concepts:
            return self._with_search_queries(context.model_copy(update={"code": code}))
        live = self._lookup_live_context(code)
        if live is None:
            return self._with_search_queries(context.model_copy(update={"code": code}))

        name = context.name if context.name and context.name != code else live.name
        industry = context.industry or live.industry
        aliases = _dedupe([*context.aliases, *live.aliases])
        concepts = _dedupe([*context.concepts, *live.concepts])
        boards = _merge_boards([*context.boards, *live.boards], industry, concepts)
        return self._with_search_queries(
            StockContext(
                code=code,
                market=context.market,
                name=name or code,
                aliases=aliases,
                industry=industry,
                concepts=concepts,
                boards=boards,
                peers=context.peers or live.peers,
            )
        )

    def _lookup_live_context(self, code: str) -> StockContext | None:
        if self._live_lookup is None:
            return None
        normalized = normalize_stock_code(code)
        cached = self._live_cache.get(normalized)
        if cached is not None:
            return cached

        for _ in range(_LIVE_LOOKUP_ATTEMPTS):
            try:
                live = self._live_lookup(normalized)
            except Exception:
                continue
            if live is not None:
                self._live_cache[normalized] = live
                return live
        return None

    def _context_from_seed(self, seed: StockSeed) -> StockContext:
        boards = _merge_boards(list(seed.boards), seed.industry, seed.concepts)
        plan = self._build_query_plan(seed)
        return StockContext(
            code=seed.code,
            market=seed.market,
            name=seed.name,
            aliases=seed.aliases,
            industry=seed.industry,
            concepts=seed.concepts,
            boards=boards,
            peers=seed.peers,
            search_queries=plan.flatten(),
        )

    def _build_query_plan(self, seed: StockSeed) -> QueryPlan:
        direct = [
            seed.name,
            f"{seed.code} {seed.name}",
            f"{seed.name} 公告",
            f"{seed.name} 业绩",
        ]
        sector = [f"{item} {seed.name}" for item in [seed.industry, *seed.concepts] if item]
        peer = [f"{seed.name} 同业 {' '.join(peer.name for peer in seed.peers)}"] if seed.peers else []
        risk = [f"{seed.name} {word}" for word in ["减持", "监管", "诉讼", "业绩下修"]]
        return QueryPlan(
            direct_queries=direct,
            sector_queries=sector,
            peer_queries=peer,
            risk_queries=risk,
            source_specific_queries={
                "announcement": [f"{seed.code} {seed.name} 巨潮 公告"],
                "social": [f"{seed.name} 社媒 讨论"],
            },
        )

    def _with_search_queries(self, context: StockContext) -> StockContext:
        queries = _context_search_queries(context)
        return context.model_copy(update={"search_queries": queries})


def eastmoney_stock_context(code: str) -> StockContext | None:
    from market_pulse_agents.tools.finance_news.eastmoney import em_get

    normalized = normalize_stock_code(code)
    market_code = 1 if normalized.startswith("6") else 0
    try:
        stock_response = em_get(
            "https://push2.eastmoney.com/api/qt/stock/get",
            params={"secid": f"{market_code}.{normalized}", "fields": "f57,f58,f127"},
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
            timeout=15,
        )
        stock_data = stock_response.json().get("data") or {}
    except Exception:
        stock_data = {}

    try:
        boards = eastmoney_concept_blocks(normalized)
    except Exception:
        boards = []
    if not stock_data and not boards:
        return None

    concepts = [board.name for board in boards]
    industry = stock_data.get("f127") or (concepts[0] if concepts else None)
    if industry and industry not in concepts:
        concepts.insert(0, industry)
    return StockContext(
        code=normalized,
        name=stock_data.get("f58") or normalized,
        industry=industry,
        concepts=_dedupe(concepts),
        boards=_merge_boards(boards, industry, concepts),
    )


def eastmoney_concept_blocks(code: str) -> list[BoardRef]:
    from market_pulse_agents.tools.finance_news.eastmoney import em_get

    normalized = normalize_stock_code(code)
    market_code = 1 if normalized.startswith("6") else 0
    response = em_get(
        "https://push2.eastmoney.com/api/qt/slist/get",
        params={
            "fltt": "2",
            "invt": "2",
            "secid": f"{market_code}.{normalized}",
            "spt": "3",
            "pi": "0",
            "pz": "200",
            "po": "1",
            "fields": "f12,f14,f3,f128",
        },
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"},
        timeout=15,
    )
    payload = response.json()
    diff = (payload.get("data") or {}).get("diff") or {}
    items = diff.values() if isinstance(diff, dict) else diff
    boards = []
    for item in items:
        name = item.get("f14", "")
        if not name:
            continue
        boards.append(BoardRef(name=name, code=item.get("f12") or None, type="concept"))
    return boards


def normalize_stock_code(stock_code: str) -> str:
    cleaned = stock_code.strip().upper()
    if "." in cleaned:
        cleaned = cleaned.split(".")[0]
    for prefix in ("SH", "SZ", "BJ"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned


def _context_search_queries(context: StockContext) -> list[str]:
    code = normalize_stock_code(context.code)
    name = context.name.strip() or code
    direct = [name, f"{name} 公告", f"{name} 业绩"] if name == code else [name, f"{code} {name}", f"{name} 公告", f"{name} 业绩"]
    sector = [f"{item} {name}" for item in [context.industry, *context.concepts] if item]
    risk = [f"{name} {word}" for word in ["减持", "监管", "诉讼", "业绩下修"]]
    return _dedupe([*direct, *sector, *risk])


def _merge_boards(boards: list[BoardRef], industry: str | None, concepts: list[str]) -> list[BoardRef]:
    merged = list(boards)
    if industry and not any(board.name == industry for board in merged):
        merged.append(BoardRef(name=industry, type="industry"))
    for concept in concepts:
        if concept and not any(board.name == concept for board in merged):
            merged.append(BoardRef(name=concept, type="concept"))
    return merged


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output = []
    for value in values:
        item = value.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        output.append(item)
    return output
