import httpx

from app.core.exceptions import AppError
from app.core.settings import settings


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = httpx.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
                timeout=90,
            )
            response.raise_for_status()
            payload = response.json()
            embeddings = payload.get("embeddings") or []
        except Exception as exc:
            raise AppError(
                "EMBEDDING_UNAVAILABLE",
                "本地 Ollama Embedding 服务不可用",
                502,
                {"model": self.model, "base_url": self.base_url},
            ) from exc
        if len(embeddings) != len(texts):
            raise AppError("EMBEDDING_INVALID", "Embedding 返回数量不正确", 502)
        return embeddings


embedder = OllamaEmbedder(settings.ollama_base_url, settings.ollama_embed_model)
