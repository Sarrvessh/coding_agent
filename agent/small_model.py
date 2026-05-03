"""Small model invocation layer — raw OpenRouter API calls via openai SDK."""

import os
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

# Per-million token pricing for supported models
MODEL_PRICING = {
    "deepseek/deepseek-chat":          {"input": 0.14, "output": 0.28},
    "microsoft/phi-3-medium-128k-instruct": {"input": 0.10, "output": 0.10},
    "microsoft/phi-3-mini-128k-instruct":   {"input": 0.10, "output": 0.10},
    "google/gemma-2-9b-it":            {"input": 0.08, "output": 0.08},
    "meta-llama/llama-3.1-8b-instruct": {"input": 0.06, "output": 0.06},
    "mistralai/mistral-7b-instruct":    {"input": 0.07, "output": 0.07},
}

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        api_key = os.environ.get("OPENROUTER_API_KEY", "")
        _client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=api_key,
        )
    return _client


def _get_model() -> str:
    return os.environ.get("SM_MODEL", "deepseek/deepseek-chat")


def _calc_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = MODEL_PRICING.get(model, {"input": 0.14, "output": 0.28})
    return (input_tokens * pricing["input"] + output_tokens * pricing["output"]) / 1_000_000


def call_sm(prompt: str) -> tuple[str, dict]:
    """
    Call the small model with a single user message.

    Returns:
        (response_text, usage_dict) where usage_dict has keys:
        input_tokens, output_tokens, model, cost_usd
    """
    client = _get_client()
    model = _get_model()

    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=1024,
    )

    content = response.choices[0].message.content or ""
    input_tokens = response.usage.prompt_tokens if response.usage else 0
    output_tokens = response.usage.completion_tokens if response.usage else 0
    cost = _calc_cost(model, input_tokens, output_tokens)

    usage = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "model": model,
        "cost_usd": cost,
    }
    return content, usage


def accumulate_sm_usage(state_usage: dict, call_usage: dict) -> dict:
    """Merge a single call's usage into the running state total."""
    return {
        "input": state_usage.get("input", 0) + call_usage.get("input_tokens", 0),
        "output": state_usage.get("output", 0) + call_usage.get("output_tokens", 0),
    }
