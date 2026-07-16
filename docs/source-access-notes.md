# 数据源接入备注

## 同花顺 7x24

当前已接入公开 JSON 接口：

```text
https://news.10jqka.com.cn/tapp/news/push/stock/?page=1&tag=&track=website
```

返回字段包含 `title`、`digest`、`url`、`ctime`、`stock`、`field`、`tagInfo`。系统会把 `stock` 视为直接个股命中，把 `field/tagInfo` 作为行业或概念标签参与相关性打分。

## 韭研公社

公开页面可访问，Nuxt SSR HTML 中包含部分公开帖子列表和摘要，因此技术上可以做“公开页面低优先级抓取”。但直接访问前端包中暴露的 `/api/v1/article/*`、`/api/v2/article/*` 路径会返回站点 HTML，而不是稳定 JSON；这说明真实 API base、代理规则或权限机制还需要进一步确认。

结论：暂不作为默认盘前源。后续可以做可关闭的 `JYG_PUBLIC_SSR_ENABLED` 源，只抓公开列表摘要，不做登录态或付费内容抓取。

## 小红书

公开搜索页可以返回 SSR HTML，并包含 `window.__INITIAL_STATE__`，但搜索结果 `search.feeds` 为空；真实笔记列表通常依赖前端接口、签名和登录/风控状态。

结论：不建议直接接入默认抓取链路。更稳的方式是用户提供授权后的外部摘要源、RSS/导出文件，或后续接官方/合规数据服务。
