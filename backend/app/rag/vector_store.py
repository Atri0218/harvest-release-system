from typing import Any

import chromadb

from app.core.settings import settings


class VectorStore:
    def __init__(self) -> None:
        path = settings.resolve_path(settings.chroma_persist_dir)
        path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection(
            name="knowledge_chunks",
            metadata={"hnsw:space": "cosine"},
        )

    def upsert(
        self,
        ids: list[str],
        embeddings: list[list[float]],
        documents: list[str],
        metadatas: list[dict[str, Any]],
    ) -> None:
        if not ids:
            return
        self.collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    def query(self, embedding: list[float], limit: int) -> list[dict[str, Any]]:
        if self.collection.count() == 0:
            return []
        result = self.collection.query(
            query_embeddings=[embedding],
            n_results=min(limit, self.collection.count()),
            include=["metadatas", "documents", "distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        items: list[dict[str, Any]] = []
        for chunk_id, distance, metadata, content in zip(
            ids,
            distances,
            metadatas,
            documents,
            strict=False,
        ):
            items.append(
                {
                    "chunk_id": chunk_id,
                    "distance": float(distance),
                    "metadata": metadata or {},
                    "content": content or "",
                }
            )
        return items

    def delete_document(self, document_id: int) -> None:
        self.collection.delete(where={"document_id": document_id})

    def delete_version(self, version_id: int) -> None:
        self.collection.delete(where={"version_id": version_id})


vector_store = VectorStore()
