"""向量客户端测试：全部使用真实 embedding 服务，不使用 fake client。"""

from __future__ import annotations

import math

import pytest

from app.core.config import settings
from app.services.llm import (
    EmbeddingClient,
    EmbeddingError,
    build_embedding_client,
    normalize,
)


def _norm(vector: list[float]) -> float:
    """计算 L2 范数。"""
    return math.sqrt(sum(value * value for value in vector))


def _cosine(left: list[float], right: list[float]) -> float:
    """计算两个向量的余弦相似度。"""
    return sum(a * b for a, b in zip(left, right, strict=True))


def test_embedder_configuration() -> None:
    """当前 .env 必须配置真实的 embedding 服务。"""
    assert settings.EMBEDDING_BASE_URL
    assert settings.EMBEDDING_MODEL
    assert settings.EMBEDDING_DIM > 0

    client = build_embedding_client(settings)
    assert client.model == settings.EMBEDDING_MODEL
    assert client.dim == settings.EMBEDDING_DIM


def test_embed_single_text_with_real_service(real_embedder: EmbeddingClient) -> None:
    """真实请求：单条文本应返回配置维度的归一化向量。"""
    vectors = real_embedder.embed(["系统应支持用户通过账号和密码登录。"])

    assert len(vectors) == 1
    vector = vectors[0]
    assert len(vector) == settings.EMBEDDING_DIM
    assert all(math.isfinite(value) for value in vector)
    assert _norm(vector) == pytest.approx(1.0, abs=1e-4)
    assert any(value != 0.0 for value in vector)


def test_embed_batch_with_real_service(real_embedder: EmbeddingClient) -> None:
    """真实请求：多条文本应逐条返回，顺序与输入一致。"""
    texts = [
        "用户登录功能",
        "登录失败应提示错误信息",
        "导出统计报表",
    ]

    vectors = real_embedder.embed(texts)

    assert len(vectors) == len(texts)
    assert all(len(vector) == settings.EMBEDDING_DIM for vector in vectors)
    assert all(_norm(vector) == pytest.approx(1.0, abs=1e-4) for vector in vectors)
    assert len({tuple(vector[:8]) for vector in vectors}) == len(texts)


def test_embed_batch_size_one_with_real_service(
    real_embedder: EmbeddingClient,
) -> None:
    """真实请求：batch_size=1 时分批仍返回全部结果。"""
    _ = real_embedder
    client = EmbeddingClient(
        base_url=settings.EMBEDDING_BASE_URL,
        api_key=settings.EMBEDDING_API_KEY or None,
        model=settings.EMBEDDING_MODEL,
        dim=settings.EMBEDDING_DIM,
        batch_size=1,
        timeout=settings.LLM_TIMEOUT,
    )

    vectors = client.embed(["用户登录", "报表导出"])

    assert len(vectors) == 2
    assert all(len(vector) == settings.EMBEDDING_DIM for vector in vectors)
    assert all(_norm(vector) == pytest.approx(1.0, abs=1e-4) for vector in vectors)


def test_semantically_related_texts_cluster(real_embedder: EmbeddingClient) -> None:
    """真实请求：登录相关文本应比无关报表文本更相似。"""
    login, login_alt, report = real_embedder.embed(
        [
            "系统应支持用户登录。",
            "用户通过账号和密码登录系统。",
            "导出 Excel 统计报表。",
        ]
    )

    related = _cosine(login, login_alt)
    unrelated = _cosine(login, report)
    assert related > unrelated


def test_embed_empty_input_does_not_request(real_embedder: EmbeddingClient) -> None:
    """空输入直接返回空列表，不发起请求。"""
    assert real_embedder.embed([]) == []


def test_real_service_dimension_mismatch(real_embedder: EmbeddingClient) -> None:
    """真实请求返回 1024 维时，配置成 3 维应抛维度错误。"""
    _ = real_embedder
    client = EmbeddingClient(
        base_url=settings.EMBEDDING_BASE_URL,
        api_key=settings.EMBEDDING_API_KEY or None,
        model=settings.EMBEDDING_MODEL,
        dim=3,
        timeout=settings.LLM_TIMEOUT,
    )

    with pytest.raises(EmbeddingError, match="维度不符"):
        client.embed(["维度校验"])


def test_normalize() -> None:
    """归一化函数的纯计算测试。"""
    assert normalize([3.0, 4.0]) == pytest.approx([0.6, 0.8])
    assert normalize([0.0, 0.0]) == [0.0, 0.0]
