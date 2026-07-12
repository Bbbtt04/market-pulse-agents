from market_pulse_agents.schemas.analysis import NewsAnalysis
from market_pulse_agents.workflows.langgraph_premarket import PremarketLLMOutput


class StaticPremarketLLM:
    def summarize(self, stock_context, evidence, window) -> PremarketLLMOutput:
        return PremarketLLMOutput(
            title=f"{stock_context.name}盘前消息",
            analysis=NewsAnalysis(stock_code=stock_context.code),
            factual_markdown="## 今日公开消息\n- 测试 LLM 输出，仅用于离线测试。",
        )
