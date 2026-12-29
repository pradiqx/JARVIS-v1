import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import "."

ComboBox {
    id: combo
    implicitHeight: 38
    implicitWidth: 200
    hoverEnabled: true
    font.family: Tokens.fontFamily
    font.pixelSize: Tokens.fontSm

    background: Rectangle {
        radius: Tokens.radiusMd
        color: combo.hovered || combo.activeFocus ? Tokens.bgSurface : Tokens.bgMuted
        border.width: combo.activeFocus ? 2 : 1
        border.color: combo.activeFocus ? Tokens.borderFocus : (combo.hovered ? Tokens.borderStrong : Tokens.border)

        Behavior on color { ColorAnimation { duration: Tokens.animFast } }
        Behavior on border.color { ColorAnimation { duration: Tokens.animFast } }
    }

    contentItem: Text {
        leftPadding: 12
        rightPadding: 30
        text: combo.displayText
        font: combo.font
        color: Tokens.textPrimary
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: StudioIcon {
        x: combo.width - width - 10
        y: combo.topPadding + (combo.availableHeight - height) / 2
        name: "chevron_down"
        size: 14
        color: Tokens.textSecondary
    }

    delegate: ItemDelegate {
        width: combo.width - 8
        height: 34
        highlighted: combo.highlightedIndex === index
        contentItem: Text {
            leftPadding: 8
            text: modelData
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.fontSm
            color: highlighted ? Tokens.accentTextOnSolid : Tokens.textPrimary
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            color: highlighted ? Tokens.accent : (hovered ? Tokens.bgHover : Tokens.bgSurface)
            radius: Tokens.radiusSm
        }
    }

    popup: Popup {
        y: combo.height + 4
        width: combo.width
        implicitHeight: Math.min(contentItem.implicitHeight + 10, 260)
        padding: 4
        background: Item {
            Rectangle {
                id: popShadowSrc
                anchors.fill: popBg
                radius: Tokens.radiusMd
                color: Tokens.bgElevated
                visible: false
            }
            MultiEffect {
                source: popShadowSrc
                anchors.fill: popBg
                shadowEnabled: true
                shadowColor: Tokens.shadowColor
                shadowBlur: 0.5
                shadowVerticalOffset: 4
            }
            Rectangle {
                id: popBg
                anchors.fill: parent
                color: Tokens.bgElevated
                radius: Tokens.radiusMd
                border.width: 1
                border.color: Tokens.borderStrong
            }
        }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: combo.popup.visible ? combo.delegateModel : null
            currentIndex: combo.highlightedIndex
            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AsNeeded
                width: 6
            }
        }
    }
}
