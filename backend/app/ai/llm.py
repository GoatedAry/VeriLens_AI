"""Configurable LangChain LLM factory with structured output and bounded repair."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import BaseMessage
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from pydantic import BaseModel, SecretStr, ValidationError

from app.config import Settings


class LlmUnavailableError(RuntimeError):
    """Raised when live LLM credentials are missing or provider is unreachable."""


class LlmOutputError(RuntimeError):
    """Raised when structured LLM output fails schema validation even after repair."""


def build_chat_model(settings: Settings) -> ChatGroq | None:
    """Build configured low-temperature ChatGroq model, or None in demo fixture mode."""
    if settings.groq_api_key:
        if settings.llm_provider.lower() != "groq":
            raise LlmUnavailableError(f"Unsupported LLM_PROVIDER '{settings.llm_provider}'.")
        return ChatGroq(
            api_key=SecretStr(settings.groq_api_key),
            model=settings.llm_model,
            temperature=0.0,
            max_tokens=1500,
            timeout=settings.llm_timeout_seconds,
            max_retries=1,
        )

    if settings.app_mode == "live":
        raise LlmUnavailableError(
            "GROQ_API_KEY is required when APP_MODE=live. No silent demo fallback is allowed."
        )
    return None


def _extract_json_block(raw_text: str) -> str:
    """Extract JSON payload from plain text or fenced markdown."""
    fenced = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", raw_text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    brace_match = re.search(r"(\{.*\})", raw_text, re.DOTALL)
    if brace_match:
        return brace_match.group(1)
    return raw_text.strip()


async def invoke_structured_chain[TModel: BaseModel](
    *,
    prompt: ChatPromptTemplate,
    inputs: dict[str, Any],
    schema: type[TModel],
    settings: Settings,
    demo_fallback_fn: Runnable[dict[str, Any], TModel] | None = None,
) -> TModel:
    """Execute a LangChain prompt with structured output and one bounded repair retry."""
    model = build_chat_model(settings)
    if model is None:
        if demo_fallback_fn is None:
            raise LlmUnavailableError("No LLM configured and no demo structured handler supplied.")
        chain = prompt | (lambda pv: demo_fallback_fn.invoke({"prompt_value": pv, **inputs}))
        return await chain.ainvoke(inputs)

    structured_llm = model.with_structured_output(schema, include_raw=True)
    live_chain: Any = prompt | structured_llm
    try:
        result = await live_chain.ainvoke(inputs)
    except Exception as exc:
        raise LlmUnavailableError(f"LLM invocation failed: {type(exc).__name__}") from exc

    if isinstance(result, schema):
        return result
    if isinstance(result, dict):
        parsed_val = result.get("parsed")
        if isinstance(parsed_val, schema):
            return parsed_val

    raw_msg = result.get("raw") if isinstance(result, dict) else None
    raw_content = (
        str(raw_msg.content) if isinstance(raw_msg, BaseMessage) else str(result or "")
    )
    parsing_error = result.get("parsing_error") if isinstance(result, dict) else None

    # Attempt one bounded JSON repair call
    repair_prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You fix malformed JSON to strictly match the requested schema. "
                "Output valid JSON only with no markdown or commentary.",
            ),
            (
                "human",
                "Validation error: {error}\nRaw output:\n<raw_output>\n{raw}\n</raw_output>\n"
                "Return valid JSON matching fields: {fields}",
            ),
        ]
    )
    repair_chain = repair_prompt | model
    try:
        repaired = await repair_chain.ainvoke(
            {
                "error": str(parsing_error or "Schema mismatch"),
                "raw": raw_content[:3000],
                "fields": ", ".join(schema.model_fields.keys()),
            }
        )
        repaired_text = _extract_json_block(str(repaired.content))
        return schema.model_validate(json.loads(repaired_text))
    except (ValidationError, json.JSONDecodeError, Exception) as exc:
        raise LlmOutputError(
            f"Structured output failed validation for {schema.__name__} after repair."
        ) from exc
