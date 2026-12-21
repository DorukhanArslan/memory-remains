from __future__ import annotations

from urllib.parse import urlsplit

import httpx


class InvalidEmbeddingResponseError(ValueError):
    """An invalid batch cannot be recovered by retrying smaller requests."""

    code = "INVALID_EMBEDDING_RESPONSE"


def _embedding_url(base_url: str, suffix: str = "") -> str:
    # Preserve the raw query, including repeated keys, empty values and trailing slashes.
    route = base_url.strip().partition("#")[0]
    path, separator, query = route.partition("?")
    return f"{path.rstrip('/')}{suffix}{separator}{query}"


def _ordered_vectors(payload: object, count: int, dimensions: int | None) -> list[list[float]]:
    from memory_remains.index.embedding_cache import MALFORMED_VECTOR_RESPONSE, _finite_number

    def invalid(reason: str) -> InvalidEmbeddingResponseError:
        # Never include response values, model names, endpoints or input text.
        return InvalidEmbeddingResponseError(f"openai embeddings failed: {reason}")

    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise invalid("missing data array")
    if len(rows) != count:
        if not rows:
            raise invalid(f"empty data array; expected {count} vectors")
        raise invalid(f"expected {count} vectors, got {len(rows)}")
    vectors: list[list[float]] = [[] for _ in rows]
    indexed = None
    for position, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("embedding"), list):
            raise invalid(f"missing embedding array at position {position}")
        if not row["embedding"]:
            raise invalid(f"empty embedding at position {position}")
        uses_index = "index" in row
        if indexed is not None and indexed != uses_index:
            missing = 0 if uses_index else position
            raise invalid(f"missing index at position {missing} (mixed indexed and positional entries)")
        indexed = uses_index
        for offset, value in enumerate(row["embedding"]):
            if not _finite_number(value):
                kind = "non-finite" if type(value) in (int, float) else "non-numeric"
                raise invalid(f"{kind} coordinate at position {position}, coordinate {offset}")
        index = row.get("index", position)
        # Match Number.isInteger for JSON numbers such as 1.0 and exclude Python booleans.
        if isinstance(index, float) and index.is_integer():
            index = int(index)
        if type(index) is not int or not 0 <= index < count:
            raise invalid(f"invalid index at position {position}; expected an integer in [0, {count - 1}]")
        if vectors[index]:
            raise invalid(f"duplicate index {index} at position {position}")
        vectors[index] = row["embedding"]
    # Every entry already has nonempty, finite coordinates. Check the batch
    # width in request order without traversing all coordinates a second time.
    if dimensions is None and vectors:
        dimensions = len(vectors[0])
    if any(len(vector) != dimensions for vector in vectors):
        raise InvalidEmbeddingResponseError(MALFORMED_VECTOR_RESPONSE)
    return vectors


class OpenAICompatibleEmbeddingProvider:
    """Use the provider's native vector size or request a fixed output dimension."""

    provider_id = "openai-compatible"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 30.0,
        max_input_tokens: int | float | None = None,
        output_dimensions: int | None = None,
        max_inputs_per_request: int | None = None,
    ):
        if not api_key:
            raise ValueError("api_key is required for OpenAI-compatible embeddings")
        if output_dimensions is not None and (type(output_dimensions) is not int or output_dimensions < 1):
            raise ValueError("output_dimensions must be a positive integer")
        if max_inputs_per_request is not None and (
            type(max_inputs_per_request) is not int or not 0 < max_inputs_per_request < 2**53
        ):
            raise ValueError("max_inputs_per_request must be a positive safe integer")
        self.output_dimensions = output_dimensions
        self.api_key = api_key
        self.model = model
        self.base_url = _embedding_url(base_url)
        self.timeout = timeout
        self.max_input_tokens = max_input_tokens
        native = (urlsplit(self.base_url).hostname or "").rstrip(".") == "api.openai.com"
        self.max_inputs_per_request = max_inputs_per_request or (2048 if native else None)

    def cache_key_data(self) -> dict[str, str | int]:
        # Hashed into the index identity's providerKey, so an index built for
        # another endpoint pauses search (OpenClaw openai memory-embedding-adapter
        # cacheKeyData; the API key is never part of it).
        identity: dict[str, str | int] = {"provider": self.provider_id, "baseUrl": self.base_url, "model": self.model}
        # Old index rows and cache hits cannot prove which input owned a vector.
        # Rebuild this adapter's space once, leaving other providers intact.
        identity["responseOrderVersion"] = 1
        if "?" in self.base_url:
            # Older clients appended /embeddings to the query, potentially routing
            # the same configured URL to a different model or tenant.
            identity["queryRoutingVersion"] = 1
        if self.output_dimensions is not None:
            identity["outputDimensionality"] = self.output_dimensions
        return identity

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        if not inputs:
            return []
        body = {"model": self.model, "input": inputs}
        if self.output_dimensions is not None:
            body["dimensions"] = self.output_dimensions
        response = httpx.post(
            _embedding_url(self.base_url, "/embeddings"),
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=body,
            timeout=self.timeout,
        )
        response.raise_for_status()
        try:
            payload = response.json()
        except (ValueError, RecursionError):
            raise InvalidEmbeddingResponseError("Malformed embedding JSON response") from None
        return _ordered_vectors(payload, len(inputs), self.output_dimensions)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)
