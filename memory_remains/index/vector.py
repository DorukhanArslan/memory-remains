from __future__ import annotations

from collections.abc import Callable, Sequence
import json
import math
import struct

import quickjs


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Native cosine over the shared prefix; absent dimensions do not enter either norm."""
    if not a or not b:
        return 0.0

    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for av, bv in zip(a, b):
        # SQLite's native vector codec and JavaScript arithmetic use binary64.
        # A null coordinate follows the native helper's nullish-zero fallback.
        av = 0.0 if av is None else float(av)
        bv = 0.0 if bv is None else float(bv)
        dot += av * bv
        norm_a += av * av
        norm_b += bv * bv

    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


# Read and score each stored row in one engine call. The per-query closure
# owns its coordinates and runs on the search worker that created it.
_INDEXED_COSINE = """(queryHex, strictDimensions) => {
    const invalidScore = strictDimensions ? null : 0;
    function binary64(hex) {
        const view = new DataView(Uint8Array.fromHex(hex).buffer);
        return Array.from({length: view.byteLength / 8}, (_, i) => view.getFloat64(i * 8, true));
    }
    const f32 = Math.fround;
    const query = Float32Array.from(binary64(queryHex));
    let sum = 0;
    for (const x of query) sum = f32(sum + f32(x * x));
    const queryNorm = Math.sqrt(sum);

    return (wire, binary) => {
        let doc;
        if (binary) {
            doc = binary64(wire);
        } else {
            try { doc = JSON.parse(wire); }
            catch (error) { if (error instanceof SyntaxError) return invalidScore; throw error; }
            if (!Array.isArray(doc)) return invalidScore;
        }
        if (doc.length !== query.length) return null;
        let dot = 0, squared = 0;
        for (let i = 0; i < doc.length; i++) {
            if (!Number.isFinite(doc[i])) return invalidScore;
            const x = f32(doc[i]);
            dot = f32(dot + f32(query[i] * x));
            squared = f32(squared + f32(x * x));
        }
        // sqlite-vec has no cosine distance for a zero norm. A small nonzero
        // vector can also reach this branch through float32 underflow.
        if (squared === 0 || queryNorm === 0) return NaN;
        return 1 - f32(1 - dot / (queryNorm * Math.sqrt(squared)));
    };
}"""


def sqlite_vec_scorer(
    query: Sequence[float], *, strict_dimensions: bool = False,
) -> Callable[[str | bytes], float]:
    """Keep finite sqlite-vec scores and retry undefined distances on the CPU."""
    coordinates = tuple(float(value) if value is not None else 0.0 for value in query)
    query_bytes = struct.pack(f"<{len(coordinates)}d", *coordinates)
    indexed_score = quickjs.Context().eval(_INDEXED_COSINE)(query_bytes.hex(), strict_dimensions)

    def score(raw: str | bytes) -> float:
        if isinstance(raw, str):
            result = indexed_score(raw, False)
        elif isinstance(raw, (bytes, bytearray, memoryview)) and len(raw) % 8 == 0:
            result = indexed_score(raw.hex(), True)
        else:
            return math.nan if strict_dimensions else 0.0
        if result is None and strict_dimensions:
            # Malformed or wrong-width rows cannot participate in a fixed-width scan.
            return math.nan
        if result is None or not math.isfinite(result):
            # Undeclared mixed widths and undefined float32 distances use the same
            # binary64 query snapshot. The candidate scan discards nonfinite scores.
            return cosine_similarity(coordinates, decode_memory_embedding(raw))
        return result

    return score


def decode_memory_embedding(raw: str | bytes | bytearray | memoryview) -> list[float]:
    """Read a derived vector without letting corrupt rows interrupt candidate search.

    Ordinary Python rows retain their private JSON encoding. Binary rows use the
    native persistent little-endian binary64 codec, including its invalid-length
    and non-finite rejection. Both representations produce the same logical array.
    """
    if isinstance(raw, (bytes, bytearray, memoryview)):
        encoded = bytes(raw)
        if len(encoded) % 8:
            return []
        values = [coordinate[0] for coordinate in struct.iter_unpack("<d", encoded)]
    elif isinstance(raw, str):
        try:
            values = json.loads(raw)
        except (ValueError, TypeError):
            return []
        if not isinstance(values, list):
            return []
    else:
        return []
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        return []
    try:
        vector = [float(value) for value in values]
    except (OverflowError, ValueError):
        return []
    return vector if all(math.isfinite(value) for value in vector) else []
