"""Resilient Groq LLM client with retry, fallback model, and rule-based fallback."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, TypeVar

from groq import Groq
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text


class GroqResilientClient:
    """Calls Groq Llama 3.3 with retries, fallback model, and deterministic fallback."""

    def __init__(
        self,
        api_key: str = "",
        primary_model: str = "llama-3.3-70b-versatile",
        fallback_model: str = "llama-3.1-8b-instant",
        timeout_seconds: float = 15.0,
        client_factory: Callable[[str, float], Any] | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.timeout_seconds = timeout_seconds
        self.client_factory = client_factory or (
            lambda key, timeout: Groq(api_key=key, timeout=timeout)
        )

    def _call_chat(self, model: str, system_prompt: str, user_prompt: str) -> str:
        client = self.client_factory(self.api_key, self.timeout_seconds)
        response = client.chat.completions.create(
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        content = response.choices[0].message.content
        if not content:
            raise ValueError(f"Empty response from Groq model {model}")
        return content.strip()

    def summarize_text(
        self,
        system_prompt: str,
        user_prompt: str,
        deterministic_fallback: str,
    ) -> tuple[str, str]:
        """Return (summary_text, source_tag). Never raises."""
        if not self.api_key:
            return deterministic_fallback, "rule_based"

        for model_name, tier in (
            (self.primary_model, "groq_primary"),
            (self.fallback_model, "groq_fallback"),
        ):
            try:
                text = self._call_chat(model_name, system_prompt, user_prompt)
                if text:
                    return text, tier
            except Exception:
                continue
        return deterministic_fallback, "rule_based"

    def generate_validated_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_cls: type[T],
        rule_based_builder: Callable[[], dict[str, Any]],
    ) -> tuple[T, str, str, list[str]]:
        """Generate schema-validated JSON via primary -> retry -> fallback model -> rule-based."""
        errors: list[str] = []

        if self.api_key:
            attempts: list[tuple[str, str, str]] = [
                (self.primary_model, "groq_primary", user_prompt),
            ]

            # 1. Primary attempt
            primary_err: str | None = None
            try:
                raw = self._call_chat(self.primary_model, system_prompt, user_prompt)
                parsed = json.loads(_strip_json_fences(raw))
                validated = schema_cls.model_validate(parsed)
                return validated, self.primary_model, "groq_primary", errors
            except (Exception, json.JSONDecodeError, ValidationError) as exc:
                primary_err = f"primary ({self.primary_model}): {exc}"
                errors.append(primary_err)

            # 2. Retry primary with feedback
            retry_prompt = (
                f"{user_prompt}\n\nYour previous output failed JSON/schema validation with:\n"
                f"{primary_err}\nRespond ONLY with valid raw JSON matching the required schema."
            )
            try:
                raw_retry = self._call_chat(self.primary_model, system_prompt, retry_prompt)
                parsed_retry = json.loads(_strip_json_fences(raw_retry))
                validated_retry = schema_cls.model_validate(parsed_retry)
                return validated_retry, self.primary_model, "groq_primary_retry", errors
            except (Exception, json.JSONDecodeError, ValidationError) as exc:
                errors.append(f"primary_retry ({self.primary_model}): {exc}")

            # 3. Fallback model attempt
            try:
                raw_fb = self._call_chat(self.fallback_model, system_prompt, retry_prompt)
                parsed_fb = json.loads(_strip_json_fences(raw_fb))
                validated_fb = schema_cls.model_validate(parsed_fb)
                return validated_fb, self.fallback_model, "groq_fallback", errors
            except (Exception, json.JSONDecodeError, ValidationError) as exc:
                errors.append(f"fallback ({self.fallback_model}): {exc}")
        else:
            errors.append("GROQ_API_KEY not configured; using deterministic rule-based plan.")

        # 4. Deterministic rule-based plan (always valid)
        rule_payload = rule_based_builder()
        validated_rule = schema_cls.model_validate(rule_payload)
        return validated_rule, "deterministic-rule-engine", "rule_based", errors
