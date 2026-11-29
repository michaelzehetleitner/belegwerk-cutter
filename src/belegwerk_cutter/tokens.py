"""Deterministic token counting with the Contract C encoding."""

from __future__ import annotations

import tiktoken

ENCODING_NAME = "cl100k_base"


def encode_tokens(text: str) -> tuple[int, ...]:
    """Return immutable ``cl100k_base`` token identifiers for *text*."""

    encoding = tiktoken.get_encoding(ENCODING_NAME)
    return tuple(encoding.encode_ordinary(text))


def count_tokens(text: str) -> int:
    """Count ``cl100k_base`` tokens in *text*."""

    encoding = tiktoken.get_encoding(ENCODING_NAME)
    return len(encoding.encode_ordinary(text))


def token_start_offsets(text: str) -> tuple[int, ...]:
    """Return the Unicode-code-point start offset of every token in *text*."""

    token_ids = encode_tokens(text)
    if not token_ids:
        return ()
    encoding = tiktoken.get_encoding(ENCODING_NAME)
    _, offsets = encoding.decode_with_offsets(list(token_ids))
    return tuple(offsets)


def capped_prefix_end(text: str, start: int, end: int, max_tokens: int) -> int:
    """Return an absolute token boundary at or below the token cap.

    The boundary may lie inside a word.  Callers that require a linguistic
    boundary should select a sentence or word end no later than this offset.
    """

    if not 0 <= start <= end <= len(text):
        raise ValueError("range must lie within text")
    if max_tokens < 1:
        raise ValueError("max_tokens must be positive")

    segment = text[start:end]
    encoding = tiktoken.get_encoding(ENCODING_NAME)
    token_ids = encoding.encode_ordinary(segment)
    if len(token_ids) <= max_tokens:
        return end

    _, offsets = encoding.decode_with_offsets(token_ids)
    return start + offsets[max_tokens]
