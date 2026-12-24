"""Qt QAbstractListModel implementations for Transcript, Memory Inspector, and Audit Viewer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from PySide6 import QtCore

from jarvis.security.audit_logger import AuditEntry

_INVALID_INDEX = QtCore.QModelIndex()


@dataclass
class TranscriptEntry:
    """Single rendered item inside the MainHUD TranscriptPanel."""

    item_id: int
    speaker: str
    text: str
    language: str
    timestamp: str
    is_final: bool
    kind: str = "chat"
    meta: str = ""


@dataclass(frozen=True)
class MemoryListItem:
    """Normalized memory row displayed inside MemoryInspector.qml."""

    record_id: int
    kind: str
    category: str
    title: str
    content: str
    score: float = 0.0
    confidence: float = 1.0
    source: str = ""
    timestamp: str = ""


@dataclass(frozen=True)
class PluginListItem:
    """Normalized local plugin card displayed inside PluginMCPManager.qml."""

    plugin_id: str
    name: str
    version: str
    description: str
    author: str
    enabled: bool
    status: str
    requested_tier: str
    tier_override: str
    effective_tier: str
    permissions_text: str
    tools_summary: str
    tool_count: int
    error_message: str
    plugin_dir: str


@dataclass(frozen=True)
class MCPServerListItem:
    """Normalized MCP server card displayed inside PluginMCPManager.qml."""

    server_id: str
    name: str
    transport: str
    enabled: bool
    status: str
    risk_tier: str
    endpoint_summary: str
    tools_summary: str
    tool_count: int
    error_message: str
    command_text: str
    args_text: str
    url_text: str
    env_json: str
    headers_json: str
    timeout_seconds: float


@dataclass(frozen=True)
class ToolRiskListItem:
    """Normalized built-in/registered PC tool risk ranking row for SettingsDrawer."""

    tool_name: str
    category: str
    default_tier: str
    override_tier: str
    effective_tier: str
    description: str


@dataclass(frozen=True)
class MemoryHistoryListItem:
    """Normalized profile_history revision row for MemoryInspector."""

    history_id: int
    fact_id: int
    category: str
    key: str
    old_value: str
    new_value: str
    old_source: str
    new_source: str
    changed_at_utc: str


@dataclass(frozen=True)
class GalleryPresetListItem:
    """Normalized App Connector Gallery card displayed inside ConnectorGalleryView.qml."""

    preset_id: str
    name: str
    kind: str
    category: str
    description: str
    docs_hint: str
    enabled: bool
    configured: bool
    missing_summary: str
    secret_fields_json: str
    supports_oauth: bool
    oauth_connected: bool
    tools_summary: str
    tool_count: int
    mcp_server_id: str
    mcp_installed: bool
    mcp_status: str
    error_message: str


@dataclass(frozen=True)
class CustomConnectorListItem:
    """Normalized custom REST/Webhook connector card displayed inside RestBuilderView.qml."""

    connector_id: str
    name: str
    description: str
    base_url: str
    enabled: bool
    allow_local: bool
    risk_tier: str
    secret_keys_summary: str
    missing_summary: str
    actions_count: int
    tools_summary: str
    tool_count: int
    error_message: str
    config_json: str


@dataclass(frozen=True)
class WorkflowListItem:
    """Normalized scheduled/event workflow card displayed inside WorkflowsManager.qml."""

    workflow_id: str
    name: str
    description: str
    enabled: bool
    allow_unattended_tier2: bool
    cooldown_seconds: int
    quiet_hours_bypass: bool
    trigger_type: str
    trigger_summary: str
    steps_count: int
    next_run_local: str
    last_run_utc: str
    last_status: str
    config_json: str


@dataclass(frozen=True)
class WorkflowRunListItem:
    """Normalized workflow execution log entry displayed inside WorkflowsManager.qml."""

    run_id: int
    workflow_id: str
    workflow_name: str
    trigger_source: str
    started_at_utc: str
    finished_at_utc: str
    status: str
    summary: str
    error_message: str


@dataclass(frozen=True)
class RagDocumentListItem:
    """View-model item rendered inside MemoryInspector -> Docs tab."""

    doc_id: int
    filename: str
    path: str
    ext: str
    chunk_count: int
    status: str
    error_message: str
    indexed_at_utc: str


@dataclass(frozen=True)
class RagMatchListItem:
    """Cited search result item rendered inside MemoryInspector -> Docs search."""

    chunk_id: int
    doc_id: int
    filename: str
    path: str
    section_label: str
    page_number: int
    snippet: str
    score: float
    citation: str


class TranscriptListModel(QtCore.QAbstractListModel):
    """QAbstractListModel supporting in-place streaming deltas and Tamil UTF-8 text."""

    ItemIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    SpeakerRole = QtCore.Qt.ItemDataRole.UserRole + 2
    TextRole = QtCore.Qt.ItemDataRole.UserRole + 3
    LanguageRole = QtCore.Qt.ItemDataRole.UserRole + 4
    TimestampRole = QtCore.Qt.ItemDataRole.UserRole + 5
    IsFinalRole = QtCore.Qt.ItemDataRole.UserRole + 6
    KindRole = QtCore.Qt.ItemDataRole.UserRole + 7
    MetaRole = QtCore.Qt.ItemDataRole.UserRole + 8

    countChanged = QtCore.Signal()

    def __init__(
        self,
        *,
        max_entries: int = 200,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._max_entries = max(10, max_entries)
        self._items: list[TranscriptEntry] = []
        self._next_id = 1
        self._open_streaming_row: dict[str, int] = {}

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of visible transcript/status entries."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.ItemIdRole: QtCore.QByteArray(b"itemId"),
            self.SpeakerRole: QtCore.QByteArray(b"speaker"),
            self.TextRole: QtCore.QByteArray(b"text"),
            self.LanguageRole: QtCore.QByteArray(b"language"),
            self.TimestampRole: QtCore.QByteArray(b"timestamp"),
            self.IsFinalRole: QtCore.QByteArray(b"isFinal"),
            self.KindRole: QtCore.QByteArray(b"kind"),
            self.MetaRole: QtCore.QByteArray(b"meta"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        role_map = {
            self.ItemIdRole: item.item_id,
            self.SpeakerRole: item.speaker,
            self.TextRole: item.text,
            self.LanguageRole: item.language,
            self.TimestampRole: item.timestamp,
            self.IsFinalRole: item.is_final,
            self.KindRole: item.kind,
            self.MetaRole: item.meta,
        }
        return role_map.get(role)

    def entries(self) -> list[TranscriptEntry]:
        """Return shallow copy of current entries (testing & inspection helper)."""
        return list(self._items)

    def _trim_overflow(self) -> None:
        while len(self._items) >= self._max_entries:
            self.beginRemoveRows(_INVALID_INDEX, 0, 0)
            self._items.pop(0)
            self.endRemoveRows()
            updated: dict[str, int] = {}
            for spk, row in self._open_streaming_row.items():
                if row > 0:
                    updated[spk] = row - 1
            self._open_streaming_row = updated

    def _append_entry(self, entry: TranscriptEntry) -> int:
        self._trim_overflow()
        row = len(self._items)
        self.beginInsertRows(_INVALID_INDEX, row, row)
        self._items.append(entry)
        self.endInsertRows()
        self.countChanged.emit()
        return row

    def add_transcript(
        self,
        *,
        speaker: str,
        text: str,
        language: str | None = None,
        is_final: bool = True,
        timestamp: str | None = None,
    ) -> None:
        """Append or update an incremental streaming transcript bubble cleanly."""
        if not text and is_final and speaker not in self._open_streaming_row:
            return
        now_str = timestamp or datetime.now().strftime("%H:%M:%S")
        lang_str = language or ""

        if not is_final:
            open_row = self._open_streaming_row.get(speaker)
            if open_row is not None and 0 <= open_row < len(self._items):
                existing = self._items[open_row]
                existing.text += text
                if lang_str:
                    existing.language = lang_str
                idx = self.index(open_row)
                self.dataChanged.emit(idx, idx, [self.TextRole, self.LanguageRole])
                return
            entry = TranscriptEntry(
                item_id=self._next_id,
                speaker=speaker,
                text=text,
                language=lang_str,
                timestamp=now_str,
                is_final=False,
                kind="chat",
            )
            self._next_id += 1
            row = self._append_entry(entry)
            self._open_streaming_row[speaker] = row
            return

        clean = text.strip()
        open_row = self._open_streaming_row.pop(speaker, None)
        if open_row is not None and 0 <= open_row < len(self._items):
            existing = self._items[open_row]
            existing.text = clean or existing.text.strip()
            if lang_str:
                existing.language = lang_str
            existing.timestamp = now_str
            existing.is_final = True
            idx = self.index(open_row)
            self.dataChanged.emit(
                idx,
                idx,
                [self.TextRole, self.LanguageRole, self.TimestampRole, self.IsFinalRole],
            )
            return

        if not clean:
            return
        entry = TranscriptEntry(
            item_id=self._next_id,
            speaker=speaker,
            text=clean,
            language=lang_str,
            timestamp=now_str,
            is_final=True,
            kind="chat",
        )
        self._next_id += 1
        self._append_entry(entry)

    def add_system_note(
        self,
        *,
        speaker: str,
        text: str,
        kind: str = "alert",
        meta: str = "",
        timestamp: str | None = None,
    ) -> None:
        """Append a non-chat tool or system notification row."""
        clean = text.strip()
        if not clean:
            return
        entry = TranscriptEntry(
            item_id=self._next_id,
            speaker=speaker,
            text=clean,
            language="",
            timestamp=timestamp or datetime.now().strftime("%H:%M:%S"),
            is_final=True,
            kind=kind,
            meta=meta,
        )
        self._next_id += 1
        self._append_entry(entry)


class MemoryListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for Profile Facts, Episodes, and Recall Search results."""

    RecordIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    KindRole = QtCore.Qt.ItemDataRole.UserRole + 2
    CategoryRole = QtCore.Qt.ItemDataRole.UserRole + 3
    TitleRole = QtCore.Qt.ItemDataRole.UserRole + 4
    ContentRole = QtCore.Qt.ItemDataRole.UserRole + 5
    ScoreRole = QtCore.Qt.ItemDataRole.UserRole + 6
    ConfidenceRole = QtCore.Qt.ItemDataRole.UserRole + 7
    SourceRole = QtCore.Qt.ItemDataRole.UserRole + 8
    TimestampRole = QtCore.Qt.ItemDataRole.UserRole + 9

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[MemoryListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of loaded memory records."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.RecordIdRole: QtCore.QByteArray(b"recordId"),
            self.KindRole: QtCore.QByteArray(b"kind"),
            self.CategoryRole: QtCore.QByteArray(b"category"),
            self.TitleRole: QtCore.QByteArray(b"title"),
            self.ContentRole: QtCore.QByteArray(b"content"),
            self.ScoreRole: QtCore.QByteArray(b"score"),
            self.ConfidenceRole: QtCore.QByteArray(b"confidence"),
            self.SourceRole: QtCore.QByteArray(b"source"),
            self.TimestampRole: QtCore.QByteArray(b"timestamp"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        role_map = {
            self.RecordIdRole: item.record_id,
            self.KindRole: item.kind,
            self.CategoryRole: item.category,
            self.TitleRole: item.title,
            self.ContentRole: item.content,
            self.ScoreRole: item.score,
            self.ConfidenceRole: item.confidence,
            self.SourceRole: item.source,
            self.TimestampRole: item.timestamp,
        }
        return role_map.get(role)

    def set_items(self, items: list[MemoryListItem]) -> None:
        """Replace displayed memory items atomically."""
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[MemoryListItem]:
        """Return shallow copy of displayed memory items."""
        return list(self._items)


class AuditListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for filtered SQLite audit_log entries."""

    EntryIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    TimestampRole = QtCore.Qt.ItemDataRole.UserRole + 2
    ToolNameRole = QtCore.Qt.ItemDataRole.UserRole + 3
    ArgsJsonRole = QtCore.Qt.ItemDataRole.UserRole + 4
    RiskTierRole = QtCore.Qt.ItemDataRole.UserRole + 5
    DecisionRole = QtCore.Qt.ItemDataRole.UserRole + 6
    ChannelRole = QtCore.Qt.ItemDataRole.UserRole + 7
    OutcomeRole = QtCore.Qt.ItemDataRole.UserRole + 8
    DurationMsRole = QtCore.Qt.ItemDataRole.UserRole + 9

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._entries: list[AuditEntry] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of loaded audit rows."""
        return len(self._entries)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._entries)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.EntryIdRole: QtCore.QByteArray(b"entryId"),
            self.TimestampRole: QtCore.QByteArray(b"timestamp"),
            self.ToolNameRole: QtCore.QByteArray(b"toolName"),
            self.ArgsJsonRole: QtCore.QByteArray(b"argsJson"),
            self.RiskTierRole: QtCore.QByteArray(b"riskTier"),
            self.DecisionRole: QtCore.QByteArray(b"decision"),
            self.ChannelRole: QtCore.QByteArray(b"channel"),
            self.OutcomeRole: QtCore.QByteArray(b"outcome"),
            self.DurationMsRole: QtCore.QByteArray(b"durationMs"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._entries)):
            return None
        entry = self._entries[index.row()]
        role_map = {
            self.EntryIdRole: entry.id,
            self.TimestampRole: entry.timestamp,
            self.ToolNameRole: entry.tool_name,
            self.ArgsJsonRole: entry.args_json,
            self.RiskTierRole: entry.risk_tier,
            self.DecisionRole: entry.decision,
            self.ChannelRole: entry.channel,
            self.OutcomeRole: entry.outcome,
            self.DurationMsRole: entry.duration_ms,
        }
        return role_map.get(role)

    def set_entries(self, entries: list[AuditEntry]) -> None:
        """Replace displayed audit rows atomically."""
        self.beginResetModel()
        self._entries = list(entries)
        self.endResetModel()
        self.countChanged.emit()

    def entries(self) -> list[AuditEntry]:
        """Return shallow copy of displayed audit rows."""
        return list(self._entries)


class PluginListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for discovered local Python plugins."""

    PluginIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    VersionRole = QtCore.Qt.ItemDataRole.UserRole + 3
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 4
    AuthorRole = QtCore.Qt.ItemDataRole.UserRole + 5
    EnabledRole = QtCore.Qt.ItemDataRole.UserRole + 6
    StatusRole = QtCore.Qt.ItemDataRole.UserRole + 7
    RequestedTierRole = QtCore.Qt.ItemDataRole.UserRole + 8
    TierOverrideRole = QtCore.Qt.ItemDataRole.UserRole + 9
    EffectiveTierRole = QtCore.Qt.ItemDataRole.UserRole + 10
    PermissionsTextRole = QtCore.Qt.ItemDataRole.UserRole + 11
    ToolsSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 12
    ToolCountRole = QtCore.Qt.ItemDataRole.UserRole + 13
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 14
    PluginDirRole = QtCore.Qt.ItemDataRole.UserRole + 15

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[PluginListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of discovered local plugins."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.PluginIdRole: QtCore.QByteArray(b"pluginId"),
            self.NameRole: QtCore.QByteArray(b"name"),
            self.VersionRole: QtCore.QByteArray(b"version"),
            self.DescriptionRole: QtCore.QByteArray(b"description"),
            self.AuthorRole: QtCore.QByteArray(b"author"),
            self.EnabledRole: QtCore.QByteArray(b"enabled"),
            self.StatusRole: QtCore.QByteArray(b"status"),
            self.RequestedTierRole: QtCore.QByteArray(b"requestedTier"),
            self.TierOverrideRole: QtCore.QByteArray(b"tierOverride"),
            self.EffectiveTierRole: QtCore.QByteArray(b"effectiveTier"),
            self.PermissionsTextRole: QtCore.QByteArray(b"permissionsText"),
            self.ToolsSummaryRole: QtCore.QByteArray(b"toolsSummary"),
            self.ToolCountRole: QtCore.QByteArray(b"toolCount"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
            self.PluginDirRole: QtCore.QByteArray(b"pluginDir"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        role_map = {
            self.PluginIdRole: item.plugin_id,
            self.NameRole: item.name,
            self.VersionRole: item.version,
            self.DescriptionRole: item.description,
            self.AuthorRole: item.author,
            self.EnabledRole: item.enabled,
            self.StatusRole: item.status,
            self.RequestedTierRole: item.requested_tier,
            self.TierOverrideRole: item.tier_override,
            self.EffectiveTierRole: item.effective_tier,
            self.PermissionsTextRole: item.permissions_text,
            self.ToolsSummaryRole: item.tools_summary,
            self.ToolCountRole: item.tool_count,
            self.ErrorMessageRole: item.error_message,
            self.PluginDirRole: item.plugin_dir,
        }
        return role_map.get(role)

    def set_items(self, items: list[PluginListItem]) -> None:
        """Replace displayed plugin cards atomically."""
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[PluginListItem]:
        """Return shallow copy of displayed plugin cards."""
        return list(self._items)


class MCPServerListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for configured stdio and streamable-http MCP servers."""

    ServerIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    TransportRole = QtCore.Qt.ItemDataRole.UserRole + 3
    EnabledRole = QtCore.Qt.ItemDataRole.UserRole + 4
    StatusRole = QtCore.Qt.ItemDataRole.UserRole + 5
    RiskTierRole = QtCore.Qt.ItemDataRole.UserRole + 6
    EndpointSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 7
    ToolsSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 8
    ToolCountRole = QtCore.Qt.ItemDataRole.UserRole + 9
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 10
    CommandTextRole = QtCore.Qt.ItemDataRole.UserRole + 11
    ArgsTextRole = QtCore.Qt.ItemDataRole.UserRole + 12
    UrlTextRole = QtCore.Qt.ItemDataRole.UserRole + 13
    EnvJsonRole = QtCore.Qt.ItemDataRole.UserRole + 14
    HeadersJsonRole = QtCore.Qt.ItemDataRole.UserRole + 15
    TimeoutSecondsRole = QtCore.Qt.ItemDataRole.UserRole + 16

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[MCPServerListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of configured MCP servers."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.ServerIdRole: QtCore.QByteArray(b"serverId"),
            self.NameRole: QtCore.QByteArray(b"name"),
            self.TransportRole: QtCore.QByteArray(b"transport"),
            self.EnabledRole: QtCore.QByteArray(b"enabled"),
            self.StatusRole: QtCore.QByteArray(b"status"),
            self.RiskTierRole: QtCore.QByteArray(b"riskTier"),
            self.EndpointSummaryRole: QtCore.QByteArray(b"endpointSummary"),
            self.ToolsSummaryRole: QtCore.QByteArray(b"toolsSummary"),
            self.ToolCountRole: QtCore.QByteArray(b"toolCount"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
            self.CommandTextRole: QtCore.QByteArray(b"commandText"),
            self.ArgsTextRole: QtCore.QByteArray(b"argsText"),
            self.UrlTextRole: QtCore.QByteArray(b"urlText"),
            self.EnvJsonRole: QtCore.QByteArray(b"envJson"),
            self.HeadersJsonRole: QtCore.QByteArray(b"headersJson"),
            self.TimeoutSecondsRole: QtCore.QByteArray(b"timeoutSeconds"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        role_map = {
            self.ServerIdRole: item.server_id,
            self.NameRole: item.name,
            self.TransportRole: item.transport,
            self.EnabledRole: item.enabled,
            self.StatusRole: item.status,
            self.RiskTierRole: item.risk_tier,
            self.EndpointSummaryRole: item.endpoint_summary,
            self.ToolsSummaryRole: item.tools_summary,
            self.ToolCountRole: item.tool_count,
            self.ErrorMessageRole: item.error_message,
            self.CommandTextRole: item.command_text,
            self.ArgsTextRole: item.args_text,
            self.UrlTextRole: item.url_text,
            self.EnvJsonRole: item.env_json,
            self.HeadersJsonRole: item.headers_json,
            self.TimeoutSecondsRole: item.timeout_seconds,
        }
        return role_map.get(role)

    def set_items(self, items: list[MCPServerListItem]) -> None:
        """Replace displayed MCP server cards atomically."""
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[MCPServerListItem]:
        """Return shallow copy of displayed MCP server cards."""
        return list(self._items)


class ToolRiskListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for per-tool custom PC control risk rankings."""

    ToolNameRole = QtCore.Qt.ItemDataRole.UserRole + 1
    CategoryRole = QtCore.Qt.ItemDataRole.UserRole + 2
    DefaultTierRole = QtCore.Qt.ItemDataRole.UserRole + 3
    OverrideTierRole = QtCore.Qt.ItemDataRole.UserRole + 4
    EffectiveTierRole = QtCore.Qt.ItemDataRole.UserRole + 5
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 6

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[ToolRiskListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.ToolNameRole: QtCore.QByteArray(b"toolName"),
            self.CategoryRole: QtCore.QByteArray(b"category"),
            self.DefaultTierRole: QtCore.QByteArray(b"defaultTier"),
            self.OverrideTierRole: QtCore.QByteArray(b"overrideTier"),
            self.EffectiveTierRole: QtCore.QByteArray(b"effectiveTier"),
            self.DescriptionRole: QtCore.QByteArray(b"description"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.ToolNameRole: item.tool_name,
            self.CategoryRole: item.category,
            self.DefaultTierRole: item.default_tier,
            self.OverrideTierRole: item.override_tier,
            self.EffectiveTierRole: item.effective_tier,
            self.DescriptionRole: item.description,
        }.get(role)

    def set_items(self, items: list[ToolRiskListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[ToolRiskListItem]:
        return list(self._items)


class MemoryHistoryListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for profile_history revision entries."""

    HistoryIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    FactIdRole = QtCore.Qt.ItemDataRole.UserRole + 2
    CategoryRole = QtCore.Qt.ItemDataRole.UserRole + 3
    KeyRole = QtCore.Qt.ItemDataRole.UserRole + 4
    OldValueRole = QtCore.Qt.ItemDataRole.UserRole + 5
    NewValueRole = QtCore.Qt.ItemDataRole.UserRole + 6
    OldSourceRole = QtCore.Qt.ItemDataRole.UserRole + 7
    NewSourceRole = QtCore.Qt.ItemDataRole.UserRole + 8
    ChangedAtRole = QtCore.Qt.ItemDataRole.UserRole + 9

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[MemoryHistoryListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.HistoryIdRole: QtCore.QByteArray(b"historyId"),
            self.FactIdRole: QtCore.QByteArray(b"factId"),
            self.CategoryRole: QtCore.QByteArray(b"category"),
            self.KeyRole: QtCore.QByteArray(b"factKey"),
            self.OldValueRole: QtCore.QByteArray(b"oldValue"),
            self.NewValueRole: QtCore.QByteArray(b"newValue"),
            self.OldSourceRole: QtCore.QByteArray(b"oldSource"),
            self.NewSourceRole: QtCore.QByteArray(b"newSource"),
            self.ChangedAtRole: QtCore.QByteArray(b"changedAtUtc"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.HistoryIdRole: item.history_id,
            self.FactIdRole: item.fact_id,
            self.CategoryRole: item.category,
            self.KeyRole: item.key,
            self.OldValueRole: item.old_value,
            self.NewValueRole: item.new_value,
            self.OldSourceRole: item.old_source,
            self.NewSourceRole: item.new_source,
            self.ChangedAtRole: item.changed_at_utc,
        }.get(role)

    def set_items(self, items: list[MemoryHistoryListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[MemoryHistoryListItem]:
        return list(self._items)


class GalleryPresetListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for curated App Connector Gallery presets."""

    PresetIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    KindRole = QtCore.Qt.ItemDataRole.UserRole + 3
    CategoryRole = QtCore.Qt.ItemDataRole.UserRole + 4
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 5
    DocsHintRole = QtCore.Qt.ItemDataRole.UserRole + 6
    EnabledRole = QtCore.Qt.ItemDataRole.UserRole + 7
    ConfiguredRole = QtCore.Qt.ItemDataRole.UserRole + 8
    MissingSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 9
    SecretFieldsJsonRole = QtCore.Qt.ItemDataRole.UserRole + 10
    SupportsOAuthRole = QtCore.Qt.ItemDataRole.UserRole + 11
    OAuthConnectedRole = QtCore.Qt.ItemDataRole.UserRole + 12
    ToolsSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 13
    ToolCountRole = QtCore.Qt.ItemDataRole.UserRole + 14
    McpServerIdRole = QtCore.Qt.ItemDataRole.UserRole + 15
    McpInstalledRole = QtCore.Qt.ItemDataRole.UserRole + 16
    McpStatusRole = QtCore.Qt.ItemDataRole.UserRole + 17
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 18

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[GalleryPresetListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.PresetIdRole: QtCore.QByteArray(b"presetId"),
            self.NameRole: QtCore.QByteArray(b"name"),
            self.KindRole: QtCore.QByteArray(b"kind"),
            self.CategoryRole: QtCore.QByteArray(b"category"),
            self.DescriptionRole: QtCore.QByteArray(b"description"),
            self.DocsHintRole: QtCore.QByteArray(b"docsHint"),
            self.EnabledRole: QtCore.QByteArray(b"enabled"),
            self.ConfiguredRole: QtCore.QByteArray(b"configured"),
            self.MissingSummaryRole: QtCore.QByteArray(b"missingSummary"),
            self.SecretFieldsJsonRole: QtCore.QByteArray(b"secretFieldsJson"),
            self.SupportsOAuthRole: QtCore.QByteArray(b"supportsOAuth"),
            self.OAuthConnectedRole: QtCore.QByteArray(b"oauthConnected"),
            self.ToolsSummaryRole: QtCore.QByteArray(b"toolsSummary"),
            self.ToolCountRole: QtCore.QByteArray(b"toolCount"),
            self.McpServerIdRole: QtCore.QByteArray(b"mcpServerId"),
            self.McpInstalledRole: QtCore.QByteArray(b"mcpInstalled"),
            self.McpStatusRole: QtCore.QByteArray(b"mcpStatus"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.PresetIdRole: item.preset_id,
            self.NameRole: item.name,
            self.KindRole: item.kind,
            self.CategoryRole: item.category,
            self.DescriptionRole: item.description,
            self.DocsHintRole: item.docs_hint,
            self.EnabledRole: item.enabled,
            self.ConfiguredRole: item.configured,
            self.MissingSummaryRole: item.missing_summary,
            self.SecretFieldsJsonRole: item.secret_fields_json,
            self.SupportsOAuthRole: item.supports_oauth,
            self.OAuthConnectedRole: item.oauth_connected,
            self.ToolsSummaryRole: item.tools_summary,
            self.ToolCountRole: item.tool_count,
            self.McpServerIdRole: item.mcp_server_id,
            self.McpInstalledRole: item.mcp_installed,
            self.McpStatusRole: item.mcp_status,
            self.ErrorMessageRole: item.error_message,
        }.get(role)

    def set_items(self, items: list[GalleryPresetListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[GalleryPresetListItem]:
        return list(self._items)


class CustomConnectorListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for declarative Custom REST/Webhook connectors."""

    ConnectorIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 3
    BaseUrlRole = QtCore.Qt.ItemDataRole.UserRole + 4
    EnabledRole = QtCore.Qt.ItemDataRole.UserRole + 5
    AllowLocalRole = QtCore.Qt.ItemDataRole.UserRole + 6
    RiskTierRole = QtCore.Qt.ItemDataRole.UserRole + 7
    SecretKeysSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 8
    MissingSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 9
    ActionsCountRole = QtCore.Qt.ItemDataRole.UserRole + 10
    ToolsSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 11
    ToolCountRole = QtCore.Qt.ItemDataRole.UserRole + 12
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 13
    ConfigJsonRole = QtCore.Qt.ItemDataRole.UserRole + 14

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[CustomConnectorListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.ConnectorIdRole: QtCore.QByteArray(b"connectorId"),
            self.NameRole: QtCore.QByteArray(b"name"),
            self.DescriptionRole: QtCore.QByteArray(b"description"),
            self.BaseUrlRole: QtCore.QByteArray(b"baseUrl"),
            self.EnabledRole: QtCore.QByteArray(b"enabled"),
            self.AllowLocalRole: QtCore.QByteArray(b"allowLocal"),
            self.RiskTierRole: QtCore.QByteArray(b"riskTier"),
            self.SecretKeysSummaryRole: QtCore.QByteArray(b"secretKeysSummary"),
            self.MissingSummaryRole: QtCore.QByteArray(b"missingSummary"),
            self.ActionsCountRole: QtCore.QByteArray(b"actionsCount"),
            self.ToolsSummaryRole: QtCore.QByteArray(b"toolsSummary"),
            self.ToolCountRole: QtCore.QByteArray(b"toolCount"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
            self.ConfigJsonRole: QtCore.QByteArray(b"configJson"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.ConnectorIdRole: item.connector_id,
            self.NameRole: item.name,
            self.DescriptionRole: item.description,
            self.BaseUrlRole: item.base_url,
            self.EnabledRole: item.enabled,
            self.AllowLocalRole: item.allow_local,
            self.RiskTierRole: item.risk_tier,
            self.SecretKeysSummaryRole: item.secret_keys_summary,
            self.MissingSummaryRole: item.missing_summary,
            self.ActionsCountRole: item.actions_count,
            self.ToolsSummaryRole: item.tools_summary,
            self.ToolCountRole: item.tool_count,
            self.ErrorMessageRole: item.error_message,
            self.ConfigJsonRole: item.config_json,
        }.get(role)

    def set_items(self, items: list[CustomConnectorListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[CustomConnectorListItem]:
        return list(self._items)


class WorkflowListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for configured scheduled routines & event workflows."""

    WorkflowIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    NameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    DescriptionRole = QtCore.Qt.ItemDataRole.UserRole + 3
    EnabledRole = QtCore.Qt.ItemDataRole.UserRole + 4
    AllowUnattendedRole = QtCore.Qt.ItemDataRole.UserRole + 5
    CooldownRole = QtCore.Qt.ItemDataRole.UserRole + 6
    QuietBypassRole = QtCore.Qt.ItemDataRole.UserRole + 7
    TriggerTypeRole = QtCore.Qt.ItemDataRole.UserRole + 8
    TriggerSummaryRole = QtCore.Qt.ItemDataRole.UserRole + 9
    StepsCountRole = QtCore.Qt.ItemDataRole.UserRole + 10
    NextRunLocalRole = QtCore.Qt.ItemDataRole.UserRole + 11
    LastRunUtcRole = QtCore.Qt.ItemDataRole.UserRole + 12
    LastStatusRole = QtCore.Qt.ItemDataRole.UserRole + 13
    ConfigJsonRole = QtCore.Qt.ItemDataRole.UserRole + 14

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[WorkflowListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.WorkflowIdRole: QtCore.QByteArray(b"workflowId"),
            self.NameRole: QtCore.QByteArray(b"name"),
            self.DescriptionRole: QtCore.QByteArray(b"description"),
            self.EnabledRole: QtCore.QByteArray(b"enabled"),
            self.AllowUnattendedRole: QtCore.QByteArray(b"allowUnattendedTier2"),
            self.CooldownRole: QtCore.QByteArray(b"cooldownSeconds"),
            self.QuietBypassRole: QtCore.QByteArray(b"quietHoursBypass"),
            self.TriggerTypeRole: QtCore.QByteArray(b"triggerType"),
            self.TriggerSummaryRole: QtCore.QByteArray(b"triggerSummary"),
            self.StepsCountRole: QtCore.QByteArray(b"stepsCount"),
            self.NextRunLocalRole: QtCore.QByteArray(b"nextRunLocal"),
            self.LastRunUtcRole: QtCore.QByteArray(b"lastRunUtc"),
            self.LastStatusRole: QtCore.QByteArray(b"lastStatus"),
            self.ConfigJsonRole: QtCore.QByteArray(b"configJson"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.WorkflowIdRole: item.workflow_id,
            self.NameRole: item.name,
            self.DescriptionRole: item.description,
            self.EnabledRole: item.enabled,
            self.AllowUnattendedRole: item.allow_unattended_tier2,
            self.CooldownRole: item.cooldown_seconds,
            self.QuietBypassRole: item.quiet_hours_bypass,
            self.TriggerTypeRole: item.trigger_type,
            self.TriggerSummaryRole: item.trigger_summary,
            self.StepsCountRole: item.steps_count,
            self.NextRunLocalRole: item.next_run_local,
            self.LastRunUtcRole: item.last_run_utc,
            self.LastStatusRole: item.last_status,
            self.ConfigJsonRole: item.config_json,
        }.get(role)

    def set_items(self, items: list[WorkflowListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[WorkflowListItem]:
        return list(self._items)


class WorkflowRunListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for workflow execution logs."""

    RunIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    WorkflowIdRole = QtCore.Qt.ItemDataRole.UserRole + 2
    WorkflowNameRole = QtCore.Qt.ItemDataRole.UserRole + 3
    TriggerSourceRole = QtCore.Qt.ItemDataRole.UserRole + 4
    StartedAtUtcRole = QtCore.Qt.ItemDataRole.UserRole + 5
    FinishedAtUtcRole = QtCore.Qt.ItemDataRole.UserRole + 6
    StatusRole = QtCore.Qt.ItemDataRole.UserRole + 7
    SummaryRole = QtCore.Qt.ItemDataRole.UserRole + 8
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 9

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[WorkflowRunListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.RunIdRole: QtCore.QByteArray(b"runId"),
            self.WorkflowIdRole: QtCore.QByteArray(b"workflowId"),
            self.WorkflowNameRole: QtCore.QByteArray(b"workflowName"),
            self.TriggerSourceRole: QtCore.QByteArray(b"triggerSource"),
            self.StartedAtUtcRole: QtCore.QByteArray(b"startedAtUtc"),
            self.FinishedAtUtcRole: QtCore.QByteArray(b"finishedAtUtc"),
            self.StatusRole: QtCore.QByteArray(b"status"),
            self.SummaryRole: QtCore.QByteArray(b"summary"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.RunIdRole: item.run_id,
            self.WorkflowIdRole: item.workflow_id,
            self.WorkflowNameRole: item.workflow_name,
            self.TriggerSourceRole: item.trigger_source,
            self.StartedAtUtcRole: item.started_at_utc,
            self.FinishedAtUtcRole: item.finished_at_utc,
            self.StatusRole: item.status,
            self.SummaryRole: item.summary,
            self.ErrorMessageRole: item.error_message,
        }.get(role)

    def set_items(self, items: list[WorkflowRunListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[WorkflowRunListItem]:
        return list(self._items)


class RagDocumentListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for indexed workspace RAG documents."""

    DocIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    FilenameRole = QtCore.Qt.ItemDataRole.UserRole + 2
    PathRole = QtCore.Qt.ItemDataRole.UserRole + 3
    ExtRole = QtCore.Qt.ItemDataRole.UserRole + 4
    ChunkCountRole = QtCore.Qt.ItemDataRole.UserRole + 5
    StatusRole = QtCore.Qt.ItemDataRole.UserRole + 6
    ErrorMessageRole = QtCore.Qt.ItemDataRole.UserRole + 7
    IndexedAtUtcRole = QtCore.Qt.ItemDataRole.UserRole + 8

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[RagDocumentListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.DocIdRole: QtCore.QByteArray(b"docId"),
            self.FilenameRole: QtCore.QByteArray(b"filename"),
            self.PathRole: QtCore.QByteArray(b"path"),
            self.ExtRole: QtCore.QByteArray(b"ext"),
            self.ChunkCountRole: QtCore.QByteArray(b"chunkCount"),
            self.StatusRole: QtCore.QByteArray(b"status"),
            self.ErrorMessageRole: QtCore.QByteArray(b"errorMessage"),
            self.IndexedAtUtcRole: QtCore.QByteArray(b"indexedAtUtc"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.DocIdRole: item.doc_id,
            self.FilenameRole: item.filename,
            self.PathRole: item.path,
            self.ExtRole: item.ext,
            self.ChunkCountRole: item.chunk_count,
            self.StatusRole: item.status,
            self.ErrorMessageRole: item.error_message,
            self.IndexedAtUtcRole: item.indexed_at_utc,
        }.get(role)

    def set_items(self, items: list[RagDocumentListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[RagDocumentListItem]:
        return list(self._items)


class RagMatchListModel(QtCore.QAbstractListModel):
    """Reactive Qt list model for cited RAG document search matches."""

    ChunkIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    DocIdRole = QtCore.Qt.ItemDataRole.UserRole + 2
    FilenameRole = QtCore.Qt.ItemDataRole.UserRole + 3
    PathRole = QtCore.Qt.ItemDataRole.UserRole + 4
    SectionLabelRole = QtCore.Qt.ItemDataRole.UserRole + 5
    PageNumberRole = QtCore.Qt.ItemDataRole.UserRole + 6
    SnippetRole = QtCore.Qt.ItemDataRole.UserRole + 7
    ScoreRole = QtCore.Qt.ItemDataRole.UserRole + 8
    CitationRole = QtCore.Qt.ItemDataRole.UserRole + 9

    countChanged = QtCore.Signal()

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[RagMatchListItem] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, QtCore.QByteArray]:
        return {
            self.ChunkIdRole: QtCore.QByteArray(b"chunkId"),
            self.DocIdRole: QtCore.QByteArray(b"docId"),
            self.FilenameRole: QtCore.QByteArray(b"filename"),
            self.PathRole: QtCore.QByteArray(b"path"),
            self.SectionLabelRole: QtCore.QByteArray(b"sectionLabel"),
            self.PageNumberRole: QtCore.QByteArray(b"pageNumber"),
            self.SnippetRole: QtCore.QByteArray(b"snippet"),
            self.ScoreRole: QtCore.QByteArray(b"score"),
            self.CitationRole: QtCore.QByteArray(b"citation"),
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        return {
            self.ChunkIdRole: item.chunk_id,
            self.DocIdRole: item.doc_id,
            self.FilenameRole: item.filename,
            self.PathRole: item.path,
            self.SectionLabelRole: item.section_label,
            self.PageNumberRole: item.page_number,
            self.SnippetRole: item.snippet,
            self.ScoreRole: item.score,
            self.CitationRole: item.citation,
        }.get(role)

    def set_items(self, items: list[RagMatchListItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()
        self.countChanged.emit()

    def items(self) -> list[RagMatchListItem]:
        return list(self._items)
