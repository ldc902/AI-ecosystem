import logging
import re
from dataclasses import dataclass

from litellm import acompletion

from app.models import Agent


logger = logging.getLogger(__name__)
MAX_CONTEXT_CHARS = 48_000


@dataclass(frozen=True)
class ProviderRuntime:
    provider_type: str
    api_base: str | None
    api_key: str | None
    enabled: bool


def _safe_error(error: Exception) -> str:
    message = str(error) or error.__class__.__name__
    message = re.sub(
        r"(?i)(sk|rk|pk)-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}",
        "[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|access[_-]?token|secret)(\s*[:=]\s*)(?:Bearer\s+)?[^\s,;]+",
        r"\1\2[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)([?&](?:api[_-]?key|key|token)=)[^&\s]+",
        r"\1[REDACTED]",
        message,
    )
    return message[:500]


def _user_content(prompt: str, context: list[tuple[str, str]] | None) -> str:
    if not context:
        return prompt

    remaining = max(0, MAX_CONTEXT_CHARS - len(prompt))
    sections: list[str] = []
    omitted = 0
    for name, output in context:
        heading = f"\n\n### {name}\n"
        if remaining <= len(heading) + 32:
            omitted += 1
            continue
        text = str(output)
        available = remaining - len(heading)
        if len(text) > available:
            marker = "\n...[earlier agent output truncated]"
            text = text[: max(0, available - len(marker))] + marker
        section = heading + text
        sections.append(section)
        remaining -= len(section)
        if len(text) < len(str(output)):
            omitted += 1
            break

    if omitted:
        sections.append(f"\n\n[{omitted} additional agent contribution(s) omitted or truncated]")
    return prompt + "\n\n## Outputs from collaborating agents" + "".join(sections)


class LLMService:
    async def complete(
        self,
        agent: Agent,
        provider: ProviderRuntime | None,
        prompt: str,
        context: list[tuple[str, str]] | None = None,
        max_tokens: int = 1200,
        system_prompt_override: str | None = None,
    ) -> str:
        provider_prefix = agent.model.split("/", 1)[0]
        if provider is None or not provider.enabled:
            raise RuntimeError("No enabled provider is configured for model prefix: " + provider_prefix)
        if not provider.api_key and provider.provider_type != "ollama":
            raise RuntimeError("This provider has no API key configured.")
        if provider.provider_type == "ollama" and not provider.api_base:
            raise RuntimeError("Set the Ollama API base URL, for example http://localhost:11434.")

        messages = [
            {"role": "system", "content": system_prompt_override or agent.system_prompt},
            {"role": "user", "content": _user_content(prompt, context)},
        ]
        try:
            response = await acompletion(
                model=agent.model,
                messages=messages,
                api_key=provider.api_key,
                api_base=provider.api_base,
                max_tokens=max_tokens,
                timeout=120,
                num_retries=1,
            )
            if not response.choices:
                raise RuntimeError("The model returned no response choices.")
            content = response.choices[0].message.content
            if isinstance(content, list):
                content = "\n".join(
                    str(item.get("text", "")) if isinstance(item, dict) else str(item)
                    for item in content
                )
            if not content or not str(content).strip():
                raise RuntimeError("The model returned an empty response.")
            return str(content).strip()
        except Exception as exc:
            logger.warning("Model call failed for %s (%s)", agent.model, exc.__class__.__name__)
            raise RuntimeError(_safe_error(exc)) from exc
