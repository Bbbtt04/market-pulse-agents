from market_pulse_agents.tools.finance_news.cninfo import parse_cninfo_announcements
from market_pulse_agents.tools.finance_news.eastmoney import parse_eastmoney_global_news, parse_eastmoney_stock_news_jsonp


def test_parse_eastmoney_stock_news_jsonp_strips_html():
    payload = (
        'jQuery_news({"result":{"cmsArticleWebOld":['
        '{"title":"<em>宁德时代</em>公告","content":"<p>储能订单进展</p>",'
        '"date":"2026-07-06 08:10:00","mediaName":"东财","url":"https://example.test/n"}'
        "]}})"
    )

    rows = parse_eastmoney_stock_news_jsonp(payload)

    assert rows == [
        {
            "title": "宁德时代公告",
            "content": "储能订单进展",
            "time": "2026-07-06 08:10:00",
            "source": "东财",
            "url": "https://example.test/n",
        }
    ]


def test_parse_eastmoney_global_news_extracts_fast_news_list():
    rows = parse_eastmoney_global_news(
        {
            "data": {
                "fastNewsList": [
                    {"title": "动力电池板块异动", "summary": "多只个股盘前受关注", "showTime": "2026-07-06 08:20:00"}
                ]
            }
        }
    )

    assert rows[0]["title"] == "动力电池板块异动"
    assert rows[0]["summary"] == "多只个股盘前受关注"


def test_parse_cninfo_announcements_converts_millisecond_timestamp():
    rows = parse_cninfo_announcements(
        {
            "announcements": [
                {
                    "announcementTitle": "关于签订储能合作协议的公告",
                    "announcementTypeName": "临时公告",
                    "announcementTime": 1783296000000,
                    "announcementId": "12345",
                }
            ]
        }
    )

    assert rows == [
        {
            "title": "关于签订储能合作协议的公告",
            "type": "临时公告",
            "date": "2026-07-06",
            "url": "https://www.cninfo.com.cn/new/disclosure/detail?annoId=12345",
        }
    ]
