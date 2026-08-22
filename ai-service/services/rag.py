import hashlib
import os
import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

CHROMA_PATH = os.getenv("CHROMA_PATH", ".chromadb")


class RAGService:
    def __init__(self):
        self._client = chromadb.PersistentClient(path=CHROMA_PATH)
        # DefaultEmbeddingFunction uses sentence-transformers/all-MiniLM-L6-v2
        # Downloads ~80 MB on first use, runs locally on CPU — no API key needed.
        ef = DefaultEmbeddingFunction()
        self._collection = self._client.get_or_create_collection(
            name="figma_components",
            embedding_function=ef,
        )

    def store(self, metadata: str, code: str, component_name: str, framework: str) -> None:
        doc_id = hashlib.md5(metadata.encode()).hexdigest()
        self._collection.upsert(
            ids=[doc_id],
            documents=[metadata],
            metadatas=[{"code": code, "component": component_name, "framework": framework}],
        )

    def retrieve(self, metadata: str, n_results: int = 3) -> list[str]:
        try:
            count = self._collection.count()
            if count == 0:
                return []
            results = self._collection.query(
                query_texts=[metadata],
                n_results=min(n_results, count),
            )
            if results["metadatas"] and results["metadatas"][0]:
                return [m["code"] for m in results["metadatas"][0] if m.get("code")]
        except Exception:
            pass
        return []

    def clear(self) -> int:
        """Delete all stored examples and recreate the collection."""
        count = self._collection.count()
        self._client.delete_collection(name="figma_components")
        self._collection = self._client.get_or_create_collection(
            name="figma_components",
            embedding_function=DefaultEmbeddingFunction(),
        )
        return count
