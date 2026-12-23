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
