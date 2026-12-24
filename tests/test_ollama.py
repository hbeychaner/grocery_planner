import pytest
from unittest.mock import AsyncMock, patch
import httpx
from app.services.ollama import OllamaService


@pytest.mark.asyncio
async def test_ollama_health_check_success() -> None:
    service = OllamaService(enabled=True)
    with patch.object(service, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.get.return_value = httpx.Response(200, json={"models": []})
        mock_get_client.return_value = mock_client

        healthy = await service.health_check()
        assert healthy is True


@pytest.mark.asyncio
async def test_ollama_health_check_disabled() -> None:
    service = OllamaService(enabled=False)
    assert await service.health_check() is False


@pytest.mark.asyncio
async def test_ollama_semaphore_serializes_concurrent_calls() -> None:
    """Ensure OllamaService queues concurrent requests via Semaphore(1)."""
    import asyncio

    service = OllamaService(enabled=True, think=False, max_concurrency=1)
    active = 0
    max_active = 0

    async def fake_post(*args: object, **kwargs: object) -> httpx.Response:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return httpx.Response(200, json={"response": '{"relevant_indices": [0]}'})

    with patch.object(service, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post.side_effect = fake_post
        mock_get_client.return_value = mock_client

        results = await asyncio.gather(
            service.generate([{"role": "user", "content": "a"}]),
            service.generate([{"role": "user", "content": "b"}]),
            service.generate([{"role": "user", "content": "c"}]),
        )
        assert all(r is not None for r in results)
        assert max_active == 1


@pytest.mark.asyncio
async def test_ollama_caches_identical_prompts() -> None:
    """Identical prompts must return cached results without making a second API call."""
    service = OllamaService(enabled=True, think=False)
    mock_payload = {"response": '{"relevant_indices": [0]}'}

    with patch.object(service, "_get_client") as mock_get_client:
        mock_client = AsyncMock()
        mock_client.post.return_value = httpx.Response(200, json=mock_payload)
        mock_get_client.return_value = mock_client

        first = await service.generate([{"role": "user", "content": "blueberries"}])
        second = await service.generate([{"role": "user", "content": "blueberries"}])

        assert first is not None and second is not None
        assert first.text == second.text
        assert mock_client.post.call_count == 1


@pytest.mark.asyncio
async def test_gemini_can_disable_thinking() -> None:
    """thinking=False must reach Gemini, so short answers are not cut off by thinking tokens."""
    from types import SimpleNamespace
    from app.services.llm import GeminiLLMService

    service = GeminiLLMService(api_key="test-key", model="gemini-3.5-flash", enabled=True)
    fake_resp = SimpleNamespace(
        text='{"relevant_indices": [0]}',
        function_calls=[],
        candidates=[],
        usage_metadata=SimpleNamespace(
            prompt_token_count=20,
            candidates_token_count=10,
            cached_content_token_count=0,
            thoughts_token_count=0,
            total_token_count=30,
        ),
    )

    with patch("app.services.llm.genai.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value
        mock_client.aio.models.generate_content = AsyncMock(return_value=fake_resp)

        response = await service.generate([{"role": "user", "content": "hi"}], max_tokens=256, thinking=False)

        assert response is not None
        call_cfg = mock_client.aio.models.generate_content.call_args.kwargs["config"]
        assert call_cfg.thinking_config is not None
        assert call_cfg.thinking_config.thinking_budget == 0
        assert call_cfg.max_output_tokens >= 256
