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
