import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: card
    property string cardType: ""
    property string cardJson: ""
    property string toolName: ""

    readonly property var parsed: {
        if (!cardJson || cardJson.length === 0) return ({})
        try { return JSON.parse(cardJson) } catch (e) { return ({}) }
    }

    readonly property string cardIcon: {
        if (cardType === "weather") return "sun"
        if (cardType === "timer_task") return "clock"
        if (cardType === "email") return "mail"
        if (cardType === "rag") return "book"
        if (cardType === "ocr") return "monitor"
        if (cardType === "system") return "cpu"
        return "globe"
    }

    readonly property string cardHeading: {
        if (cardType === "weather") return "Weather Snapshot"
        if (cardType === "timer_task") return "Timer / Task Updated"
        if (cardType === "email") return "Gmail Summary"
        if (cardType === "rag") return "Knowledge Matches"
        if (cardType === "ocr") return "Screen Text Capture (OCR)"
        if (cardType === "system") return "PC Performance"
        return "Web Summary"
    }

    readonly property string primaryLine: {
        var d = parsed || {}
        if (cardType === "weather") {
            var loc = d.location || "Current City"
            var temp = d.temperature_c !== undefined ? (d.temperature_c + " C") : ""
            var cond = d.condition || d.summary || ""
            return [loc, temp, cond].filter(function(x) { return String(x).length > 0 }).join(" · ")
        }
        if (cardType === "timer_task") {
            var title = d.title || d.label || d.content || "Item saved"
            var whenStr = d.duration_minutes ? (d.duration_minutes + " min") : (d.trigger_at ? String(d.trigger_at) : "")
            return whenStr ? (title + " (" + whenStr + ")") : String(title)
        }
        if (cardType === "rag") {
            var cnt = d.count !== undefined ? d.count : 0
            return cnt + " cited excerpt(s) matching \"" + (d.query || "") + "\""
        }
        if (cardType === "ocr") {
            var win = d.window_title || d.target || "Screen"
            var chars = d.char_count !== undefined ? d.char_count : 0
            return win + " · " + chars + " characters extracted"
        }
        if (cardType === "system") {
            var cpu = d.cpu_percent !== undefined ? ("CPU " + d.cpu_percent + "%") : ""
            var ram = d.ram_percent !== undefined ? ("RAM " + d.ram_percent + "%") : ""
            return [cpu, ram].filter(function(x) { return x.length > 0 }).join(" · ") || "Telemetry collected"
        }
        if (cardType === "email") {
            var subj = d.subject || ""
            var fromStr = d.from || ""
            if (subj || fromStr) return [fromStr, subj].filter(function(x) { return x.length > 0 }).join(" — ")
            return d.count !== undefined ? (d.count + " message(s)") : "Gmail updated"
        }
        return d.query || d.url || d.title || "Structured result"
    }

    readonly property string detailSnippet: {
        var d = parsed || {}
        if (cardType === "rag" && Array.isArray(d.matches) && d.matches.length > 0) {
            var m = d.matches[0]
            return (m.citation ? ("[" + m.citation + "] ") : "") + String(m.content || "").slice(0, 140)
        }
        if (cardType === "ocr" && d.text) return String(d.text).slice(0, 160)
        if (cardType === "weather" && d.humidity_percent !== undefined) {
            return "Humidity " + d.humidity_percent + "% · Wind " + (d.wind_kph || 0) + " km/h"
        }
        return ""
    }

    implicitHeight: cardCol.implicitHeight + 16
    radius: Tokens.radiusMd
    color: Tokens.bgSurface
    border.width: 1
    border.color: Tokens.accentBorder

    ColumnLayout {
        id: cardCol
        anchors.fill: parent
        anchors.margins: 8
        spacing: 4

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            StudioIcon { name: card.cardIcon; size: 14; color: Tokens.accent }
            Text {
                Layout.fillWidth: true
                text: card.cardHeading
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontXs
                font.weight: Font.DemiBold
                color: Tokens.accent
                elide: Text.ElideRight
            }
            StudioButton {
                text: "Open"
                compact: true
                variant: "ghost"
                onClicked: { if (jarvisBridge) jarvisBridge.openRichCardSection(card.cardType) }
            }
            StudioButton {
                iconName: "copy"
                compact: true
                variant: "ghost"
                ToolTip.visible: hovered
                ToolTip.text: "Copy JSON result"
                onClicked: { if (jarvisBridge) jarvisBridge.writeClipboard(card.cardJson) }
            }
        }

        Text {
            Layout.fillWidth: true
            text: card.primaryLine
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.fontSm
            font.weight: Font.Medium
            color: Tokens.textPrimary
            wrapMode: Text.WordWrap
        }

        Text {
            visible: card.detailSnippet.length > 0
            Layout.fillWidth: true
            text: card.detailSnippet
            font.family: Tokens.monoFamily
            font.pixelSize: Tokens.font2Xs
            color: Tokens.textSecondary
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
        }
    }
}
