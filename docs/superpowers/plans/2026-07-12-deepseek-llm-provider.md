# DeepSeek LLM Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an explicit, provider-neutral LLM configuration path for DeepSeek and OpenAI, with clear errors when a selected provider is missing its API key.

**Architecture:** Extend `Settings` with provider-specific values, add a small `llm_provider` factory that returns the existing `PremarketLLM` protocol, and make `OpenAIPremarketLLM` accept an optional OpenAI-compatible `base_url`. `create_default_workflow` will use the factory and will no longer silently fall back when a configured provider cannot initialize.

**Tech Stack:** Python 3.11, Pydantic settings dataclass, LangGraph, `langchain-openai`, pytest.

## Global Constraints

- DeepSeek must use `https://api.deepseek.com` by default with `deepseek-chat`.
- API keys are backend-only and must not be written to source control or returned by an API.
- The existing factual prompt, evidence IDs, compliance check, and brief renderer remain unchanged.
- Automated tests must not make a real DeepSeek request.
- Explicit `LLM_PROVIDER=rule` is allowed for offline tests; it is not an implicit fallback for configured providers.

---

### Task 1: Add provider settings and factory tests

**Files:**
- Modify: `market_pulse_agents/config/settings.py`
- Create: `market_pulse_agents/workflows/llm_provider.py`
- Test: `tests/test_langgraph_workflow.py`

**Interfaces:**
- `Settings.llm_provider`, `Settings.deepseek_api_key`, `Settings.deepseek_model`, `Settings.deepseek_base_url`, `Settings.openai_base_url`.
- `create_premarket_llm(settings: Settings) -> PremarketLLM`.
- `LLMProviderConfigurationError` for unsupported providers and missing keys.

- [ ] **Step 1: Write failing provider-selection tests**

Add tests that construct `Settings(llm_provider="deepseek", deepseek_api_key="test-key")`, assert the factory returns the OpenAI-compatible LLM with DeepSeek defaults, assert missing DeepSeek key raises `LLMProviderConfigurationError`, assert OpenAI settings still work, and assert `llm_provider="rule"` explicitly returns `RuleBasedPremarketLLM`.

- [ ] **Step 2: Run the focused tests and verify the new cases fail**

Run:

```powershell
$env:LLM_PROVIDER='rule'; python -m pytest tests/test_langgraph_workflow.py -q
```

Expected: the new imports/settings/factory assertions fail before implementation.

- [ ] **Step 3: Implement settings and the provider factory**

Add environment parsing for `LLM_PROVIDER`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, `DEEPSEEK_BASE_URL`, and `OPENAI_BASE_URL`. The factory must normalize the provider name, validate the selected key, return `RuleBasedPremarketLLM` only for explicit `rule`, and raise `LLMProviderConfigurationError` for missing keys or unknown names.

- [ ] **Step 4: Run the focused tests and verify they pass**

Run the same pytest command. Expected: all focused tests pass without a network call.

- [ ] **Step 5: Commit the provider configuration unit**

```powershell
git add market_pulse_agents/config/settings.py market_pulse_agents/workflows/llm_provider.py tests/test_langgraph_workflow.py
git commit -m "feat: add configurable LLM providers"
```

### Task 2: Make the OpenAI-compatible client support DeepSeek

**Files:**
- Modify: `market_pulse_agents/workflows/langgraph_premarket.py`
- Modify: `market_pulse_agents/workflows/premarket_workflow.py`
- Test: `tests/test_langgraph_workflow.py`

**Interfaces:**
- `OpenAIPremarketLLM(api_key: str, model: str = "gpt-4.1-mini", base_url: str | None = None)`.
- `_create_default_llm(settings: Settings)` delegates to `create_premarket_llm(settings)`.

- [ ] **Step 1: Add a base URL assertion to the fake-client test boundary**

Patch the `langchain_openai.ChatOpenAI` constructor in a focused test and assert the factory passes `base_url="https://api.deepseek.com"` for DeepSeek while preserving model and API key arguments.

- [ ] **Step 2: Run the focused client test and verify it fails**

```powershell
$env:LLM_PROVIDER='rule'; python -m pytest tests/test_langgraph_workflow.py -q
```

Expected: the constructor assertion fails because the current client has no base URL parameter.

- [ ] **Step 3: Implement the compatibility parameter and workflow delegation**

Pass `base_url` to `ChatOpenAI` only when it is non-empty. Replace the old OpenAI-only conditional fallback in `_create_default_llm` with the provider factory call. Keep injected fake LLMs and the LangGraph node sequence unchanged.

- [ ] **Step 4: Run focused and regression tests**

```powershell
$env:LLM_PROVIDER='rule'; python -m pytest tests/test_langgraph_workflow.py tests/test_workflow.py tests/test_api.py -q
```

Expected: all tests pass and no live model request is made.

- [ ] **Step 5: Commit the compatibility client change**

```powershell
git add market_pulse_agents/workflows/langgraph_premarket.py market_pulse_agents/workflows/premarket_workflow.py tests/test_langgraph_workflow.py
git commit -m "feat: route premarket summaries through selected LLM provider"
```

### Task 3: Document local configuration and verify the running app behavior

**Files:**
- Modify: `.env.example`
- Modify: `README.md`
- Test: `tests/test_langgraph_workflow.py`

**Interfaces:**
- Local configuration uses `LLM_PROVIDER=deepseek`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, and `DEEPSEEK_BASE_URL`.
- Missing configured credentials produce a clear backend configuration error.

- [ ] **Step 1: Add configuration examples and missing-key coverage**

Document DeepSeek first, retain OpenAI as an alternative, and add a test for an unknown provider error. Do not add a real secret to `.env.example`, README, or tests.

- [ ] **Step 2: Run the full test suite in explicit offline mode**

```powershell
$env:LLM_PROVIDER='rule'; python -m pytest -q
```

Expected: the full suite passes without external LLM calls.

- [ ] **Step 3: Verify the production configuration path without exposing the key**

With the user-provided key stored locally in `.env`, run the app and confirm startup no longer raises a provider configuration error. Check `/health`, then run one single-stock brief and confirm the result contains the generated brief and evidence IDs. Do not print environment values or request headers.

- [ ] **Step 4: Commit configuration documentation**

```powershell
git add .env.example README.md tests/test_langgraph_workflow.py
git commit -m "docs: configure DeepSeek LLM usage"
```

## Self-Review

- The design requirements map to Tasks 1-3: provider selection, DeepSeek defaults, explicit errors, preserved workflow output, and no real network calls in tests.
- No placeholder marker or vague implementation step is used.
- The factory output type is the existing `PremarketLLM` protocol, so later workflow tasks consume the exact interface produced by Task 1.
