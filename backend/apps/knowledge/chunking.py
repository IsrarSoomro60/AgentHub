"""Split text into overlapping chunks that respect paragraph and sentence boundaries."""
import re

MAX_CHARS = 1000
OVERLAP_CHARS = 150
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _pieces(text, max_chars):
    """Yield units no longer than max_chars: whole lines, else sentences, else hard word-wrapped runs."""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if len(line) <= max_chars:
            yield line
            continue
        for sentence in SENTENCE_RE.split(line):
            if len(sentence) <= max_chars:
                yield sentence
                continue
            run = ""
            for word in sentence.split():
                if run and len(run) + 1 + len(word) > max_chars:
                    yield run
                    run = ""
                while len(word) > max_chars:  # a single enormous "word" (e.g. a base64 blob)
                    yield word[:max_chars]
                    word = word[max_chars:]
                run = f"{run} {word}".strip()
            if run:
                yield run


def _overlap_tail(chunk, overlap):
    if overlap <= 0 or len(chunk) <= overlap:
        return ""
    tail = chunk[-overlap:]
    cut = tail.find(" ")
    return tail[cut + 1 :] if cut != -1 else tail


def chunk_text(text: str, max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    chunks, current = [], ""
    for piece in _pieces(text, max_chars):
        candidate = f"{current}\n{piece}" if current else piece
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
        tail = _overlap_tail(current, overlap)
        current = f"{tail}\n{piece}" if tail and len(tail) + 1 + len(piece) <= max_chars else piece
    if current.strip():
        chunks.append(current)
    return chunks
