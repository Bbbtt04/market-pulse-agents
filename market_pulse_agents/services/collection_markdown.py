from __future__ import annotations

import json
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse


def write_collection_markdown(
    result: SourceCollectionDebugResponse,
    *,
    directory: Path | None = None,
) -> Path:
    target_directory = directory or _default_directory()
    target_directory.mkdir(parents=True, exist_ok=True)
    path = target_directory / f"{result.trading_date.isoformat()}_{result.trace_id}.md"
    path.write_text(render_collection_markdown(result), encoding="utf-8")
    return path


def render_collection_markdown(result: SourceCollectionDebugResponse) -> str:
    lines = [
        "# 盘前全量采集审查",
        "",
        f"- 交易日期：{result.trading_date.isoformat()}",
        f"- 窗口：{_format_time(result.window.window_start)} -> {_format_time(result.window.window_end)}",
        f"- Trace：`{result.trace_id}`",
        f"- 结构化证据：{len(result.evidence)} 条",
        f"- 数据源：{len(result.sources)} 个",
        "",
        "## 数据源状态",
        "",
        "| 来源 | 状态 | 返回 | 原始 | 请求页数 | 说明 |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for source in result.sources:
        request_count = source.meta.get("request_count", "-") if source.meta else "-"
        lines.append(
            "| {source} | {status} | {returned} | {raw} | {requests} | {description} |".format(
                source=_table_value(source.source),
                status=source.status,
                returned=source.returned_count,
                raw=source.raw_count if source.raw_count is not None else "-",
                requests=request_count,
                description=_table_value(source.description),
            )
        )
    if result.warnings:
        lines.extend(["", "## 采集告警", ""])
        lines.extend(f"- {warning}" for warning in result.warnings)
    lines.extend(["", "## 完整证据", ""])
    for index, evidence in enumerate(result.evidence, start=1):
        lines.extend(
            [
                f"### {index}. {evidence.title or '无标题'}",
                "",
                f"- 证据 ID：`{evidence.id}`",
                f"- Hash：`{evidence.hash}`",
                f"- 来源：{evidence.source} / {evidence.source_type.value}",
                f"- 发布时间：{_format_time(evidence.published_at)}",
                f"- 抓取时间：{_format_time(evidence.fetched_at)}",
                f"- 股票代码：{', '.join(evidence.stock_codes) or '未关联'}",
                f"- 板块：{', '.join(evidence.boards) or '未标注'}",
                f"- 相关度：{evidence.relevance_score:.3f}；可信度：{evidence.credibility_score:.3f}",
            ]
        )
        if evidence.url:
            lines.append(f"- 原文：{evidence.url}")
        if evidence.author:
            lines.append(f"- 作者：{evidence.author}")
        lines.extend(["", "#### 正文", "", evidence.text or "（无正文）", ""])
        if evidence.raw_meta:
            lines.extend(
                [
                    "#### 原始元数据",
                    "",
                    "```json",
                    json.dumps(evidence.raw_meta, ensure_ascii=False, indent=2, default=_json_default),
                    "```",
                    "",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def _default_directory() -> Path:
    return Path(__file__).resolve().parents[2] / "artifacts" / "collection-reviews"


def _format_time(value: datetime | None) -> str:
    return value.isoformat() if value else "未提供"


def _table_value(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)
