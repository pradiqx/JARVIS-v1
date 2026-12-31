"""Virtualized Qt QAbstractListModel classes for ultra-low-latency Native UI rendering."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from PySide6 import QtCore

_INVALID_INDEX = QtCore.QModelIndex()


@dataclass
class TranscriptEntry:
    """Single conversation bubble or activity line in ConversationPanel.qml."""

    item_id: int
    speaker: str
    text: str
    language: str
    timestamp: str
    is_final: bool
    kind: str = "chat"
    meta: str = ""
    card_type: str = ""
    card_json: str = ""
    verification: str = ""


class TranscriptListModel(QtCore.QAbstractListModel):
    """QAbstractListModel supporting in-place streaming updates and Tamil/Tanglish UTF-8."""

    ItemIdRole = QtCore.Qt.ItemDataRole.UserRole + 1
    SpeakerRole = QtCore.Qt.ItemDataRole.UserRole + 2
    TextRole = QtCore.Qt.ItemDataRole.UserRole + 3
    LanguageRole = QtCore.Qt.ItemDataRole.UserRole + 4
    TimestampRole = QtCore.Qt.ItemDataRole.UserRole + 5
    IsFinalRole = QtCore.Qt.ItemDataRole.UserRole + 6
    KindRole = QtCore.Qt.ItemDataRole.UserRole + 7
    MetaRole = QtCore.Qt.ItemDataRole.UserRole + 8
    CardTypeRole = QtCore.Qt.ItemDataRole.UserRole + 9
    CardJsonRole = QtCore.Qt.ItemDataRole.UserRole + 10
    VerificationRole = QtCore.Qt.ItemDataRole.UserRole + 11

    countChanged = QtCore.Signal()

    def __init__(self, max_entries: int = 200, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._max_entries = max(20, max_entries)
        self._items: list[TranscriptEntry] = []
        self._next_id = 1
        self._streaming_row_by_speaker: dict[str, int] = {}

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of entries currently held."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, bytes]:
        return {
            self.ItemIdRole: b"itemId",
            self.SpeakerRole: b"speaker",
            self.TextRole: b"messageText",
            self.LanguageRole: b"language",
            self.TimestampRole: b"timestamp",
            self.IsFinalRole: b"isFinal",
            self.KindRole: b"kind",
            self.MetaRole: b"meta",
            self.CardTypeRole: b"cardType",
            self.CardJsonRole: b"cardJson",
            self.VerificationRole: b"verification",
        }

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        entry = self._items[index.row()]
        return {
            self.ItemIdRole: entry.item_id,
            self.SpeakerRole: entry.speaker,
            self.TextRole: entry.text,
            self.LanguageRole: entry.language,
            self.TimestampRole: entry.timestamp,
            self.IsFinalRole: entry.is_final,
            self.KindRole: entry.kind,
            self.MetaRole: entry.meta,
            self.CardTypeRole: entry.card_type,
            self.CardJsonRole: entry.card_json,
            self.VerificationRole: entry.verification,
        }.get(role)

    def add_transcript(
        self,
        *,
        speaker: str,
        text: str,
        language: str = "adaptive",
        is_final: bool = True,
        verification: str = "",
    ) -> None:
        """Append or smoothly update an in-flight streaming transcript bubble."""
        now_label = datetime.now().strftime("%H:%M")
        existing_row = self._streaming_row_by_speaker.get(speaker)

        if existing_row is not None and 0 <= existing_row < len(self._items):
            entry = self._items[existing_row]
            if not is_final:
                entry.text = f"{entry.text}{text}"
                entry.language = language
                idx = self.index(existing_row, 0)
                self.dataChanged.emit(idx, idx, [self.TextRole, self.LanguageRole])
                return

            if text:
                entry.text = text
            entry.language = language
            entry.verification = verification
            entry.timestamp = now_label
            entry.is_final = True
            self._streaming_row_by_speaker.pop(speaker, None)
            idx = self.index(existing_row, 0)
            self.dataChanged.emit(
                idx,
                idx,
                [
                    self.TextRole,
                    self.LanguageRole,
                    self.VerificationRole,
                    self.TimestampRole,
                    self.IsFinalRole,
                ],
            )
            return

        new_entry = TranscriptEntry(
            item_id=self._next_id,
            speaker=speaker,
            text=text,
            language=language,
            timestamp=now_label,
            is_final=is_final,
            kind="chat",
            verification=verification,
        )
        self._next_id += 1
        row = len(self._items)
        self.beginInsertRows(QtCore.QModelIndex(), row, row)
        self._items.append(new_entry)
        self.endInsertRows()

        if not is_final:
            self._streaming_row_by_speaker[speaker] = row
        self._trim_overflow()
        self.countChanged.emit()

    def add_system_note(
        self,
        *,
        speaker: str,
        text: str,
        kind: str = "system",
        meta: str = "",
        card_type: str = "",
        card_json: str = "",
    ) -> None:
        """Insert a non-streaming system/tool/alert card line."""
        entry = TranscriptEntry(
            item_id=self._next_id,
            speaker=speaker,
            text=text,
            language="",
            timestamp=datetime.now().strftime("%H:%M"),
            is_final=True,
            kind=kind,
            meta=meta,
            card_type=card_type,
            card_json=card_json,
        )
        self._next_id += 1
        row = len(self._items)
        self.beginInsertRows(QtCore.QModelIndex(), row, row)
        self._items.append(entry)
        self.endInsertRows()
        self._trim_overflow()
        self.countChanged.emit()

    def add_rich_card(
        self,
        *,
        tool_name: str,
        card_type: str,
        card_json: str,
        summary_text: str,
    ) -> None:
        """Insert an interactive rich tool result card into the conversation feed."""
        self.add_system_note(
            speaker="jarvis",
            text=summary_text,
            kind="card",
            meta=tool_name,
            card_type=card_type,
            card_json=card_json,
        )

    def clear_all(self) -> None:
        """Remove all conversation history entries from view."""
        self.beginResetModel()
        self._items.clear()
        self._streaming_row_by_speaker.clear()
        self.endResetModel()
        self.countChanged.emit()

    def _trim_overflow(self) -> None:
        excess = len(self._items) - self._max_entries
        if excess <= 0:
            return
        self.beginRemoveRows(QtCore.QModelIndex(), 0, excess - 1)
        del self._items[:excess]
        self.endRemoveRows()

        updated: dict[str, int] = {}
        for spk, idx in self._streaming_row_by_speaker.items():
            shifted = idx - excess
            if shifted >= 0:
                updated[spk] = shifted
        self._streaming_row_by_speaker = updated

    def entries(self) -> list[TranscriptEntry]:
        """Return shallow snapshot list for automated unit tests."""
        return list(self._items)


class RecordListModel(QtCore.QAbstractListModel):
    """Reusable virtualized list model exposing named QML roles from homogeneous dicts."""

    countChanged = QtCore.Signal()

    def __init__(self, fields: Iterable[str], parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._fields = tuple(fields)
        self._roles: dict[int, bytes] = {
            QtCore.Qt.ItemDataRole.UserRole + 1 + idx: name.encode("utf-8")
            for idx, name in enumerate(self._fields)
        }
        self._role_to_key: dict[int, str] = {
            QtCore.Qt.ItemDataRole.UserRole + 1 + idx: name for idx, name in enumerate(self._fields)
        }
        self._items: list[dict[str, Any]] = []

    @QtCore.Property(int, notify=countChanged)
    def count(self) -> int:
        """Number of items currently in the model."""
        return len(self._items)

    def rowCount(
        self, parent: QtCore.QModelIndex | QtCore.QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def roleNames(self) -> dict[int, bytes]:
        return dict(self._roles)

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        key = self._role_to_key.get(role)
        if key is None:
            return None
        return self._items[index.row()].get(key)

    def set_items(self, rows: list[dict[str, Any]]) -> None:
        """Replace all items cleanly using Qt beginResetModel / endResetModel."""
        self.beginResetModel()
        self._items = [dict(r) for r in rows]
        self.endResetModel()
        self.countChanged.emit()

    @QtCore.Slot(int, result="QVariantMap")
    def getRow(self, row_index: int) -> dict[str, Any]:
        """Return row dictionary at index cleanly to QML."""
        if 0 <= row_index < len(self._items):
            return dict(self._items[row_index])
        return {}

    def items(self) -> list[dict[str, Any]]:
        """Return copy of raw dict rows for testing."""
        return [dict(r) for r in self._items]
