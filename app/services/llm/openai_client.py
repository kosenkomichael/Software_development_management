import logging

from openai import APIConnectionError, APIStatusError, AsyncOpenAI
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.services.llm.base import AbstractLLMClient

logger = logging.getLogger(__name__)

_DEEPSEEK_MAX_OUTPUT_TOKENS = 393_216


class IncompleteCompletionError(RuntimeError):
    """The provider returned no usable completion."""


def _retry_completion(exc: BaseException) -> bool:
    if isinstance(exc, APIStatusError):
        return exc.status_code in {408, 409, 429} or exc.status_code >= 500
    return isinstance(exc, (APIConnectionError, IncompleteCompletionError))


class OpenAICompatibleClient(AbstractLLMClient):
    def __init__(self) -> None:
        self.uses_files_api = settings.llm_provider == "deepseek"
        self.model = "deepseek-flash" if self.uses_files_api else settings.llm_model
        self._client = AsyncOpenAI(
            api_key=settings.deepseek_api_key if self.uses_files_api else settings.llm_api_key,
            base_url="https://api.deepseek.com" if self.uses_files_api else settings.llm_api_base,
            max_retries=0,
        )

    async def upload_document(self, filename: str, data: bytes, mime: str) -> dict:
        uploaded = await self._client.files.create(
            file=(filename, data, mime),
            purpose=settings.deepseek_document_purpose,
            extra_body={
                "expires_after[anchor]": "created_at",
                "expires_after[seconds]": "3600",
            },
            timeout=250.0,
        )
        return {"type": "file", "file_id": uploaded.id}

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception(_retry_completion),
        reraise=True,
    )
    async def complete(
        self, system: str, user: str, file_parts: list[dict] | None = None, *,
        json_output: bool = False,
    ) -> str:
        content: str | list[dict] = user
        if file_parts:
            content = [*file_parts, {"type": "text", "text": user}]
        options = {}
        max_tokens = settings.llm_max_tokens
        if self.uses_files_api:
            options["extra_body"] = {"thinking": {"type": "disabled"}}
            if json_output:
                options["response_format"] = {"type": "json_object"}
            if file_parts:
                max_tokens = _DEEPSEEK_MAX_OUTPUT_TOKENS
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            max_tokens=max_tokens,
            **options,
        )
        choice = response.choices[0]
        content = choice.message.content or ""
        if self.uses_files_api:
            if response.usage:
                logger.info(
                    "DeepSeek generation model=%s input_tokens=%d output_tokens=%d finish_reason=%s",
                    self.model, response.usage.prompt_tokens,
                    response.usage.completion_tokens, choice.finish_reason,
                )
            if choice.finish_reason != "stop":
                raise ValueError(f"DeepSeek generation stopped with {choice.finish_reason!r}")
            if not content.strip():
                raise IncompleteCompletionError("DeepSeek returned an empty completion")
        return content
