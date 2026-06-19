"""Local embeddings via Sentence Transformers with FAISS index."""

import asyncio
from functools import partial
from pathlib import Path

import faiss
import numpy as np

from src.core.config import get_settings
from src.core.logging import get_logger

logger = get_logger(__name__)
settings = get_settings()

_model = None
_index: faiss.IndexFlatIP | None = None
_id_map: list[str] = []


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer("all-MiniLM-L6-v2")
        logger.info("embedding_model_loaded", model="all-MiniLM-L6-v2")
    return _model


class EmbeddingService:
    def __init__(self):
        self.model = _get_model()
        self.index_path = Path("./data/faiss/resume_index.faiss")
        self.id_map_path = Path("./data/faiss/resume_ids.txt")

    def _embed_sync(self, text: str) -> np.ndarray:
        if not text.strip():
            return np.zeros(384, dtype=np.float32)
        vec = self.model.encode(text, normalize_embeddings=True)
        return vec.astype(np.float32)

    async def embed(self, text: str) -> np.ndarray:
        return await asyncio.to_thread(self._embed_sync, text)

    async def similarity(self, text1: str, text2: str) -> float:
        if not text1.strip() or not text2.strip():
            return 0.0
        v1, v2 = await asyncio.gather(self.embed(text1), self.embed(text2))
        score = float(np.dot(v1, v2))
        return max(0.0, min(100.0, score * 100))

    def add_to_index(self, doc_id: str, text: str) -> None:
        global _index, _id_map
        vec = self._embed_sync(text).reshape(1, -1)

        if _index is None:
            _index = faiss.IndexFlatIP(vec.shape[1])
            if self.index_path.exists():
                _index = faiss.read_index(str(self.index_path))
            if self.id_map_path.exists():
                _id_map = self.id_map_path.read_text().strip().split("\n")

        _index.add(vec)
        _id_map.append(doc_id)
        self._persist_index()

    def search(self, query: str, k: int = 5) -> list[tuple[str, float]]:
        global _index, _id_map
        if _index is None or _index.ntotal == 0:
            return []

        vec = self._embed_sync(query).reshape(1, -1)
        scores, indices = _index.search(vec, min(k, _index.ntotal))

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx >= 0 and idx < len(_id_map):
                results.append((_id_map[idx], float(score)))
        return results

    def _persist_index(self) -> None:
        global _index, _id_map
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        if _index is not None:
            faiss.write_index(_index, str(self.index_path))
        self.id_map_path.write_text("\n".join(_id_map))
