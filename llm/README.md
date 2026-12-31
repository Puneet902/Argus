# `llm`

Provider-agnostic LLM layer implementing `contracts.ModelClient`. Supports Groq (default), OpenAI-compatible endpoints (OpenAI, Ollama, vLLM), Anthropic, and Google Gemini, with role-based routing, retries, automatic fallback, structured JSON repair, prompt-injection framing, cost estimation, and a hard monthly budget guard.
