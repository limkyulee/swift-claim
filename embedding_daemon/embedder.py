from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Iterable


class OllamaEmbedder:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        dimension: int = 1024,
        retries: int = 3,
        backoff_seconds: float = 1.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimension = dimension
        self.retries = retries
        self.backoff_seconds = backoff_seconds

    def embed(self, text: str) -> list[float]:
        payload = {"model": self.model, "prompt": text}
        last_error: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                vector = self._post_embedding(payload)
                if len(vector) != self.dimension:
                    raise ValueError(
                        f"embedding dimension mismatch: expected {self.dimension}, got {len(vector)}"
                    )
                return vector
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                last_error = exc
                if attempt == self.retries:
                    break
                time.sleep(self.backoff_seconds * attempt)
        raise RuntimeError(f"Ollama embedding failed after {self.retries} attempts") from last_error

    def embed_many(self, texts: Iterable[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]

    def _post_embedding(self, payload: dict[str, str]) -> list[float]:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/api/embeddings",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
        embedding = body.get("embedding")
        if not isinstance(embedding, list):
            raise ValueError("Ollama response does not contain embedding list")
        return [float(value) for value in embedding]
