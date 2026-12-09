"""项目源码树与只读文件预览接口。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, Query

from app.config import APP_NAME, PROJECT_ROOT

router = APIRouter(prefix="/api/project", tags=["project"])

# 只展示项目源码和文档。模型、用户音频和运行时缓存只保留目录节点。
EXCLUDED_DIRECTORIES: dict[str, str] = {
    ".git": "版本库元数据",
    ".mypy_cache": "工具缓存",
    ".pytest_cache": "测试缓存",
    ".ruff_cache": "工具缓存",
    ".venv": "Python 虚拟环境",
    "__pycache__": "Python 字节码缓存",
    "audio_library": "用户音频数据",
    "models": "本地模型文件",
    "node_modules": "前端依赖目录",
    "outputs": "命令与测试输出",
    "venv": "Python 虚拟环境",
    "voice_anchors": "用户声音锚点",
}

TEXT_EXTENSIONS = frozenset(
    {
        ".css",
        ".csv",
        ".env.example",
        ".gitattributes",
        ".gitignore",
        ".html",
        ".ini",
        ".js",
        ".json",
        ".md",
        ".mjs",
        ".py",
        ".service",
        ".sh",
        ".svg",
        ".toml",
        ".ts",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }
)
TEXT_FILENAMES = frozenset(
    {
        ".dockerignore",
        ".gitattributes",
        ".gitignore",
        "dockerfile",
        "license",
        "makefile",
    }
)
SENSITIVE_PREFIXES = (".env", "id_rsa", "id_ed25519")
LANGUAGE_LABELS = {
    ".css": "CSS",
    ".csv": "CSV",
    ".html": "HTML",
    ".ini": "INI",
    ".js": "JavaScript",
    ".json": "JSON",
    ".md": "Markdown",
    ".mjs": "JavaScript",
    ".py": "Python",
    ".service": "systemd",
    ".sh": "Shell",
    ".svg": "SVG",
    ".toml": "TOML",
    ".ts": "TypeScript",
    ".txt": "Text",
    ".xml": "XML",
    ".yaml": "YAML",
    ".yml": "YAML",
}

MAX_PREVIEW_BYTES = 512 * 1024
MAX_TREE_NODES = 2500


class _TreeState:
    def __init__(self) -> None:
        self.file_count = 0
        self.directory_count = 0
        self.node_count = 0
        self.truncated = False


def _is_previewable(path: Path) -> bool:
    name = path.name.casefold()
    return name in TEXT_FILENAMES or path.suffix.casefold() in TEXT_EXTENSIONS


def _is_sensitive(name: str) -> bool:
    normalized = name.casefold()
    return any(normalized.startswith(prefix) for prefix in SENSITIVE_PREFIXES)


def _is_excluded_path(parts: tuple[str, ...]) -> str | None:
    for part in parts[:-1]:
        reason = EXCLUDED_DIRECTORIES.get(part)
        if reason:
            return reason
    if parts and _is_sensitive(parts[-1]):
        return "敏感配置文件"
    if parts and parts[0] in EXCLUDED_DIRECTORIES:
        return EXCLUDED_DIRECTORIES[parts[0]]
    return None


def _relative_text(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def _build_directory(path: Path, parts: tuple[str, ...], state: _TreeState) -> list[dict]:
    children: list[dict] = []
    try:
        entries = sorted(
            path.iterdir(),
            key=lambda item: (not item.is_dir(), item.name.casefold()),
        )
    except OSError:
        return children

    for entry in entries:
        if state.node_count >= MAX_TREE_NODES:
            state.truncated = True
            break
        if entry.is_symlink():
            continue
        name = entry.name
        child_parts = parts + (name,)
        relative = "/".join(child_parts)

        if entry.is_dir():
            state.node_count += 1
            state.directory_count += 1
            reason = EXCLUDED_DIRECTORIES.get(name)
            node: dict = {
                "type": "directory",
                "name": name,
                "path": relative,
                "excluded": bool(reason),
            }
            if reason:
                node["reason"] = reason
            else:
                node["children"] = _build_directory(entry, child_parts, state)
            children.append(node)
            continue

        if _is_sensitive(name):
            continue

        state.node_count += 1
        state.file_count += 1
        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        children.append(
            {
                "type": "file",
                "name": name,
                "path": relative,
                "size": size,
                "previewable": _is_previewable(entry),
            }
        )
    return children


def _parse_relative_path(raw_path: str) -> tuple[str, ...]:
    normalized = raw_path.strip().replace("\\", "/")
    if not normalized or normalized.startswith("/"):
        raise HTTPException(status_code=400, detail="文件路径无效")
    path = PurePosixPath(normalized)
    parts = tuple(path.parts)
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise HTTPException(status_code=400, detail="文件路径不能离开项目目录")
    return parts


@router.get("/tree")
def get_project_tree() -> dict:
    state = _TreeState()
    children = _build_directory(PROJECT_ROOT, (), state)
    return {
        "project": {
            "name": APP_NAME,
            "root": APP_NAME,
            "read_only": True,
        },
        "tree": {
            "type": "directory",
            "name": APP_NAME,
            "path": "",
            "children": children,
        },
        "file_count": state.file_count,
        "directory_count": state.directory_count,
        "truncated": state.truncated,
        "excluded_directories": EXCLUDED_DIRECTORIES,
    }


@router.get("/file")
def get_project_file(
    path: str = Query(..., min_length=1, max_length=500),
) -> dict:
    parts = _parse_relative_path(path)
    excluded_reason = _is_excluded_path(parts)
    if excluded_reason:
        raise HTTPException(status_code=403, detail=f"该路径不可预览：{excluded_reason}")

    target = (PROJECT_ROOT.joinpath(*parts)).resolve()
    try:
        target.relative_to(PROJECT_ROOT)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="文件路径不能离开项目目录") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    if not _is_previewable(target):
        raise HTTPException(status_code=415, detail="该文件不是可预览的文本文件")

    stat = target.stat()
    raw = target.read_bytes()[:MAX_PREVIEW_BYTES]
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=415, detail="文件不是 UTF-8 文本") from exc

    relative = _relative_text(target)
    return {
        "path": relative,
        "name": target.name,
        "language": LANGUAGE_LABELS.get(target.suffix.casefold(), "Text"),
        "size": stat.st_size,
        "updated_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(
            timespec="seconds"
        ),
        "line_count": len(content.splitlines()),
        "truncated": stat.st_size > MAX_PREVIEW_BYTES,
        "content": content,
    }
