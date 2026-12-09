"""
Embedding providers (provider-agnostic). Add a class + a branch in `get_embedding_provider()` to support another one.
Every provider must return vectors with EMBEDDING_DIMENSIONS values.
"""
import hashlib
import logging
import math
import re
import time
from abc import ABC, abstractmethod
from collections import Counter

import requests
from django.conf import settings

from .models import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """A provider is misconfigured or unavailable. The message is safe to show to users."""


class EmbeddingProvider(ABC):
    model_id: str  # stored on every chunk, e.g. "openai:text-embedding-3-small"

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...


# --------------------------------------------------------------------------- local (no API key)
STOPWORDS = frozenset(
    "a an and are as at be but by for from has have he her his i if in is it its of on or our she so that the their "
    "them there they this to us was we were what when where which who will with you your".split()
)
TOKEN_RE = re.compile(r"[a-z0-9]+")


class LocalHashEmbeddings(EmbeddingProvider):
    """
    Deterministic keyword-style embedding (hashed word + bigram counts, L2-normalised).
    Needs no API key or download, so the whole pipeline works out of the box. It matches on shared words, not
    meaning, so use OpenAI (or another semantic model) for production quality.
    """

    model_id = "local:hash-v1"

    def embed(self, texts):
        return [self._embed_one(t) for t in texts]

    @staticmethod
    def _words(text):
        words = []
        for w in TOKEN_RE.findall(text.lower()):
            if w in STOPWORDS:
                continue
            if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
                w = w[:-1]  # crude plural stripping: services -> service
            words.append(w)
        return words

    def _embed_one(self, text):
        words = self._words(text)
        counts = Counter(words + [f"{a}_{b}" for a, b in zip(words, words[1:])])
        vec = [0.0] * EMBEDDING_DIMENSIONS
        for feature, count in counts.items():
            h = int.from_bytes(hashlib.md5(feature.encode()).digest()[:8], "big")
            weight = (1 + math.log(count)) * (0.5 if "_" in feature else 1.0)
            vec[h % EMBEDDING_DIMENSIONS] += weight if (h >> 63) & 1 else -weight
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:  # no usable words: a zero vector breaks cosine distance
            vec[0], norm = 1.0, 1.0
        return [v / norm for v in vec]


# --------------------------------------------------------------------------- OpenAI
class OpenAIEmbeddings(EmbeddingProvider):
    URL = "https://api.openai.com/v1/embeddings"
    BATCH = 64

    def __init__(self, api_key, model):
        self.api_key = api_key
        self.model = model
        self.model_id = f"openai:{model}"

    def embed(self, texts):
        out = []
        for i in range(0, len(texts), self.BATCH):
            out.extend(self._batch(texts[i : i + self.BATCH]))
        return out

    def _batch(self, batch):
        payload = {"model": self.model, "input": [t[:8000] for t in batch]}
        if self.model.startswith("text-embedding-3"):
            payload["dimensions"] = EMBEDDING_DIMENSIONS
        headers = {"Authorization": f"Bearer {self.api_key}"}
        for attempt in range(3):
            try:
                resp = requests.post(self.URL, json=payload, headers=headers, timeout=60)
            except requests.RequestException as exc:
                logger.warning("OpenAI embeddings request failed: %s", type(exc).__name__)
                time.sleep(2**attempt)
                continue
            if resp.status_code == 200:
                data = sorted(resp.json()["data"], key=lambda d: d["index"])
                vectors = [d["embedding"] for d in data]
                if len(vectors) != len(batch) or any(len(v) != EMBEDDING_DIMENSIONS for v in vectors):
                    raise ProviderError("The embedding model returned unexpected vector sizes.")
                return vectors
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(2**attempt)
                continue
            try:
                detail = resp.json()["error"]["message"][:200]
            except Exception:  # noqa: BLE001
                detail = "request rejected"
            raise ProviderError(f"OpenAI embeddings error ({resp.status_code}): {detail}")
        raise ProviderError("The embedding service is unavailable right now. Try re-syncing later.")


# --------------------------------------------------------------------------- selection
def get_embedding_provider() -> EmbeddingProvider:
    choice = (settings.EMBEDDING_PROVIDER or "auto").lower()
    key = settings.AI_PROVIDERS["openai"]["api_key"]
    if choice == "auto":
        choice = "openai" if key else "local"
    if choice == "local":
        return LocalHashEmbeddings()
    if choice == "openai":
        if not key:
            raise ProviderError("OPENAI_API_KEY is not set on the server.")
        return OpenAIEmbeddings(key, settings.EMBEDDING_MODEL)
    raise ProviderError(f"Unknown embedding provider '{choice}'.")
