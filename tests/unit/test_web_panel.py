"""Unit tests for JARVIS Unified Web Control Server auth, launcher, APIs & guardrails."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.web import (
    WebControlServer,
    is_allowed_origin,
    is_loopback_host,
    launch_control_panel_window,
)


def _make_manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SessionManager:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.port = 18765
    bus = EventBus()
    return SessionManager(
        settings=settings,
        event_bus=bus,
        engine=_LifecycleEngine(),
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=True,
    )


def test_loopback_host_origin_and_app_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert is_loopback_host("127.0.0.1:8765") is True
    assert is_loopback_host("localhost:8765") is True
    assert is_loopback_host("evil.example:8765") is False

    assert is_allowed_origin("http://127.0.0.1:8765") is True
    assert is_allowed_origin("http://localhost:3000") is True
    assert is_allowed_origin("https://attacker.evil") is False
    assert is_allowed_origin("file:///C:/test.html") is False

    fake_exe = tmp_path / "msedge.exe"
    fake_exe.write_bytes(b"mz")
    monkeypatch.setattr("jarvis.web.launcher.find_chromium_executable", lambda _pref: fake_exe)
    spawned: list[list[str]] = []
    msg = launch_control_panel_window(
        "http://127.0.0.1:8765/?token=abc",
        spawner=lambda cmd: spawned.append(cmd),
    )
    assert "msedge.exe" in msg
    assert spawned == [[str(fake_exe), "--app=http://127.0.0.1:8765/?token=abc"]]


def test_web_auth_cookie_exchange_origin_blocking_and_all_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    server = mgr.web_server
    assert isinstance(server, WebControlServer)

    with TestClient(server.app, base_url="http://127.0.0.1:8765") as client:
        # 1. Unauthenticated access rejected cleanly; non-loopback Host blocked with 403
        assert client.get("/").status_code == 401
        assert client.get("/api/state").status_code == 401
        assert client.get("/", headers={"Host": "attacker.example:8765"}).status_code == 403

        # 2. Cross-origin request blocked with 403 even with valid bearer token
        headers_ok = {"Authorization": f"Bearer {server.auth.launch_token}"}
        evil = client.get(
            "/api/state",
            headers={**headers_ok, "Origin": "https://malicious.example"},
        )
        assert evil.status_code == 403

        # 3. Tokenized GET / swaps ?token= into HttpOnly cookie + 302 -> serves full SPA HTML
        boot = client.get(f"/?token={server.auth.launch_token}", follow_redirects=False)
        assert boot.status_code == 302
        assert "jarvis_panel_session" in boot.cookies

        # Cookie alone authenticates subsequent requests cleanly (built Vite SPA + /assets/*)
        html_resp = client.get("/")
        assert html_resp.status_code == 200
        assert '<div id="root"></div>' in html_resp.text
        assert "J.A.R.V.I.S." in html_resp.text

        import re

        asset_urls = re.findall(r'(/assets/[^"\']+)', html_resp.text)
        assert asset_urls, f"Expected compiled Vite assets in index.html: {html_resp.text}"
        for asset_url in asset_urls:
            asset_resp = client.get(asset_url)
            assert asset_resp.status_code == 200, f"Asset missing: {asset_url}"

        # 4. State, Telemetry, Diagnostics, Logs
        state_data = client.get("/api/state").json()
        assert state_data["tools_count"] == 53
        assert "cpu_percent" in client.get("/api/telemetry").json()
        assert "python_version" in client.get("/api/diagnostics/env").json()
        assert "lines" in client.get("/api/logs").json()

        # 5. Productivity CRUD (Timer + Task)
        t_resp = client.post(
            "/api/productivity/alerts",
            json={"kind": "timer", "title": "Standup", "seconds": 120},
        )
        assert t_resp.status_code == 200
        aid = t_resp.json()["alert"]["id"]
        n_resp = client.post(
            "/api/productivity/notes",
            json={"kind": "task", "content": "Review Tamil voice notes"},
        )
        nid = n_resp.json()["item"]["id"]
        prod = client.get("/api/productivity").json()
        assert any(a["id"] == aid for a in prod["alerts"])
        assert any(n["id"] == nid for n in prod["notes_tasks"])
        assert client.patch(f"/api/productivity/notes/{nid}").json()["completed"] is True
        assert client.delete(f"/api/productivity/notes/{nid}").json()["deleted"] is True
        assert (
            client.post(f"/api/productivity/alerts/{aid}", json={"action": "cancel"}).json()[
                "updated"
            ]
            == 1
        )

        # 6. Memory Fact + Security PathGuard hot-reload & persistence in user_settings.yaml
        fact_resp = client.post(
            "/api/memory/fact",
            json={"category": "work", "key": "panel_mode", "value": "hybrid_web"},
        )
        assert fact_resp.status_code == 200
        fid = fact_resp.json()["fact"]["id"]
        mem_rows = client.get("/api/memory").json()["items"]
        assert any(r["title"] == "panel_mode" for r in mem_rows)
        assert client.delete(f"/api/memory/{fid}?kind=profile").json()["deleted_count"] == 1

        # Update PathGuard allowed_roots live & persist into gitignored user_settings.yaml
        extra_dir = (tmp_path / "custom_rag_root").resolve()
        extra_dir.mkdir()
        put_guard = client.put(
            "/api/security/guardrails",
            json={
                "allowed_roots": [str(tmp_path.resolve()), str(extra_dir)],
                "blocked_paths": list(mgr.settings.security.blocked_paths),
                "blocked_shell_patterns": ["format ", "diskpart"],
                "persist": True,
            },
        )
        assert put_guard.status_code == 200
        assert mgr.policy_engine.path_guard.check_path(extra_dir / "doc.txt").allowed is True
        reloaded = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
        assert str(extra_dir) in reloaded.security.allowed_roots
        assert "diskpart" in reloaded.security.blocked_shell_patterns

        # 7. Tools catalog + Workflows + Extensions + Settings + Onboarding endpoints
        tools_data = client.get("/api/tools").json()
        assert tools_data["count"] == 53
        assert "workflows" in client.get("/api/workflows").json()
        assert "plugins" in client.get("/api/plugins").json()
        assert "servers" in client.get("/api/mcp").json()
        assert "gallery" in client.get("/api/extensions/overview").json()
        assert "brain" in client.get("/api/settings").json()
        assert "checks" in client.get("/api/onboarding").json()
        assert "entries" in client.get("/api/audit").json()
        stats_data = client.get("/api/audit/stats").json()
        assert len(stats_data["daily_14d"]) == 14
        assert len(stats_data["hourly_24h"]) == 24
        assert isinstance(stats_data["top_tools"], list)
        assert state_data["theme"] == "ember"
        assert state_data["developer_mode"] is False
        assert state_data["safety_preset"] == "autonomous"
        assert state_data["persona_register"] == "direct"
        assert state_data["gemini_safety_mode"] == "off"
        assert "hotkey" in state_data

        # 8. HUD theme migration (legacy aliases -> cyan), 4-palette & safety_preset persistence
        for legacy_theme in ("obsidian", "onyx_slate", "arc_cyan", "daylight"):
            assert (
                client.patch("/api/settings", json={"web": {"theme": legacy_theme}}).status_code
                == 200
            )
            assert client.get("/api/state").json()["theme"] == "cyan"

        theme_patch = client.patch(
            "/api/settings",
            json={
                "web": {
                    "theme": "ember",
                    "reduced_motion": True,
                    "sidebar_collapsed": True,
                    "developer_mode": True,
                    "safety_preset": "strict",
                }
            },
        )
        assert theme_patch.status_code == 200
        reloaded_web = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
        assert reloaded_web.web.theme == "ember"
        assert reloaded_web.web.reduced_motion is True
        assert reloaded_web.web.sidebar_collapsed is True
        assert reloaded_web.web.developer_mode is True
        assert reloaded_web.web.safety_preset == "strict"
        assert mgr.policy_engine.get_preset_tier_override("open_app") == "confirm"
        assert client.get("/api/state").json()["theme"] == "ember"

        # Autonomous preset speeds up routine/Tier-2 tools while guarding destructive ones
        assert (
            client.patch(
                "/api/settings",
                json={
                    "brain": {
                        "persona_register": "direct",
                        "gemini_safety_mode": "relaxed",
                        "custom_instructions": "Be terse and direct.",
                    },
                    "web": {"safety_preset": "autonomous"},
                },
            ).status_code
            == 200
        )
        assert mgr.policy_engine.get_preset_tier_override("open_app") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("write_text_file") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("run_powershell") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("browser_navigate") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("set_screen_vision") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("delete_file") is None
        assert mgr.policy_engine.get_preset_tier_override("delete_to_recycle_bin") is None
        assert mgr.policy_engine.get_preset_tier_override("power_control") is None
        assert mgr.settings.brain.gemini_safety_mode == "relaxed"
        assert mgr.settings.brain.custom_instructions == "Be terse and direct."

        # Manual override persists across preset switch to balanced
        assert (
            client.post(
                "/api/security/tool-tier", json={"tool_name": "delete_file", "tier": "safe"}
            ).status_code
            == 200
        )
        assert (
            client.patch("/api/settings", json={"web": {"safety_preset": "balanced"}}).status_code
            == 200
        )
        assert mgr.policy_engine.get_preset_tier_overrides() == {}
        assert mgr.policy_engine.get_tool_tier_override("delete_file") == "safe"
        assert (
            client.post("/api/security/tool-tier", json={"reset_all": True}).status_code == 200
        )
        assert mgr.policy_engine.get_tool_tier_overrides() == {}

        # Invalid theme is safely ignored without corrupting persisted theme
        client.patch("/api/settings", json={"web": {"theme": "invalid_theme"}})
        assert client.get("/api/state").json()["theme"] == "ember"

        # 9. /api/pc/* hardware, media, window focus & browser deck endpoints (mocked OS calls)
        from jarvis.tools.builtin.apps_launcher import RunningWindow, WindowsAppLauncherBackend
        from jarvis.tools.builtin.desktop_bridges import MediaSessionStatus, WindowsMediaBackend
        from jarvis.tools.builtin.system_control import WindowsSystemBackend

        monkeypatch.setattr(WindowsSystemBackend, "get_volume", lambda _self: (42, False))
        monkeypatch.setattr(
            WindowsSystemBackend, "set_volume", lambda _self, level: (int(level), False)
        )
        monkeypatch.setattr(
            WindowsSystemBackend, "set_mute", lambda _self, muted: (42, bool(muted))
        )
        monkeypatch.setattr(WindowsSystemBackend, "get_brightness", lambda _self: 75)
        monkeypatch.setattr(WindowsSystemBackend, "set_brightness", lambda _self, level: int(level))
        monkeypatch.setattr(
            WindowsMediaBackend,
            "get_status",
            lambda _self: MediaSessionStatus(
                has_session=True,
                app_id="Spotify.exe",
                title="Tamil Melody",
                artist="AR Rahman",
                playback_status="Playing",
            ),
        )
        monkeypatch.setattr(
            WindowsMediaBackend, "transport", lambda _self, action: f"Media {action} OK"
        )
        monkeypatch.setattr(
            WindowsAppLauncherBackend,
            "list_running_windows",
            lambda _self: [
                RunningWindow(
                    pid=1234, process_name="notepad.exe", title="Notes - Notepad", hwnd=999
                )
            ],
        )
        monkeypatch.setattr(
            WindowsAppLauncherBackend, "focus_window", lambda _self, hwnd: hwnd == 999
        )

        pc_status = client.get("/api/pc/status")
        assert pc_status.status_code == 200
        pc_json = pc_status.json()
        assert pc_json["volume"]["level"] == 42
        assert pc_json["brightness"]["level"] == 75
        assert pc_json["media"]["title"] == "Tamil Melody"
        assert pc_json["windows"][0]["process_name"] == "notepad.exe"

        assert client.post("/api/pc/volume", json={"level": 60, "muted": False}).status_code == 200
        assert client.post("/api/pc/brightness", json={"level": 90}).status_code == 200
        assert client.post("/api/pc/media", json={"action": "play"}).status_code == 200
        assert client.post("/api/pc/windows/focus", json={"hwnd": 999}).status_code == 200

        # End audio & unified reversible privacy_mode action
        end_audio = client.post("/api/session/action", json={"action": "end_audio"})
        assert end_audio.status_code == 200
        priv_on = client.post(
            "/api/session/action", json={"action": "privacy_mode", "enabled": True}
        )
        assert priv_on.status_code == 200
        assert priv_on.json()["muted"] is True
        assert priv_on.json()["incognito"] is True
        priv_off = client.post(
            "/api/session/action", json={"action": "privacy_mode", "enabled": False}
        )
        assert priv_off.status_code == 200
        assert priv_off.json()["muted"] is False
        assert priv_off.json()["incognito"] is False


def test_pc_apps_files_clipboard_and_reconnect_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.tools.builtin.apps_launcher import WindowsAppLauncherBackend
    from jarvis.tools.builtin.files_clipboard import WindowsClipboardBackend

    mgr = _make_manager(tmp_path, monkeypatch)
    server = mgr.web_server
    assert isinstance(server, WebControlServer)

    launched: list[str] = []
    monkeypatch.setattr(
        WindowsAppLauncherBackend,
        "_scan_start_menu",
        lambda _self: {
            "notepad": tmp_path / "Notepad.lnk",
            "calculator": tmp_path / "Calculator.lnk",
        },
    )
    monkeypatch.setattr(
        WindowsAppLauncherBackend,
        "launch_target",
        lambda _self, target: launched.append(target),
    )
    monkeypatch.setattr(
        WindowsClipboardBackend,
        "read_text",
        lambda _self: "Authorization: Bearer super_secret_token_987654321",
    )

    safe_file = tmp_path / "notes.txt"
    safe_file.write_text(
        "KEY=AIzaSyDummySecretValueForRedactionCheck12345\nHello JARVIS!",
        encoding="utf-8",
    )
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=should_never_leak", encoding="utf-8")
    (tmp_path / "workspace_docs").mkdir()

    headers_ok = {"Authorization": f"Bearer {server.auth.launch_token}"}
    with TestClient(server.app, base_url="http://127.0.0.1:18765") as client:
        apps_res = client.get("/api/pc/apps", headers=headers_ok)
        assert apps_res.status_code == 200
        app_names = [a["name"] for a in apps_res.json()["apps"]]
        assert "Notepad" in app_names

        launch_res = client.post(
            "/api/pc/apps/launch",
            headers=headers_ok,
            json={"app_name": "notepad"},
        )
        assert launch_res.status_code == 200
        assert launch_res.json()["response"]["success"] is True
        assert len(launched) == 1

        roots_res = client.get("/api/pc/files", headers=headers_ok)
        assert roots_res.status_code == 200
        assert str(tmp_path.resolve()) in roots_res.json()["roots"]

        files_res = client.get(
            "/api/pc/files",
            headers=headers_ok,
            params={"path": str(tmp_path)},
        )
        assert files_res.status_code == 200
        listed_names = [e["name"] for e in files_res.json()["entries"]]
        assert "notes.txt" in listed_names
        assert "workspace_docs" in listed_names
        assert ".env" not in listed_names

        blocked_dir = client.get(
            "/api/pc/files",
            headers=headers_ok,
            params={"path": "C:/Windows"},
        )
        assert blocked_dir.status_code == 403

        blocked_env = client.get(
            "/api/pc/files/read",
            headers=headers_ok,
            params={"path": str(env_file)},
        )
        assert blocked_env.status_code == 403

        read_safe = client.get(
            "/api/pc/files/read",
            headers=headers_ok,
            params={"path": str(safe_file)},
        )
        assert read_safe.status_code == 200
        safe_content = read_safe.json()["content"]
        assert "Hello JARVIS!" in safe_content
        assert "AIzaSyDummySecretValueForRedactionCheck12345" not in safe_content

        clip_res = client.get("/api/pc/clipboard", headers=headers_ok)
        assert clip_res.status_code == 200
        assert "super_secret_token_987654321" not in clip_res.json()["text"]

        reconn_res = client.post("/api/session/reconnect", headers=headers_ok)
        assert reconn_res.status_code == 200
        assert reconn_res.json()["ok"] is True


def test_workspace_routes_and_google_disconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    mgr = _make_manager(tmp_path, monkeypatch)
    server = mgr.web_server
    assert isinstance(server, WebControlServer)

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "gm1"}]})
        if path.endswith("/messages/gm1"):
            return httpx.Response(
                200,
                json={
                    "id": "gm1",
                    "threadId": "th1",
                    "labelIds": ["INBOX", "UNREAD"],
                    "snippet": "Hello from test",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "boss@acme.test"},
                            {"name": "Subject", "value": "Sync"},
                        ]
                    },
                },
            )
        if path.endswith("/drafts"):
            return httpx.Response(200, json={"drafts": []})
        if path.endswith("/calendars/primary/events"):
            return httpx.Response(200, json={"items": [{"id": "ev1", "summary": "Standup"}]})
        if path.endswith("/drive/v3/files"):
            return httpx.Response(
                200,
                json={"files": [{"id": "df1", "name": "spec.md", "mimeType": "text/plain"}]},
            )
        if path.endswith("/lists/@default/tasks"):
            return httpx.Response(200, json={"items": [{"id": "tk1", "title": "Ship Gmail"}]})
        return httpx.Response(404, json={})

    monkeypatch.setattr(
        "jarvis.connectors.builtin_adapters._default_http_factory",
        lambda timeout=20.0: (
            lambda: httpx.AsyncClient(transport=httpx.MockTransport(_mock_handler))
        ),
    )

    headers_ok = {"Authorization": f"Bearer {server.auth.launch_token}"}
    with TestClient(server.app, base_url="http://127.0.0.1:18765") as client:
        # Configure via gallery secrets + save OAuth token
        sec = client.post(
            "/api/gallery/action",
            headers=headers_ok,
            json={
                "preset_id": "google_workspace",
                "action": "secrets",
                "secrets": {
                    "GMAIL_ADDRESS": "tester@gmail.com",
                    "GMAIL_APP_PASSWORD": "abcdefghijklmnop",
                },
            },
        )
        assert sec.status_code == 200
        assert sec.json()["configured"] is True

        tog = client.post(
            "/api/gallery/action",
            headers=headers_ok,
            json={"preset_id": "google_workspace", "action": "toggle", "enabled": True},
        )
        assert tog.status_code == 200

        # Also simulate OAuth2 tokens so Calendar/Drive/Tasks routes hit MockTransport
        mgr.connector_manager.oauth_manager._store.set_secret("GOOGLE_ACCESS_TOKEN", "unit-tok")

        st = client.get("/api/workspace/status", headers=headers_ok)
        assert st.status_code == 200
        assert st.json()["enabled"] is True
        assert st.json()["oauth_connected"] is True

        msgs = client.get("/api/workspace/gmail/messages", headers=headers_ok)
        assert msgs.status_code == 200
        assert msgs.json()["messages"][0]["subject"] == "Sync"

        msg_det = client.get("/api/workspace/gmail/message/gm1", headers=headers_ok)
        assert msg_det.status_code == 200
        assert msg_det.json()["from"] == "boss@acme.test"

        cal = client.get("/api/workspace/calendar", headers=headers_ok)
        assert cal.status_code == 200
        assert cal.json()["events"][0]["summary"] == "Standup"

        drv = client.get("/api/workspace/drive", headers=headers_ok)
        assert drv.status_code == 200
        assert drv.json()["files"][0]["name"] == "spec.md"

        tsk = client.get(
            "/api/workspace/contacts_tasks",
            headers=headers_ok,
            params={"action": "list_tasks"},
        )
        assert tsk.status_code == 200
        assert tsk.json()["tasks"][0]["title"] == "Ship Gmail"

        disc = client.post(
            "/api/gallery/action",
            headers=headers_ok,
            json={"preset_id": "google_workspace", "action": "google_disconnect"},
        )
        assert disc.status_code == 200
        assert disc.json()["disconnected"] is True


def _seed_example_plugin_sync(plugins_path: Path) -> str:
    import json
    import shutil

    repo_root = Path(__file__).resolve().parents[2]
    plugins_path.mkdir(parents=True, exist_ok=True)
    dest = plugins_path / "example_hello"
    shutil.copytree(repo_root / "plugins" / "example_hello", dest)
    return str(json.loads((dest / "plugin.json").read_text(encoding="utf-8"))["id"])


async def test_routes_extensions_populated_records_serialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    import httpx

    mgr = _make_manager(tmp_path, monkeypatch)
    server = mgr.web_server
    assert isinstance(server, WebControlServer)

    # 1. Copy real example_hello plugin into temp plugins_path and scan/enable it
    seeded_id = await asyncio.to_thread(_seed_example_plugin_sync, mgr.settings.plugins_path)
    assert seeded_id == "example_hello"
    await mgr.plugin_manager.scan()
    await mgr.plugin_manager.enable_plugin("example_hello")

    # 2. Install & trigger a workflow template so snaps + WorkflowRunRecord serialize
    await mgr.workflow_engine.start()
    try:
        headers_ok = {"Authorization": f"Bearer {server.auth.launch_token}"}
        transport = httpx.ASGITransport(app=server.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:18765", headers=headers_ok
        ) as client:
            plug_res = await client.get("/api/plugins")
            assert plug_res.status_code == 200
            plugins_list = plug_res.json()["plugins"]
            assert any(
                p["plugin_id"] == "example_hello"
                and p["name"] == "Example Hello Plugin"
                and p["requested_tier"] == "safe"
                and p["risk_tier"] == "confirm"
                for p in plugins_list
            )

            # 2. Install & trigger a local tool workflow so snaps + WorkflowRunRecord serialize
            wf_add = await client.post(
                "/api/workflows",
                json={
                    "id": "quick_clock",
                    "name": "Quick Clock",
                    "enabled": True,
                    "trigger": {"type": "interval", "interval_seconds": 300},
                    "steps": [{"kind": "tool", "tool_name": "get_current_time", "args": {}}],
                },
            )
            assert wf_add.status_code == 200
            assert (
                await client.post("/api/workflows/quick_clock", json={"action": "run"})
            ).status_code == 200
            wf_after = await client.get("/api/workflows")
            assert wf_after.status_code == 200
            wf_json = wf_after.json()
            assert len(wf_json["workflows"]) >= 1
            assert len(wf_json["runs"]) >= 1
            assert "error_message" in wf_json["runs"][0]

            # 3. MCP Server creation + masked "***" secret preservation
            mcp_add = await client.post(
                "/api/mcp",
                json={
                    "id": "demo_mcp",
                    "transport": "stdio",
                    "command": "python",
                    "args": ["-V"],
                    "enabled": False,
                    "env": {"API_SECRET": "top-secret-123"},
                },
            )
            assert mcp_add.status_code == 200
            mcp_list = await client.get("/api/mcp")
            assert mcp_list.status_code == 200
            srvs = mcp_list.json()["servers"]
            assert any(s["id"] == "demo_mcp" and s["risk_tier"] == "safe" for s in srvs)

            # Re-save sending "***" must keep existing stored secret
            mcp_update = await client.post(
                "/api/mcp",
                json={
                    "id": "demo_mcp",
                    "transport": "stdio",
                    "command": "python",
                    "args": ["-VV"],
                    "enabled": False,
                    "env": {"API_SECRET": "***"},
                },
            )
            assert mcp_update.status_code == 200
            rec = mgr.mcp_manager.get_server("demo_mcp")
            assert rec is not None
            assert rec.config.env["API_SECRET"] == "top-secret-123"

            # 4. Custom REST connector serialization
            conn_res = await client.post(
                "/api/rest-connectors",
                json={
                    "id": "echo_api",
                    "name": "Echo API",
                    "base_url": "https://example.org",
                    "enabled": True,
                    "actions": [{"id": "ping", "method": "GET", "path": "/health"}],
                },
            )
            assert conn_res.status_code == 200
            ext_res = await client.get("/api/extensions/overview")
            assert ext_res.status_code == 200
            rest_rows = ext_res.json()["rest_connectors"]
            assert any(
                r["id"] == "echo_api" and r["tool_names"] == ["conn_echo_api_ping"]
                for r in rest_rows
            )
    finally:
        await mgr.workflow_engine.stop()
        await asyncio.sleep(0)


async def test_cli_parser_and_run_gui_hud_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from jarvis.main import build_parser, run_gui_hud

    parser = build_parser()
    parsed = parser.parse_args(["--gui", "--no-tray"])
    assert parsed.gui is True
    assert parsed.no_tray is True

    for removed_flag in ("--web", "--no-web", "--config", "--config-port"):
        with pytest.raises(SystemExit):
            parser.parse_args([removed_flag])

    mgr = _make_manager(tmp_path, monkeypatch)
    launched_urls: list[str] = []

    class _FakeTray:
        def __init__(self) -> None:
            self.started = False
            self.stopped = False

        def start(self) -> None:
            self.started = True

        def stop(self) -> None:
            self.stopped = True

    fake_tray = _FakeTray()
    stop_evt = asyncio.Event()

    def _fake_launch(url: str) -> str:
        launched_urls.append(url)
        stop_evt.set()
        return "ok"

    rc = await run_gui_hud(
        settings=mgr.settings,
        session_manager=mgr,
        window_launcher=_fake_launch,
        tray_daemon=fake_tray,  # type: ignore[arg-type]
        stop_event=stop_evt,
    )
    assert rc == 0
    assert fake_tray.started is True
    assert fake_tray.stopped is True
    assert len(launched_urls) == 1
    assert launched_urls[0].startswith("http://127.0.0.1:")
    assert "?token=" in launched_urls[0]
