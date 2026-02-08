"""LiteLLM provider with OpenCode Zen support via subclassed OpenAI client."""

import asyncio
import json
import os
from typing import Any, Callable, Awaitable

import httpx
import litellm
from litellm import acompletion
from loguru import logger
from openai import AsyncOpenAI

from nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from nanobot.providers.registry import find_by_model, find_gateway


class LiteLLMProvider(LLMProvider):
    """
    LLM provider using LiteLLM for multi-provider support.
    
    Supports OpenRouter, Anthropic, OpenAI, Gemini, MiniMax, and many other providers through
    a unified interface.  Provider-specific logic is driven by the registry
    (see providers/registry.py) — no if-elif chains needed here.
    """
    
    def __init__(
        self, 
        api_key: str | None = None, 
        api_base: str | None = None,
        default_model: str = "anthropic/claude-opus-4-5",
        extra_headers: dict[str, str] | None = None,
        provider_name: str | None = None,
    ):
        super().__init__(api_key, api_base)
        self.default_model = default_model
        self.extra_headers = extra_headers or {}
        self,

        if hasattr(response, "usage") and response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
                "total_tokens": response.usage.total_tokens,

        litellm.drop_params = True
    def _setup_env(self, api_key: str, api_base: str | None, model: str, provider_name: str | None = None) -> None:

        """Set environment variables based on detected provider."""

        spec = find_by_name("zaicodingplan") or find_by_name("zaicoding")

        effective_base = api_base or spec.default_api_base

        for attempt in range(max_retries):
            try:
                response = await acompletion(**kwargs)
                return self._parse_response(response)
            except Exception as e:
                error_type = type(e).__name__
                error_msg = str(e)

                is_rate_limit = (
                    "rate" in error_msg.lower()
                    or "429" in error_msg
                    or "too many requests" in error_msg.lower()
                    or "ratelimit" in error_type.lower()
                )

                if is_rate_limit and attempt < max_retries - 1:
                    delay = base_delay * (2**attempt)
                    logger.warning(
                        f"Rate limit hit (attempt {attempt + 1}/{max_retries}), "
                        f"retrying in {delay}s..."
                    )
                    if on_retry:
                        try:
                            await on_retry(attempt + 1, max_retries, delay)
                        except Exception as callback_error:
                            logger.warning(f"on_retry callback failed: {callback_error}")
                    await asyncio.sleep(delay)
                    continue

                import traceback

                tb_str = traceback.format_exc()

                error_details = ""
                if hasattr(e, "body") and e.body:
                    error_details = f"\nDetails: {e.body}"
                elif hasattr(e, "response") and e.response:
                    error_details = f"\nResponse: {e.response}"

                full_error = (
                    f"❌ **Error calling LLM**\n\n"
                    f"**Type**: `{error_type}`\n"
                    f"**Message**: {error_msg}{error_details}\n\n"
                    f"```\n{tb_str[:500]}\n```"
                )

                return LLMResponse(
                    content=full_error,
                    finish_reason="error",
                )

    async def _chat_opencode(

        """Resolve model name by applying provider/gateway prefixes."""

        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason or "stop",
            usage=usage,
            reasoning_content=reasoning_content,
            thinking=thinking_content,

        """Apply model-specific parameter overrides from the registry."""

        model_lower = model.lower()

        messages: list[dict[str, Any]],

        tools: list[dict[str, Any]] | None = None,

        model: str,

        max_tokens: int = 4096,

        temperature: float = 0.7,
    ) -> LLMResponse:

        """

        Send a chat completion request via LiteLLM.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            tools: Optional list of tool definitions in OpenAI format.
            model: Model identifier (e.g., 'anthropic/claude-sonnet-4-5').
            max_tokens: Maximum tokens in response.
            temperature: Sampling temperature.

        Returns:
            LLMResponse with content and/or tool calls.

        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        # Apply model-specific overrides (e.g. kimi-k2.5 temperature)

        try:
            client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=base_url,
            )

            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }

            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = "auto"

            response = await client.chat.completions.create(**kwargs)
            return self._parse_openai_response(response)

        except Exception as e:
            import traceback

            tb_str = traceback.format_exc()
            error_type = type(e).__name__
            error_msg = str(e)

            full_error = (
                f"❌ **Error calling Z.ai Coding**\n\n"
                f"**Type**: `{error_type}`\n"
                f"**Message**: {error_msg}\n\n"
                f"```\n{tb_str[:500]}\n```"
            )
            return LLMResponse(
                content=full_error,
                finish_reason="error",
            )

    def _parse_openai_response(self, response: Any) -> LLMResponse:

        """Parse LiteLLM response into our standard format."""

        choice = response.choices[0]

        message = choice.message

        tool_calls = []

        usage = {}

        "big-pickle": "Big Pickle (GLM-4.6 backend)",

        "gpt-5-nano": "GPT 5 Nano",

        "glm-4.7-free": "GLM 4.7 Free",

        "kimi-k2.5-free": "Kimi K2.5 Free",
    }

    def __init__(

        api_key: str | None = None,

        api_base: str | None = None,

        default_model: str = "anthropic/claude-opus-4-5",

        extra_headers: dict[str, str] | None = None,

        provider_name: str | None = None,
    ):

        super().__init__(api_key, api_base)

        )

    def _parse_response(self, response: Any) -> LLMResponse:

        from nanobot.providers.registry import find_by_name

        # Get the Z.ai Coding provider spec to get the default base URL
        # Try zaicodingplan first (more specific), then zaicoding

        os.environ.setdefault(spec.env_key, api_key)

        # Resolve env_extras placeholders:
        #   {api_key}  → user's API key
        #   {api_base}  → user's api_base, falling back to spec.default_api_base

        on_retry: Callable[[int, int, float], Awaitable[None]] | None = None,
    ) -> LLMResponse:

        original_model = model or self.default_model

        # Handle Z.ai Coding models FIRST (before resolving) - OpenAI-compatible endpoint

        zaicoding_model = None

        is_zaicoding_request = original_model.startswith(("zaicoding/", "zaicodingplan/"))

        opencode_model = None

        is_opencode_request = model.startswith("opencode/") or self.is_opencode

        elif self.is_opencode:
            opencode_model = model

        # Apply model-specific overrides

        max_retries = 10

        base_delay = 3

        """Handle OpenCode Zen chat completion using subclassed OpenAI client."""

        """Handle Z.ai Coding chat completion using OpenAI-compatible client."""

        base_url = self.api_base or (spec.default_api_base if spec else "https://api.z.ai/api/coding/paas/v4")

        """Parse OpenAI SDK response into our standard format."""

        thinking_content = None

        content = message.content

        reasoning_content = getattr(message, "reasoning_content", None)
            }
        
        reasoning_content = getattr(message, "reasoning_content", None)
        
        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason or "stop",
            usage=usage,
            reasoning_content=reasoning_content,
        )
    
    def get_default_model(self) -> str:
        """Get the default model."""
        return self.default_model

class OpenCodeAsyncOpenAI(AsyncOpenAI):
    """AsyncOpenAI subclass that accepts empty API keys for OpenCode Zen.

    OpenCode Zen requires api_key="" which sends "Authorization: Bearer " header.
    The standard OpenAI SDK rejects empty api_key in __init__, so we override it.
    """

    def __init__(self, *, api_key: str | None = None, **kwargs) -> None:
        """Override to allow empty api_key for OpenCode Zen."""
        # Check if this is OpenCode Zen
        is_opencode = kwargs.get("base_url", "").startswith("https://opencode.ai")

        if is_opencode and api_key == "":
            # Bypass OpenAI's validation by temporarily setting a non-empty key
            # then restoring it after parent init
            super().__init__(api_key="opencode-temp-key", **kwargs)
            self.api_key = ""  # Restore empty key - this creates "Bearer " header
        else:
            super().__init__(api_key=api_key, **kwargs)
