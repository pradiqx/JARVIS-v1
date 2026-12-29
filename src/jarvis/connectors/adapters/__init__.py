"""Modular package for built-in REST and Google Workspace connector tools."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import httpx

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.adapters._common import _default_http_factory, _lookup_secret
from jarvis.connectors.adapters.github import (
    GitHubCreateIssueArgs,
    GitHubCreateIssueTool,
    GitHubListIssuesArgs,
    GitHubListIssuesTool,
    GitHubListReposArgs,
    GitHubListReposTool,
    GitHubNotificationsArgs,
    GitHubNotificationsTool,
)
from jarvis.connectors.adapters.google_gmail import (
    GmailDraftArgs,
    GmailDraftTool,
    GmailListArgs,
    GmailListTool,
    GmailModifyArgs,
    GmailModifyTool,
    GmailReadArgs,
    GmailReadTool,
    GmailSendArgs,
    GmailSendTool,
)
from jarvis.connectors.adapters.google_workspace import (
    GCalCreateEventArgs,
    GCalCreateEventTool,
    GCalListEventsArgs,
    GCalListEventsTool,
    GCalManageArgs,
    GCalManageTool,
    GoogleDriveFilesArgs,
    GoogleDriveFilesTool,
    GooglePeopleTasksArgs,
    GooglePeopleTasksTool,
)
from jarvis.connectors.adapters.notion import (
    NotionAppendBlockArgs,
    NotionAppendBlockTool,
    NotionReadPageArgs,
    NotionReadPageTool,
    NotionSearchArgs,
    NotionSearchTool,
)
from jarvis.connectors.adapters.telegram import (
    TelegramGetUpdatesArgs,
    TelegramGetUpdatesTool,
    TelegramSendMessageArgs,
    TelegramSendMessageTool,
)
from jarvis.connectors.adapters.webhooks import (
    DiscordSendWebhookTool,
    DiscordWebhookArgs,
    SlackSendWebhookTool,
    SlackWebhookArgs,
)
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.tools.base import BaseTool


def build_native_gallery_tools(
    preset_id: str,
    *,
    settings: JarvisSettings,
    oauth_manager: GoogleOAuthManager,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> Sequence[BaseTool]:
    """Instantiate the built-in `BaseTool` adapters belonging to a Gallery preset."""
    if preset_id == "github":
        return [
            GitHubListReposTool(settings, http_client_factory=http_client_factory),
            GitHubListIssuesTool(settings, http_client_factory=http_client_factory),
            GitHubCreateIssueTool(settings, http_client_factory=http_client_factory),
            GitHubNotificationsTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "telegram":
        return [
            TelegramGetUpdatesTool(settings, http_client_factory=http_client_factory),
            TelegramSendMessageTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "notion":
        return [
            NotionSearchTool(settings, http_client_factory=http_client_factory),
            NotionReadPageTool(settings, http_client_factory=http_client_factory),
            NotionAppendBlockTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "discord_webhook":
        return [DiscordSendWebhookTool(settings, http_client_factory=http_client_factory)]
    if preset_id == "slack_webhook":
        return [SlackSendWebhookTool(settings, http_client_factory=http_client_factory)]
    if preset_id == "google_workspace":
        return [
            GmailListTool(oauth_manager, http_client_factory=http_client_factory),
            GmailReadTool(oauth_manager, http_client_factory=http_client_factory),
            GmailSendTool(oauth_manager, http_client_factory=http_client_factory),
            GmailDraftTool(oauth_manager, http_client_factory=http_client_factory),
            GmailModifyTool(oauth_manager, http_client_factory=http_client_factory),
            GCalListEventsTool(oauth_manager, http_client_factory=http_client_factory),
            GCalCreateEventTool(oauth_manager, http_client_factory=http_client_factory),
            GCalManageTool(oauth_manager, http_client_factory=http_client_factory),
            GooglePeopleTasksTool(oauth_manager, http_client_factory=http_client_factory),
            GoogleDriveFilesTool(oauth_manager, http_client_factory=http_client_factory),
        ]
    raise KeyError(f"Unknown native gallery preset '{preset_id}'.")


__all__ = [
    "DiscordSendWebhookTool",
    "DiscordWebhookArgs",
    "GCalCreateEventArgs",
    "GCalCreateEventTool",
    "GCalListEventsArgs",
    "GCalListEventsTool",
    "GCalManageArgs",
    "GCalManageTool",
    "GitHubCreateIssueArgs",
    "GitHubCreateIssueTool",
    "GitHubListIssuesArgs",
    "GitHubListIssuesTool",
    "GitHubListReposArgs",
    "GitHubListReposTool",
    "GitHubNotificationsArgs",
    "GitHubNotificationsTool",
    "GmailDraftArgs",
    "GmailDraftTool",
    "GmailListArgs",
    "GmailListTool",
    "GmailModifyArgs",
    "GmailModifyTool",
    "GmailReadArgs",
    "GmailReadTool",
    "GmailSendArgs",
    "GmailSendTool",
    "GoogleDriveFilesArgs",
    "GoogleDriveFilesTool",
    "GooglePeopleTasksArgs",
    "GooglePeopleTasksTool",
    "NotionAppendBlockArgs",
    "NotionAppendBlockTool",
    "NotionReadPageArgs",
    "NotionReadPageTool",
    "NotionSearchArgs",
    "NotionSearchTool",
    "SlackSendWebhookTool",
    "SlackWebhookArgs",
    "TelegramGetUpdatesArgs",
    "TelegramGetUpdatesTool",
    "TelegramSendMessageArgs",
    "TelegramSendMessageTool",
    "_default_http_factory",
    "_lookup_secret",
    "build_native_gallery_tools",
]
