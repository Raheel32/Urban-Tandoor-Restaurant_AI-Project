"""
LLM adapter. The agent only knows this tiny interface:

    llm.user_message(text)                 -> a history item for the customer's message
    llm.tool_results_message([(call, out)])-> a history item carrying tool outputs back to the model
    llm.generate(system, history, specs)   -> LLMResult(text, calls, content)

`content` (the model's own message) is stored in the history exactly as received. Gemini 3 models attach
hidden "thought signatures" to function calls and expect to see them again, so we never rebuild that message.
Switching to another provider means writing one more adapter class; nothing else changes.
"""
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app import config

log = logging.getLogger(__name__)


class LLMError(Exception):
    """The model could not be reached / refused. Message is safe to show to the customer."""


@dataclass
class ToolCall:
    name: str
    args: dict
    id: str | None = None


@dataclass
class LLMResult:
    text: str
    calls: list = field(default_factory=list)
    content: Any = None            # provider-native message to append to the history (None = nothing usable)
    usage: dict = field(default_factory=dict)   # tokens used: {"input": n, "output": n} when the provider reports them


def _to_gemini_schema(node):
    """Our JSON-schema dict -> the dict shape google-genai's Schema expects (types in UPPER CASE)."""
    if isinstance(node, dict):
        return {k: (v.upper() if k == "type" and isinstance(v, str) else _to_gemini_schema(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_to_gemini_schema(v) for v in node]
    return node


class GeminiLLM:
    RETRY_CODES = (429, 500, 502, 503, 504)
    MAX_ATTEMPTS = 2                      # worst case ~ 2 x timeout + 2 s, instead of minutes

    def __init__(self, api_key: str | None = None, model: str | None = None, client=None):
        from google.genai import types
        self.types = types
        self.model = model or config.GEMINI_CHAT_MODEL
        if client is None:
            key = api_key or config.GEMINI_API_KEY
            if not key or key.startswith("your-"):
                raise LLMError("GEMINI_API_KEY is missing or still a placeholder. On your PC put the real key in the .env file; on Streamlit Cloud "
                               "put it in Settings > Secrets (a top-level line: GEMINI_API_KEY = \"your real key\"), then save.")
            from google import genai
            client = genai.Client(api_key=key, http_options=types.HttpOptions(
                timeout=config.CHAT_TIMEOUT_SECONDS * 1000,
                retry_options=types.HttpRetryOptions(attempts=1)))     # no hidden SDK retries: ours are visible and bounded
        self.client = client

    # ---- history items -------------------------------------------------
    def user_message(self, text: str):
        return self.types.Content(role="user", parts=[self.types.Part.from_text(text=text)])

    def model_message(self, text: str):
        """A plain-text answer from the assistant (used to rebuild the context of a resumed chat)."""
        return self.types.Content(role="model", parts=[self.types.Part.from_text(text=text)])

    def tool_results_message(self, results: list):
        parts = [self.types.Part(function_response=self.types.FunctionResponse(
            id=call.id, name=call.name, response={"result": output})) for call, output in results]
        return self.types.Content(role="user", parts=parts)

    # ---- generation ----------------------------------------------------
    def _declarations(self, specs: list) -> list:
        out = []
        for s in specs:
            params = s.get("parameters") or {}
            schema = self.types.Schema.model_validate(_to_gemini_schema(params)) if params.get("properties") else None
            out.append(self.types.FunctionDeclaration(name=s["name"], description=s["description"], parameters=schema))
        return out

    def generate(self, system: str, history: list, specs: list) -> LLMResult:
        thinking = None
        level = config.GEMINI_THINKING_LEVEL.upper()
        if level and self.model.startswith("gemini-3"):        # lower thinking effort = much faster replies
            thinking = self.types.ThinkingConfig(thinking_level=getattr(self.types.ThinkingLevel, level))
        cfg = self.types.GenerateContentConfig(
            system_instruction=system,
            thinking_config=thinking,
            tools=[self.types.Tool(function_declarations=self._declarations(specs))],
            # we run the tool loop ourselves (agent.py) so every step is visible, testable and bounded
            automatic_function_calling=self.types.AutomaticFunctionCallingConfig(disable=True),
        )
        last_exc = None
        for attempt in range(self.MAX_ATTEMPTS):
            try:
                resp = self.client.models.generate_content(model=self.model, contents=history, config=cfg)
                return self._parse(resp)
            except Exception as exc:
                last_exc = exc
                code = getattr(exc, "code", None)
                if code in self.RETRY_CODES and attempt < self.MAX_ATTEMPTS - 1:
                    log.warning("Gemini error %s; retrying once in 2s", code)
                    time.sleep(2)                       # a customer is waiting: one quick retry, not a long back-off
                    continue
                break
        code = getattr(last_exc, "code", None)
        slow = code in (500, 502, 503, 504) or any(w in f"{type(last_exc).__name__} {last_exc}".lower()
                                                    for w in ("timeout", "timed out"))
        if slow:
            raise LLMError(f"The AI model '{self.model}' is overloaded or too slow right now. Please try again, or set "
                           f"GEMINI_CHAT_MODEL to another model (for example gemini-3.5-flash-lite) in .env.") from last_exc
        if code == 429:
            raise LLMError("The assistant is very busy right now (rate limit). Please try again in a minute.") from last_exc
        if code in (400, 404):
            raise LLMError(f"The AI model request was rejected ({code}). Check GEMINI_CHAT_MODEL in .env: {str(last_exc)[:150]}") from last_exc
        if code in (401, 403):
            raise LLMError("The Gemini API key was rejected. Check GEMINI_API_KEY in .env.") from last_exc
        raise LLMError("I couldn't reach the AI service just now. Please try again.") from last_exc

    def transcribe(self, audio: bytes, mime: str, instruction: str) -> str:
        """A voice note -> the words in it (docs/VOICE.md). The audio goes to Gemini only for this call; we keep nothing."""
        cfg = self.types.GenerateContentConfig(temperature=0)
        parts = [self.types.Part.from_bytes(data=audio, mime_type=mime), self.types.Part.from_text(text=instruction)]
        try:
            resp = self.client.models.generate_content(model=config.GEMINI_VOICE_MODEL,
                                                       contents=[self.types.Content(role="user", parts=parts)], config=cfg)
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code == 429:
                raise LLMError("The assistant is very busy right now. Please type your message instead.") from exc
            if code in (400, 404):
                raise LLMError("This voice note could not be read. Please try again or type your message.") from exc
            raise LLMError("I couldn't hear that just now. Please try again or type your message.") from exc
        return (getattr(resp, "text", None) or "").strip()

    @staticmethod
    def _usage(resp) -> dict:
        meta = getattr(resp, "usage_metadata", None)
        if meta is None:
            return {}
        found = {"input": getattr(meta, "prompt_token_count", None), "output": getattr(meta, "candidates_token_count", None),
                 "thinking": getattr(meta, "thoughts_token_count", None)}
        return {k: v for k, v in found.items() if isinstance(v, int)}

    def _parse(self, resp) -> LLMResult:
        usage = self._usage(resp)
        candidates = getattr(resp, "candidates", None) or []
        content = candidates[0].content if candidates else None
        if content is None or not getattr(content, "parts", None):
            return LLMResult(text="", calls=[], content=None, usage=usage)
        text = "".join(p.text for p in content.parts if getattr(p, "text", None) and not getattr(p, "thought", False))
        calls = [ToolCall(p.function_call.name, dict(p.function_call.args or {}), getattr(p.function_call, "id", None))
                 for p in content.parts if getattr(p, "function_call", None)]
        return LLMResult(text=text.strip(), calls=calls, content=content, usage=usage)
