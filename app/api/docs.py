"""项目接口文档的只读查询接口。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from app.config import APP_NAME, PROJECT_ROOT

router = APIRouter(prefix="/api", tags=["docs"])

DOCS_PATH = (PROJECT_ROOT / "docs" / "API.md").resolve()


def _read_docs() -> tuple[str, str]:
    try:
        markdown = DOCS_PATH.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise HTTPException(status_code=503, detail="接口文档暂时不可用") from exc
    title = next(
        (
            line.removeprefix("#").strip()
            for line in markdown.splitlines()
            if line.startswith("# ")
        ),
        f"{APP_NAME} 接口文档",
    )
    return title, markdown


@router.get("/docs")
def get_docs() -> dict:
    title, markdown = _read_docs()
    stat = DOCS_PATH.stat()
    return {
        "title": title,
        "markdown": markdown,
        "updated_at": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(
            timespec="seconds"
        ),
        "size": stat.st_size,
        "line_count": len(markdown.splitlines()),
        "raw_url": "/api/docs/raw",
        "swagger_url": "/docs",
    }


@router.get("/docs/raw")
def download_docs() -> Response:
    """下载 Markdown 源文件，避免页面复制出第二份文档。"""
    _, markdown = _read_docs()
    return Response(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                'attachment; filename="shengjian-API.md"; '
                f"filename*=UTF-8''{quote('声笺-API.md')}"
            ),
            "Cache-Control": "no-cache",
        },
    )
