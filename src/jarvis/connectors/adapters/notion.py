"""Notion REST connector tools."""

from __future__ import annotations

from collections.abc import Callable

import httpx
from pydantic import BaseModel, Field

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.adapters._common import (
    _NOTION_VERSION,
    _SAFE_NOTION_ID_RE,
    _lookup_secret,
    resolve_http_factory,
    sanitize_untrusted_text,
)
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult


class NotionSearchArgs(BaseModel):
    query: str = Field(default="", max_length=300)
    page_size: int = Field(default=10, ge=1, le=50)


class NotionSearchTool(BaseTool):
    name = "conn_notion_search"
    description = (
        "Search Notion pages and databases accessible to your integration (`Tier 1 SAFE`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = NotionSearchArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: NotionSearchArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        try:
            async with self._http_factory() as client:
                resp = await client.post(
                    "https://api.notion.com/v1/search",
                    json={"query": args.query, "page_size": args.page_size},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            results = [
                {
                    "id": str(item.get("id", "")),
                    "object": str(item.get("object", "")),
                    "url": sanitize_untrusted_text(str(item.get("url", "")), max_len=300),
                }
                for item in (resp.json().get("results") or [])[: args.page_size]
            ]
            return ToolResult(success=True, data={"count": len(results), "results": results})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class NotionReadPageArgs(BaseModel):
    page_id: str = Field(..., description="Notion page or block UUID.")


class NotionReadPageTool(BaseTool):
    name = "conn_notion_read_page"
    description = "Read children text blocks from a Notion page (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = NotionReadPageArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: NotionReadPageArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        pid = args.page_id.strip()
        if not _SAFE_NOTION_ID_RE.match(pid):
            return ToolResult(success=False, error="Invalid Notion page_id format.")
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    f"https://api.notion.com/v1/blocks/{pid}/children",
                    params={"page_size": 50},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            lines: list[str] = []
            for blk in resp.json().get("results") or []:
                btype = str(blk.get("type", ""))
                bobj = blk.get(btype) or {}
                rich = bobj.get("rich_text") or []
                txt = "".join(str(r.get("plain_text", "")) for r in rich if isinstance(r, dict))
                if txt.strip():
                    lines.append(sanitize_untrusted_text(txt, max_len=1000))
            return ToolResult(success=True, data={"page_id": pid, "blocks": lines})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class NotionAppendBlockArgs(BaseModel):
    page_id: str = Field(..., description="Target Notion page UUID.")
    text: str = Field(..., min_length=1, max_length=2000)


class NotionAppendBlockTool(BaseTool):
    name = "conn_notion_append_block"
    description = "Append a paragraph block to a Notion page (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = NotionAppendBlockArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: NotionAppendBlockArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        pid = args.page_id.strip()
        if not _SAFE_NOTION_ID_RE.match(pid):
            return ToolResult(success=False, error="Invalid Notion page_id format.")
        payload = {
            "children": [
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"type": "text", "text": {"content": args.text}}]},
                }
            ]
        }
        try:
            async with self._http_factory() as client:
                resp = await client.patch(
                    f"https://api.notion.com/v1/blocks/{pid}/children",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            return ToolResult(success=True, data={"page_id": pid, "appended": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))
