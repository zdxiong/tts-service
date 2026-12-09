"""纯文本切分逻辑，不依赖模型或 Web 框架，便于单独测试。"""
from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"(?<=[。！？；!?;\n])")
_CLAUSE_END = re.compile(r"(?<=[，,、])")
_TITLE_BREAK = re.compile(r"[。！？!?；;\n]+|(?<=[.!?])[”’\"']?\s+")
_TITLE_EDGE = re.compile(
    r"^[\s#*_~\-–—：:，,、。！？.!?；;\"'“”‘’《》〈〉「」『』【】\[\]（）()]+"
    r"|[\s#*_~\-–—：:，,、。！？.!?；;\"'“”‘’《》〈〉「」『』【】\[\]（）()]+$"
)


def _chunk_hard(text: str, max_len: int) -> list[str]:
    return [text[i : i + max_len] for i in range(0, len(text), max_len)]


def split_sentences(text: str, max_len: int = 50) -> list[str]:
    """把文本切成适合逐句推理的片段，并保留标点。"""
    if max_len < 1:
        raise ValueError("max_len must be positive")

    sentences: list[str] = []
    for raw_sentence in _SENTENCE_END.split(text or ""):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        if len(sentence) <= max_len:
            sentences.append(sentence)
            continue

        buffer = ""
        for clause in _CLAUSE_END.split(sentence):
            if not clause:
                continue
            if len(clause) > max_len:
                if buffer:
                    sentences.append(buffer)
                    buffer = ""
                sentences.extend(_chunk_hard(clause, max_len))
            elif len(buffer) + len(clause) <= max_len:
                buffer += clause
            else:
                if buffer:
                    sentences.append(buffer)
                buffer = clause
        if buffer:
            sentences.append(buffer)

    return sentences

def extract_title(text: str, max_len: int = 24) -> str:
    """从台词首句或首个短语提取适合作为音频名称的标题。"""
    if max_len < 1:
        raise ValueError("max_len must be positive")

    raw = (text or "").strip()
    if not raw:
        return ""

    candidate = _TITLE_BREAK.split(raw, maxsplit=1)[0]
    candidate = re.sub(r"\s+", " ", candidate).strip()
    candidate = _TITLE_EDGE.sub("", candidate).strip()
    if not candidate:
        normalized = re.sub(r"\s+", " ", raw)
        candidate = _TITLE_EDGE.sub("", normalized).strip()
    if not candidate:
        return ""

    if len(candidate) > max_len:
        candidate = candidate[: max_len - 1].rstrip(" \t，,、：:；;")
        candidate += "…"
    return candidate
