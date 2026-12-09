"""A small, swappable layer over LLM providers.

Gemini is the default because the course runs on the free Google stack. Anthropic's Claude
is supported too. With no key configured, the app runs on rule-based text and keyword
matching, so it never stops working.

Keys are read from (in order): the sidebar, Streamlit secrets, environment variables
GEMINI_API_KEY / GOOGLE_API_KEY / ANTHROPIC_API_KEY.
"""
from __future__ import annotations
import json
import os
import re

DEFAULT_MODELS = {"Gemini": "gemini-2.5-flash", "Claude": "claude-haiku-5-5"}
GEMINI_THINKING_HEADROOM = 2048


class LLMError(RuntimeError):
    pass


SECRETS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".streamlit", "secrets.toml")


def local_secrets() -> dict:
    """Read .streamlit/secrets.toml outside Streamlit (e.g. for evaluate.py). Missing or broken file -> {}."""
    try:
        import tomllib
        with open(SECRETS_FILE, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError):
        return {}


def key_from_env(provider: str, secrets=None) -> str:
    names = {"Gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"], "Claude": ["ANTHROPIC_API_KEY"]}.get(provider, [])
    for n in names:
        try:
            if secrets is not None and n in secrets and str(secrets[n]).strip():
                return str(secrets[n]).strip()
        except Exception:
            pass
        if os.environ.get(n):
            return os.environ[n]
    return ""


class LLM:
    def __init__(self, provider: str = "None", api_key: str = "", model: str = ""):
        self.provider = provider
        self.api_key = api_key.strip()
        self.model = model.strip() or DEFAULT_MODELS.get(provider, "")

    @property
    def available(self) -> bool:
        return self.provider in DEFAULT_MODELS and bool(self.api_key)

    def label(self) -> str:
        return f"{self.provider} · {self.model}" if self.available else "Rules only (no AI)"

    def complete(self, system: str, user: str, max_tokens: int = 600, temperature: float = 0.2) -> str:
        if not self.available:
            raise LLMError("No AI provider configured")
        try:
            if self.provider == "Gemini":
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=self.api_key)
                # Gemini 2.5+ models count "thinking" tokens against max_output_tokens, which can leave
                # an empty answer. Give headroom; the prompts themselves keep the answers short.
                r = client.models.generate_content(
                    model=self.model, contents=user,
                    config=types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                                       max_output_tokens=max_tokens + GEMINI_THINKING_HEADROOM))
                text = r.text or ""
            else:
                import anthropic
                client = anthropic.Anthropic(api_key=self.api_key)
                r = client.messages.create(model=self.model, max_tokens=max_tokens, temperature=temperature,
                                           system=system, messages=[{"role": "user", "content": user}])
                text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        except LLMError:
            raise
        except Exception as e:  # network, auth, quota, bad model name
            raise LLMError(f"{self.provider} call failed: {e}") from e
        if not text.strip():
            raise LLMError("The model returned an empty answer")
        return text.strip()

    def complete_json(self, system: str, user: str, max_tokens: int = 1500):
        text = self.complete(system, user + "\n\nReturn only valid JSON, with no other text.", max_tokens=max_tokens, temperature=0)
        return parse_json(text)


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\[.*\]|\{.*\})", text, flags=re.S)
        if m:
            return json.loads(m.group(1))
        raise LLMError("The model did not return valid JSON")
