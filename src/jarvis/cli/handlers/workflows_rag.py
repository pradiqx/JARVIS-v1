"""Proactive workflows and local RAG knowledge-base CLI handlers."""

from __future__ import annotations

import argparse

from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase


class WorkflowsRagHandlersMixin(DispatcherMixinBase):
    """Handles `workflows` and `rag` command groups."""

    async def _cmd_workflows(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "templates", "history"}:
            res = await self._client.get_workflows()
            if act == "templates":
                tpls = list(res.get("templates") or [])
                self._emit(
                    ns,
                    {"templates": tpls},
                    lambda _d: render_table(
                        ["ID", "Category", "Name", "Description"],
                        [
                            [t.get("id"), t.get("category"), t.get("name"), t.get("description")]
                            for t in tpls
                        ],
                        title="WORKFLOW TEMPLATES",
                    ),
                )
            elif act == "history":
                runs = list(res.get("runs") or [])
                wf_id = str(getattr(ns, "workflow_id", "") or "").strip()
                if wf_id:
                    runs = [r for r in runs if r.get("workflow_id") == wf_id]
                self._emit(
                    ns,
                    {"runs": runs},
                    lambda _d: render_table(
                        ["Run ID", "Workflow", "Trigger", "Status", "Summary"],
                        [
                            [
                                r.get("run_id"),
                                r.get("workflow_id"),
                                r.get("trigger_source"),
                                r.get("status"),
                                r.get("summary"),
                            ]
                            for r in runs
                        ],
                        title="WORKFLOW RUN HISTORY",
                    ),
                )
            else:
                wfs = list(res.get("workflows") or [])
                self._emit(
                    ns,
                    {"workflows": wfs},
                    lambda _d: render_table(
                        ["ID", "Enabled", "Next Run", "Last", "Trigger", "Name"],
                        [
                            [
                                w.get("id"),
                                w.get("enabled"),
                                w.get("next_run_local"),
                                w.get("last_status"),
                                w.get("trigger_summary"),
                                w.get("name"),
                            ]
                            for w in wfs
                        ],
                        title="CONFIGURED WORKFLOWS",
                    ),
                )
            return
        if act == "install":
            res = await self._client.save_workflow({"template_id": ns.template_id, "enabled": True})
        elif act in {"enable", "disable"}:
            res = await self._client.workflow_action(
                ns.workflow_id, "toggle", enabled=act == "enable"
            )
        elif act == "unattended":
            res = await self._client.workflow_action(
                ns.workflow_id, "unattended", allow_unattended=ns.state in {"on", "true"}
            )
        elif act == "remove":
            res = await self._client.workflow_action(ns.workflow_id, "delete")
        else:
            res = await self._client.workflow_action(ns.workflow_id, "run")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"WORKFLOW {act.upper()}"))

    async def _cmd_rag(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_rag()
            docs = list(res.get("documents") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Filename", "Chunks", "Status", "Path"],
                    [
                        [
                            d.get("id"),
                            d.get("filename"),
                            d.get("chunk_count"),
                            d.get("status"),
                            d.get("source_path"),
                        ]
                        for d in docs
                    ],
                    title=f"RAG DOCUMENTS (auto_inject={res.get('auto_inject')})",
                ),
            )
            return
        if act == "index":
            res = await self._client.rag_action(
                "index", path=ns.path, recursive=not ns.no_recursive
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG INDEXED"))
            return
        if act == "reindex":
            res = await self._client.rag_action("reindex")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG REINDEXED"))
            return
        if act in {"search", "query"}:
            res = await self._client.rag_action("search", query=" ".join(ns.query))
            matches = list(res.get("matches") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Score", "Citation", "Section", "Text"],
                    [
                        [
                            round(float(m.get("score", 0.0)), 4),
                            m.get("citation"),
                            m.get("section"),
                            m.get("text"),
                        ]
                        for m in matches
                    ],
                    title="RAG SEARCH MATCHES",
                ),
            )
            return
        if act == "auto-inject":
            res = await self._client.rag_action("auto_inject", enabled=ns.state == "on")
            self._emit(ns, res, lambda d: f"RAG auto_inject={d.get('auto_inject')}")
            return
        res = await self._client.delete_rag_doc(ns.doc_id)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG DOCUMENT DELETED"))
