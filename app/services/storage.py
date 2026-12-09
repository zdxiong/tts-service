"""音频库存储与索引管理。"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import soundfile as sf

from app.config import AUDIO_DIR
from app.core.text import extract_title

AUDIO_DIR = Path(AUDIO_DIR)
INDEX_PATH = AUDIO_DIR / "index.json"

_lock = threading.RLock()
_LEGACY_AUTO_NAME = re.compile(r"^音频 [0-9a-fA-F]{8}$")


def _ensure_unlocked() -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    if not INDEX_PATH.exists():
        _save_unlocked([])


def _load_unlocked() -> list[dict[str, Any]]:
    _ensure_unlocked()
    try:
        with INDEX_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"音频索引损坏: {INDEX_PATH}") from exc
    if not isinstance(data, list):
        raise RuntimeError(f"音频索引格式错误: {INDEX_PATH}")
    return data


def _save_unlocked(records: list[dict[str, Any]]) -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = INDEX_PATH.with_name(f".{INDEX_PATH.name}.{uuid.uuid4().hex}.tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(records, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temp_path, INDEX_PATH)


def _find_unlocked(record_id: str) -> dict[str, Any] | None:
    return next((record for record in _load_unlocked() if record["id"] == record_id), None)


def save_wav(wav: Any, sample_rate: int) -> tuple[str, float]:
    """保存 WAV 文件，返回 (文件名, 时长秒)。"""
    record_id = uuid.uuid4().hex
    filename = f"{record_id}.wav"
    path = AUDIO_DIR / filename
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    try:
        sf.write(path, wav, sample_rate)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    duration = round(len(wav) / sample_rate, 3)
    return filename, duration


def add_record(filename: str, duration: float, meta: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        records = _load_unlocked()
        record_id = Path(filename).stem
        text = str(meta.get("text") or "")
        explicit_name = str(meta.get("name") or "").strip()
        auto_name = extract_title(text)
        record = {
            "id": record_id,
            "name": explicit_name or auto_name or f"音频 {record_id[:8]}",
            "mode": meta.get("mode", "custom"),
            "text": text,
            "speaker": meta.get("speaker", ""),
            "language": meta.get("language", "Auto"),
            "model": meta.get("model", "VoxCPM2"),
            "instruct": meta.get("instruct", ""),
            "duration": duration,
            "size": (AUDIO_DIR / filename).stat().st_size,
            "filename": filename,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        records.append(record)
        _save_unlocked(records)
        return record


def backfill_auto_titles() -> int:
    """把旧版本生成的“音频 + ID”默认名称回填为台词首句标题。"""
    changed = 0
    with _lock:
        records = _load_unlocked()
        for record in records:
            name = str(record.get("name") or "").strip()
            if not _LEGACY_AUTO_NAME.fullmatch(name):
                continue
            title = extract_title(str(record.get("text") or ""))
            if title:
                record["name"] = title
                changed += 1
        if changed:
            _save_unlocked(records)
    return changed


def list_records(
    query: str = "", mode: str = "", page: int = 1, page_size: int = 12
) -> dict[str, Any]:
    with _lock:
        records = _load_unlocked()

    normalized_query = (query or "").strip().lower()
    filtered: list[dict[str, Any]] = []
    for record in records:
        if mode and record.get("mode") != mode:
            continue
        haystack = " ".join(
            str(record.get(key, ""))
            for key in ("name", "text", "speaker", "instruct")
        ).lower()
        if normalized_query and normalized_query not in haystack:
            continue
        filtered.append(record)

    filtered.sort(key=lambda record: record.get("created_at", ""), reverse=True)
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    start = (page - 1) * page_size
    return {
        "total": len(filtered),
        "page": page,
        "page_size": page_size,
        "items": filtered[start : start + page_size],
    }


def get_record(record_id: str) -> dict[str, Any] | None:
    with _lock:
        return _find_unlocked(record_id)


def wav_path(record_id: str) -> Path | None:
    record = get_record(record_id)
    if not record:
        return None
    path = AUDIO_DIR / record["filename"]
    return path if path.is_file() else None


def rename(record_id: str, name: str) -> dict[str, Any] | None:
    with _lock:
        records = _load_unlocked()
        for record in records:
            if record["id"] == record_id:
                record["name"] = name
                _save_unlocked(records)
                return record
    return None


def delete(record_id: str) -> bool:
    with _lock:
        records = _load_unlocked()
        target = next((record for record in records if record["id"] == record_id), None)
        if not target:
            return False
        (AUDIO_DIR / target["filename"]).unlink(missing_ok=True)
        _save_unlocked([record for record in records if record["id"] != record_id])
        return True


def delete_batch(ids: list[str]) -> int:
    selected = set(ids)
    if not selected:
        return 0
    with _lock:
        records = _load_unlocked()
        targets = [record for record in records if record["id"] in selected]
        for record in targets:
            (AUDIO_DIR / record["filename"]).unlink(missing_ok=True)
        if targets:
            _save_unlocked(
                [record for record in records if record["id"] not in selected]
            )
        return len(targets)
