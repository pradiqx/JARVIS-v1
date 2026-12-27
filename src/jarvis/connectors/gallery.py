"""Curated App Connector Gallery catalog (Native REST connectors & 1-click MCP presets)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from jarvis.config.settings import JarvisSettings
from jarvis.mcp_client.config import MCPServerConfig


@dataclass(frozen=True)
class GallerySecretField:
    """One credential or configuration field prompted in the App Connector Gallery."""

    key: str
    label: str
    required: bool = True
    is_secret: bool = True
    placeholder: str = ""
    default_value: str = ""


@dataclass(frozen=True)
class MCPTemplateSpec:
    """Command & args template for 1-click curated MCP server installation."""

    server_id: str
    server_name: str
    command: str
    args_template: tuple[str, ...]
    tool_prefix: str
    env_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class GalleryPresetSpec:
    """Curated App Connector preset metadata."""

    id: str
    name: str
    kind: Literal["native", "mcp"]
    category: str
    description: str
    docs_hint: str
    secret_fields: tuple[GallerySecretField, ...]
    tool_names: tuple[str, ...] = ()
    supports_oauth: bool = False
    mcp_template: MCPTemplateSpec | None = None


GALLERY_PRESETS: tuple[GalleryPresetSpec, ...] = (
    GalleryPresetSpec(
        id="github",
        name="GitHub",
        kind="native",
        category="Developer",
        description=(
            "List repositories, read/create issues, and check notifications via GitHub REST API."
        ),
        docs_hint=(
            "GitHub Settings -> Developer settings -> Personal access tokens (fine-grained)."
        ),
        secret_fields=(
            GallerySecretField(
                key="GITHUB_TOKEN",
                label="Personal Access Token",
                required=True,
                is_secret=True,
                placeholder="ghp_... or github_pat_...",
            ),
        ),
        tool_names=(
            "conn_github_list_repos",
            "conn_github_list_issues",
            "conn_github_create_issue",
            "conn_github_notifications",
        ),
    ),
    GalleryPresetSpec(
        id="google_workspace",
        name="Google Workspace (Gmail, Calendar, Drive, Contacts & Tasks)",
        kind="native",
        category="Productivity",
        description=(
            "Full real Gmail (read, search, threads, send, reply, drafts, inbox triage), "
            "Google Calendar events, Google Drive files, Contacts & Tasks via OAuth2 OR "
            "30-second Gmail App Password (IMAP/SMTP)."
        ),
        docs_hint=(
            "Fast Option: Enter your Gmail address + 16-char Google App Password. Full Suite: "
            "Save Google Desktop OAuth Client ID and click Connect Google OAuth."
        ),
        supports_oauth=True,
        secret_fields=(
            GallerySecretField(
                key="GMAIL_ADDRESS",
                label="Gmail Address (App Password auth)",
                required=False,
                is_secret=False,
                placeholder="you@gmail.com",
            ),
            GallerySecretField(
                key="GMAIL_APP_PASSWORD",
                label="Gmail 16-Char App Password",
                required=False,
                is_secret=True,
                placeholder="xxxx xxxx xxxx xxxx",
            ),
            GallerySecretField(
                key="GOOGLE_OAUTH_CLIENT_ID",
                label="Google Desktop OAuth Client ID (OAuth2 auth)",
                required=False,
                is_secret=False,
                placeholder="123456-abc.apps.googleusercontent.com",
            ),
            GallerySecretField(
                key="GOOGLE_OAUTH_CLIENT_SECRET",
                label="OAuth Client Secret (optional for PKCE)",
                required=False,
                is_secret=True,
                placeholder="GOCSPX-...",
            ),
        ),
        tool_names=(
            "conn_gmail_list",
            "conn_gmail_read",
            "conn_gmail_send",
            "conn_gmail_draft",
            "conn_gmail_modify",
            "conn_gcal_list_events",
            "conn_gcal_create_event",
            "conn_gcal_manage",
            "conn_google_people_tasks",
            "conn_gdrive_files",
        ),
    ),
    GalleryPresetSpec(
        id="telegram",
        name="Telegram Bot",
        kind="native",
        category="Messaging",
        description="Read bot updates and send Telegram messages to your personal chat or group.",
        docs_hint=(
            "Create a bot with @BotFather on Telegram to obtain the Bot Token and your chat_id."
        ),
        secret_fields=(
            GallerySecretField(
                key="TELEGRAM_BOT_TOKEN",
                label="Bot Token",
                required=True,
                is_secret=True,
                placeholder="123456789:AAH...",
            ),
            GallerySecretField(
                key="TELEGRAM_CHAT_ID",
                label="Default Chat ID (optional)",
                required=False,
                is_secret=False,
                placeholder="e.g. 987654321",
            ),
        ),
        tool_names=("conn_telegram_get_updates", "conn_telegram_send_message"),
    ),
    GalleryPresetSpec(
        id="notion",
        name="Notion",
        kind="native",
        category="Knowledge",
        description="Search workspace pages, read page blocks, and append notes inside Notion.",
        docs_hint=(
            "Create an internal integration at notion.so/my-integrations and share target pages."
        ),
        secret_fields=(
            GallerySecretField(
                key="NOTION_TOKEN",
                label="Internal Integration Secret",
                required=True,
                is_secret=True,
                placeholder="ntn_... or secret_...",
            ),
        ),
        tool_names=("conn_notion_search", "conn_notion_read_page", "conn_notion_append_block"),
    ),
    GalleryPresetSpec(
        id="discord_webhook",
        name="Discord Webhook",
        kind="native",
        category="Messaging",
        description="Send instant updates or alerts into a Discord channel via Incoming Webhook.",
        docs_hint="Channel Settings -> Integrations -> Webhooks -> Copy Webhook URL.",
        secret_fields=(
            GallerySecretField(
                key="DISCORD_WEBHOOK_URL",
                label="Webhook URL",
                required=True,
                is_secret=True,
                placeholder="https://discord.com/api/webhooks/...",
            ),
        ),
        tool_names=("conn_discord_send_webhook",),
    ),
    GalleryPresetSpec(
        id="slack_webhook",
        name="Slack Webhook",
        kind="native",
        category="Messaging",
        description="Post formatted messages into a Slack channel via Incoming Webhook.",
        docs_hint="api.slack.com/apps -> Incoming Webhooks -> Add New Webhook to Workspace.",
        secret_fields=(
            GallerySecretField(
                key="SLACK_WEBHOOK_URL",
                label="Webhook URL",
                required=True,
                is_secret=True,
                placeholder="https://hooks.slack.com/services/...",
            ),
        ),
        tool_names=("conn_slack_send_webhook",),
    ),
    # ---------------- One-Click Curated MCP Presets ----------------
    GalleryPresetSpec(
        id="mcp_filesystem",
        name="Filesystem (MCP)",
        kind="mcp",
        category="MCP Preset",
        description=(
            "Official Model Context Protocol filesystem server scoped to a workspace directory."
        ),
        docs_hint="Runs via Node.js `npx -y @modelcontextprotocol/server-filesystem <workspace>`.",
        secret_fields=(
            GallerySecretField(
                key="WORKSPACE_PATH",
                label="Allowed Directory Path",
                required=True,
                is_secret=False,
                placeholder="d:\\JARVIS v1",
            ),
        ),
        mcp_template=MCPTemplateSpec(
            server_id="preset_filesystem",
            server_name="Filesystem (Gallery)",
            command="npx",
            args_template=("-y", "@modelcontextprotocol/server-filesystem", "{WORKSPACE_PATH}"),
            tool_prefix="fs",
        ),
    ),
    GalleryPresetSpec(
        id="mcp_git",
        name="Git Repository (MCP)",
        kind="mcp",
        category="MCP Preset",
        description="Inspect branches, diffs, logs, and commits on a local Git repository via MCP.",
        docs_hint="Runs via Python `uvx mcp-server-git --repository <workspace>`.",
        secret_fields=(
            GallerySecretField(
                key="WORKSPACE_PATH",
                label="Git Repository Path",
                required=True,
                is_secret=False,
                placeholder="d:\\JARVIS v1",
            ),
        ),
        mcp_template=MCPTemplateSpec(
            server_id="preset_git",
            server_name="Git (Gallery)",
            command="uvx",
            args_template=("mcp-server-git", "--repository", "{WORKSPACE_PATH}"),
            tool_prefix="git",
        ),
    ),
    GalleryPresetSpec(
        id="mcp_fetch",
        name="Web Fetch (MCP)",
        kind="mcp",
        category="MCP Preset",
        description=(
            "Official MCP web fetch & Markdown extractor server via `uvx mcp-server-fetch`."
        ),
        docs_hint="Zero secrets needed; launches `uvx mcp-server-fetch` over stdio.",
        secret_fields=(),
        mcp_template=MCPTemplateSpec(
            server_id="preset_fetch",
            server_name="Web Fetch (Gallery)",
            command="uvx",
            args_template=("mcp-server-fetch",),
            tool_prefix="fetch",
        ),
    ),
    GalleryPresetSpec(
        id="mcp_obsidian",
        name="Obsidian Vault (MCP)",
        kind="mcp",
        category="MCP Preset",
        description=(
            "Read and search notes inside a local Obsidian Markdown vault directory via MCP."
        ),
        docs_hint="Provide full path to your Obsidian vault folder.",
        secret_fields=(
            GallerySecretField(
                key="OBSIDIAN_VAULT_PATH",
                label="Obsidian Vault Path",
                required=True,
                is_secret=False,
                placeholder="C:\\Users\\Pradeep\\Documents\\Obsidian",
            ),
        ),
        mcp_template=MCPTemplateSpec(
            server_id="preset_obsidian",
            server_name="Obsidian (Gallery)",
            command="npx",
            args_template=("-y", "@mauricio.wolff/mcp-obsidian", "{OBSIDIAN_VAULT_PATH}"),
            tool_prefix="obsidian",
        ),
    ),
    GalleryPresetSpec(
        id="mcp_memory",
        name="Knowledge Graph Memory (MCP)",
        kind="mcp",
        category="MCP Preset",
        description="Official MCP knowledge-graph entity/relation memory server via `npx`.",
        docs_hint="Zero secrets needed; launches `@modelcontextprotocol/server-memory`.",
        secret_fields=(),
        mcp_template=MCPTemplateSpec(
            server_id="preset_memory",
            server_name="KG Memory (Gallery)",
            command="npx",
            args_template=("-y", "@modelcontextprotocol/server-memory"),
            tool_prefix="kgmem",
        ),
    ),
)

_PRESETS_BY_ID: dict[str, GalleryPresetSpec] = {p.id: p for p in GALLERY_PRESETS}


def get_gallery_preset(preset_id: str) -> GalleryPresetSpec:
    """Return a GalleryPresetSpec by ID or raise KeyError."""
    preset = _PRESETS_BY_ID.get(preset_id)
    if preset is None:
        raise KeyError(f"Unknown gallery preset '{preset_id}'.")
    return preset


def list_gallery_presets() -> list[GalleryPresetSpec]:
    """Return all curated gallery presets in display order."""
    return list(GALLERY_PRESETS)


def build_mcp_server_config_for_preset(
    preset_id: str,
    *,
    settings: JarvisSettings,
    params: dict[str, str] | None = None,
) -> MCPServerConfig:
    """Build a ready-to-connect MCPServerConfig from a curated MCP gallery preset."""
    preset = get_gallery_preset(preset_id)
    if preset.kind != "mcp" or preset.mcp_template is None:
        raise ValueError(f"Gallery preset '{preset_id}' is not an MCP preset.")

    tpl = preset.mcp_template
    merged_params = dict(params or {})
    if "WORKSPACE_PATH" not in merged_params or not merged_params["WORKSPACE_PATH"].strip():
        merged_params["WORKSPACE_PATH"] = str(settings.jarvis_home)

    rendered_args: list[str] = []
    for raw_arg in tpl.args_template:
        arg_val = raw_arg
        for field in preset.secret_fields:
            token = f"{{{field.key}}}"
            if token in arg_val:
                replacement = (merged_params.get(field.key) or field.default_value or "").strip()
                if not replacement:
                    raise ValueError(
                        f"Missing required parameter '{field.key}' for '{preset.name}'."
                    )
                arg_val = arg_val.replace(token, replacement)
        rendered_args.append(arg_val)

    env_map = {k: f"${{{k}}}" for k in tpl.env_keys}
    return MCPServerConfig(
        id=tpl.server_id,
        name=tpl.server_name,
        transport="stdio",
        enabled=True,
        command=tpl.command,
        args=rendered_args,
        env=env_map,
        tool_prefix=tpl.tool_prefix,
    )


__all__ = [
    "GALLERY_PRESETS",
    "GalleryPresetSpec",
    "GallerySecretField",
    "MCPTemplateSpec",
    "build_mcp_server_config_for_preset",
    "get_gallery_preset",
    "list_gallery_presets",
]
