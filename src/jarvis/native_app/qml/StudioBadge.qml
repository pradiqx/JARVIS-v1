import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: badge
    property string text: ""
    // tone: "neutral" | "accent" | "success" | "warning" | "danger" | "info"
    property string tone: "neutral"
    property bool showDot: false
    property string iconName: ""

    radius: Tokens.radiusFull
    implicitHeight: 24
    implicitWidth: row.implicitWidth + 18
    color: {
        if (tone === "accent") return Tokens.accentSoft
        if (tone === "success") return Tokens.successSoft
        if (tone === "warning") return Tokens.warningSoft
        if (tone === "danger") return Tokens.dangerSoft
        if (tone === "info") return Tokens.infoSoft
        return Tokens.bgMuted
    }
    border.width: 1
    border.color: {
        if (tone === "accent") return Tokens.accentBorder
        if (tone === "success") return Tokens.success
        if (tone === "warning") return Tokens.warning
        if (tone === "danger") return Tokens.danger
        if (tone === "info") return Tokens.info
        return Tokens.border
    }

    RowLayout {
        id: row
        anchors.centerIn: parent
        spacing: 5

        Rectangle {
            visible: badge.showDot
            width: 7
            height: 7
            radius: 4
            color: textItem.color
        }

        StudioIcon {
            visible: !badge.showDot && badge.iconName.length > 0
            name: badge.iconName
            size: 12
            color: textItem.color
        }

        Text {
            id: textItem
            text: badge.text
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.fontXs
            font.weight: Font.Medium
            color: {
                if (badge.tone === "accent") return Tokens.accent
                if (badge.tone === "success") return Tokens.success
                if (badge.tone === "warning") return Tokens.warning
                if (badge.tone === "danger") return Tokens.danger
                if (badge.tone === "info") return Tokens.info
                return Tokens.textSecondary
            }
        }
    }
}
