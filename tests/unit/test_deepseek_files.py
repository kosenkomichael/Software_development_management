import json
import unittest
from unittest.mock import patch

import httpx
from openai import AsyncOpenAI
from tenacity import wait_none

from app.core.config import settings
from app.services.llm.openai_client import OpenAICompatibleClient


class DeepSeekFilesTest(unittest.IsolatedAsyncioTestCase):
    async def test_chat_retry_uses_the_uploaded_file_id(self) -> None:
        uploads: list[bytes] = []
        completions: list[dict] = []

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/files":
                uploads.append(request.content)
                return httpx.Response(200, json={"id": "file-api-test"})

            self.assertEqual(request.url.path, "/chat/completions")
            completions.append(json.loads(request.content))
            if len(completions) == 1:
                return httpx.Response(503, json={"error": {"message": "busy"}})
            return httpx.Response(
                200,
                json={
                    "choices": [{
                        "message": {"content": "## Конспект", "role": "assistant"},
                        "finish_reason": "stop",
                    }],
                },
            )

        async with AsyncOpenAI(
            api_key="test-key",
            base_url="https://api.deepseek.com",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        ) as sdk:
            with (
                patch.object(settings, "llm_provider", "deepseek"),
                patch.object(settings, "deepseek_document_purpose", "rich_layout_recognition"),
                patch("app.services.llm.openai_client.AsyncOpenAI", return_value=sdk),
                patch.object(OpenAICompatibleClient.complete.retry, "wait", wait_none()),
            ):
                client = OpenAICompatibleClient()
                part = await client.upload_document("lecture.pdf", b"%PDF-test", "application/pdf")
                result = await client.complete("Tutor", "Summarize", file_parts=[part])

        self.assertEqual(result, "## Конспект")
        self.assertEqual(len(uploads), 1)
        multipart = uploads[0]
        self.assertLess(multipart.index(b'name="purpose"'), multipart.index(b'name="file"'))
        self.assertIn(b"rich_layout_recognition", multipart)
        self.assertIn(b'name="expires_after[anchor]"', multipart)
        self.assertIn(b'name="expires_after[seconds]"', multipart)
        self.assertIn(b"3600", multipart)
        self.assertEqual(len(completions), 2)
        self.assertEqual(completions[0], completions[1])
        payload = completions[0]
        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(payload["max_tokens"], 393_216)
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["messages"][1]["content"][0], {
            "type": "file",
            "file_id": "file-api-test",
        })

    async def test_quiz_requests_json_without_a_file_upload(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/chat/completions")
            payload = json.loads(request.content)
            self.assertEqual(payload["response_format"], {"type": "json_object"})
            self.assertEqual(payload["messages"][1]["content"], "Study notes")
            return httpx.Response(
                200,
                json={
                    "choices": [{
                        "message": {"content": '{"questions":[]}', "role": "assistant"},
                        "finish_reason": "stop",
                    }],
                },
            )

        async with AsyncOpenAI(
            api_key="test-key",
            base_url="https://api.deepseek.com",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        ) as sdk:
            with (
                patch.object(settings, "llm_provider", "deepseek"),
                patch("app.services.llm.openai_client.AsyncOpenAI", return_value=sdk),
            ):
                result = await OpenAICompatibleClient().complete(
                    "Return JSON", "Study notes", json_output=True
                )
        self.assertEqual(json.loads(result), {"questions": []})
