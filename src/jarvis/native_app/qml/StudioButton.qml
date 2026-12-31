import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Button {
    id: btn
    // variant: "primary" | "secondary" | "ghost" | "danger" | "soft_danger"
    property string variant: "secondary"
    property bool compact: false
    property string iconName: ""
    property string badgeText: ""

    readonly property bool iconOnly: text.length === 0 && iconName.length > 0
    readonly property color fgColor: {
        if (!btn.enabled) return Tokens.textMuted
        if (btn.variant === "primary") return Tokens.accentTextOnSolid
        if (btn.variant === "danger") return "#FFFFFF"
        if (btn.variant === "soft_danger") return (btn.hovered || btn.down) ? "#FFFFFF" : Tokens.danger
        return Tokens.textPrimary
    }

    implicitHeight: compact ? 32 : 38
    implicitWidth: iconOnly
        ? implicitHeight
        : Math.max(compact ? 64 : 84, innerRow.implicitWidth + (compact ? 22 : 28))
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: btn.text.length > 0 ? btn.text : (btn.ToolTip.text.length > 0 ? btn.ToolTip.text : btn.iconName)

    background: Rectangle {
        radius: Tokens.radiusMd
        color: {
            if (!btn.enabled) return Tokens.bgMuted
            if (btn.variant === "primary") {
                return btn.down ? Tokens.accentHover : (btn.hovered ? Tokens.accentHover : Tokens.accent)
            }
            if (btn.variant === "danger") {
                if (btn.down) return "#7F1D1D"
                return btn.hovered ? "#991B1B" : "#B91C1C"
            }
            if (btn.variant === "soft_danger") {
                if (btn.down) return "#7F1D1D"
                return btn.hovered ? "#B91C1C" : Tokens.dangerSoft
            }
            if (btn.variant === "ghost") {
                if (btn.down) return Tokens.bgHover
                return btn.hovered ? Tokens.bgMuted : "transparent"
            }
            return btn.down ? Tokens.bgMuted : (btn.hovered ? Tokens.bgHover : Tokens.bgSurface)
        }
        border.width: btn.visualFocus ? 2 : (btn.variant === "ghost" ? 0 : 1)
        border.color: {
            if (btn.visualFocus) return Tokens.borderFocus
            if (!btn.enabled) return Tokens.border
            if (btn.variant === "primary") return Tokens.accent
            if (btn.variant === "danger" || btn.variant === "soft_danger") return Tokens.danger
            return Tokens.borderStrong
        }

        Behavior on color { ColorAnimation { duration: Tokens.animFast } }
        Behavior on border.color { ColorAnimation { duration: Tokens.animFast } }
    }

    contentItem: Item {
        implicitWidth: innerRow.implicitWidth
        implicitHeight: innerRow.implicitHeight

        RowLayout {
            id: innerRow
            anchors.centerIn: parent
            spacing: 6

            StudioIcon {
                visible: btn.iconName.length > 0
                name: btn.iconName
                size: btn.compact ? 14 : 15
                color: btn.fgColor
            }

            Text {
                visible: btn.text.length > 0
                text: btn.text
                font.family: Tokens.fontFamily
                font.pixelSize: btn.compact ? Tokens.fontXs : Tokens.fontSm
                font.weight: (btn.variant === "primary" || btn.variant === "danger") ? Font.DemiBold : Font.Medium
                color: btn.fgColor
                elide: Text.ElideRight
            }

            Rectangle {
                visible: btn.badgeText.length > 0
                radius: Tokens.radiusFull
                color: (btn.variant === "primary" || btn.variant === "danger") ? "#33FFFFFF" : Tokens.accentSoft
                implicitWidth: bTxt.implicitWidth + 10
                implicitHeight: 17

                Text {
                    id: bTxt
                    anchors.centerIn: parent
                    text: btn.badgeText
                    font.family: Tokens.monoFamily
                    font.pixelSize: Tokens.font2Xs
                    font.weight: Font.DemiBold
                    color: btn.variant === "primary"
                        ? Tokens.accentTextOnSolid
                        : (btn.variant === "danger" ? "#FFFFFF" : Tokens.accent)
                }
            }
        }
    }
}
