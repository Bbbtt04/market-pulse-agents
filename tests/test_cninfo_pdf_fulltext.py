from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.cninfo import (
    announcement_row_to_evidence,
    enrich_cninfo_rows_with_pdf_text,
    extract_pdf_text,
    parse_cninfo_announcements,
)


def _ctx() -> ToolRunContext:
    return ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
        window_end=datetime(2026, 7, 5, 9, 15, tzinfo=ZoneInfo("Asia/Shanghai")),
        stock_context=StockContext(code="000636", name="Fenghua"),
    )


def _minimal_text_pdf(text: str) -> bytes:
    stream = f"BT /F1 24 Tf 100 700 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{index} 0 obj\n".encode("ascii"))
        output.write(obj)
        output.write(b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(b"trailer\n")
    output.write(f"<< /Root 1 0 R /Size {len(objects) + 1} >>\n".encode("ascii"))
    output.write(f"startxref\n{xref}\n%%EOF\n".encode("ascii"))
    return output.getvalue()


def test_parse_cninfo_announcements_builds_pdf_url_from_adjunct_url():
    rows = parse_cninfo_announcements(
        {
            "announcements": [
                {
                    "announcementTitle": "Dividend implementation announcement",
                    "announcementTypeName": "Temporary announcement",
                    "announcementTime": 1783296000000,
                    "announcementId": "1225407357",
                    "adjunctUrl": "finalpage/2026-07-04/1225407357.PDF",
                }
            ]
        }
    )

    assert rows[0]["url"] == "https://www.cninfo.com.cn/new/disclosure/detail?annoId=1225407357"
    assert rows[0]["pdf_url"] == "https://static.cninfo.com.cn/finalpage/2026-07-04/1225407357.PDF"
    assert rows[0]["adjunct_url"] == "finalpage/2026-07-04/1225407357.PDF"


def test_extract_pdf_text_reads_text_from_pdf_bytes():
    text = extract_pdf_text(_minimal_text_pdf("Hello PDF Text"), max_pages=1, text_limit=200)

    assert "Hello PDF Text" in text


def test_enrich_cninfo_rows_fetches_fulltext_for_top_ranked_announcements_only():
    rows = [
        {
            "title": "\u300a\u8463\u4e8b\u4f1a\u5ba1\u8ba1\u3001\u5408\u89c4\u4e0e\u98ce\u9669\u7ba1\u7406\u59d4\u5458\u4f1a\u5de5\u4f5c\u7ec6\u5219\u300b",
            "pdf_url": "https://static.cninfo.com.cn/low.pdf",
        },
        {
            "title": "\u5173\u4e8e\u80a1\u7968\u4ea4\u6613\u4e25\u91cd\u5f02\u5e38\u6ce2\u52a8\u7684\u516c\u544a",
            "pdf_url": "https://static.cninfo.com.cn/high.pdf",
        },
    ]

    enriched = enrich_cninfo_rows_with_pdf_text(
        rows,
        limit=1,
        fetch_pdf_text=lambda url, max_pages, text_limit: f"full text from {url}",
    )

    assert enriched[1]["full_text"] == "full text from https://static.cninfo.com.cn/high.pdf"
    assert "full_text" not in enriched[0]


def test_announcement_evidence_includes_pdf_full_text_when_available():
    evidence = announcement_row_to_evidence(
        {
            "title": "Dividend implementation announcement",
            "type": "Temporary announcement",
            "date": "2026-07-04",
            "url": "https://example.test/a",
            "pdf_url": "https://static.cninfo.com.cn/a.pdf",
            "full_text": "Cash dividend registration date and ex-rights date details.",
        },
        _ctx(),
    )

    assert "Temporary announcement: Dividend implementation announcement" in evidence.text
    assert "Cash dividend registration date and ex-rights date details." in evidence.text
    assert evidence.raw_meta is not None
    assert evidence.raw_meta["pdf_url"] == "https://static.cninfo.com.cn/a.pdf"
