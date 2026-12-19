# LLM Phase 5 — Enterprise Orchestrator

This layer adds provider failover, circuit breakers, bounded input/output, short-lived deduplication cache, response guarding, secret redaction, and an allowlist-based tool policy.

## Safety boundary
The model never receives direct authority to execute critical operations. Read-only tools are allowlisted; consequential tools require explicit human approval. Unknown tools are denied.

## Provider chain
`AI__LLM_PROVIDER=openai,anthropic,gemini,ollama,deterministic`

Providers are attempted in configured order. Provider outages open a circuit after the configured failure threshold. A short cache prevents duplicate identical requests during incident bursts.

## Gemini in local Compose
The development Compose file offers a separate `cad-gemini` profile. Set `GEMINI_API_KEY` and `CAD_AGENT_URL=http://cad-agent-gemini:8000` in the project `.env`, then run `docker compose --profile cad-gemini up --build -d api cad-agent-gemini`. The default CAD agent remains local Ollama and has no external network route. Gemini requests send the analysis prompt and supplied context to Google's API, so start the Gemini profile only for data approved for that external processing. Keep the key out of source control and logs.

The ChatGPT Free website account is not an API credential. OpenAI API access and billing are separate from ChatGPT subscriptions; browser automation of the free website is not a supported service integration. Use the existing Gemini API adapter or configure an API provider with its own API credentials and terms.

## CAD evidence boundary
The CAD endpoint parses the DXF locally and sends the provider a bounded evidence summary, not the original file. The summary prioritizes semantic layers, entity types, and text tags for doors, windows, furniture, sanitary fixtures, and MEP disciplines. The agents produce analysis only; DXF-to-IFC geometry is a separate converter step. Unlabeled 2D symbols may require inferred dimensions, which are marked for professional review. If the DXF has no explicit MEP route, the agent must report it as absent rather than inventing one.

## Important limitation
The OpenAI and Anthropic adapters are real HTTP integrations, but external provider calls are not executed in the repository test suite. Tests use deterministic fake providers. Production validation still requires credentials, network access, provider quotas, and a controlled integration test.
