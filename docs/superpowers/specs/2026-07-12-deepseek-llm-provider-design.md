# DeepSeek LLM Provider Design

## Goal

Make the LangGraph premarket workflow use a configured LLM provider for factual brief generation. DeepSeek is the first provider, while the existing OpenAI-compatible path remains available for later switching. When LLM configuration is missing or invalid, the application must report a configuration error instead of silently falling back to rule-based analysis.

## Configuration

The provider is selected through the project root `.env` file:

```env
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=replace-with-your-key
DEEPSEEK_MODEL=deepseek-chat
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

Supported compatibility settings:

```env
LLM_PROVIDER=openai
OPENAI_API_KEY=replace-with-your-key
OPENAI_MODEL=gpt-4.1-mini
OPENAI_BASE_URL=
```

The key is read only on the backend. It is never exposed through the frontend or stored in the repository.

## Architecture

Add a provider-neutral LLM factory/configuration boundary. The workflow continues to depend on the existing `PremarketLLM` protocol and `PremarketLLMOutput` schema. Provider-specific initialization is isolated behind the factory:

```text
Settings.from_env()
    -> create configured LLM provider
    -> LangGraph summarize_with_llm
    -> structured PremarketLLMOutput
```

DeepSeek uses its OpenAI-compatible endpoint through `ChatOpenAI` with `base_url=https://api.deepseek.com` by default. The existing factual prompt, evidence selection, citation IDs, compliance check, and brief renderer are unchanged.

## Error behavior

- `LLM_PROVIDER=deepseek` without `DEEPSEEK_API_KEY` fails configuration clearly.
- An unsupported provider fails configuration clearly.
- Missing `langchain-openai` or provider initialization errors are surfaced instead of selecting `RuleBasedPremarketLLM`.
- Source collection failures still degrade the run as they do today; this change only removes silent LLM fallback.

## Verification

Add focused tests for:

- DeepSeek settings parsing and default model/base URL.
- OpenAI compatibility settings parsing.
- Provider selection and unsupported/missing-key errors.
- Existing workflow tests continuing to use an injected fake LLM without network access.

Do not make a real DeepSeek request in automated tests. A manual smoke test will be run only after the user adds `DEEPSEEK_API_KEY` locally.
