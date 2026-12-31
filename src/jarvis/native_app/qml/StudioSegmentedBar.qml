import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    // items: array of { label: string, icon?: string, badge?: string|int } or strings
    property var items: []
    property int currentIndex: 0
    signal activated(int index)

    color: Tokens.bgMuted
    radius: Tokens.radiusMd
    border.width: 1
    border.color: Tokens.border
    implicitHeight: 40
    implicitWidth: segRow.implicitWidth + 8

    Row {
        id: segRow
        anchors.centerIn: parent
        spacing: 4

        Repeater {
            model: root.items
            delegate: Rectangle {
                required property int index
                required property var modelData
                readonly property string itemLabel: (typeof modelData === "string") ? modelData : (modelData.label || "")
                readonly property string itemIcon: (typeof modelData === "object" && modelData.icon) ? modelData.icon : ""
                readonly property string itemBadge: (typeof modelData === "object" && modelData.badge !== undefined && modelData.badge !== "") ? String(modelData.badge) : ""
                readonly property bool selected: root.currentIndex === index

                height: 32
                width: segItemRow.implicitWidth + 22
                radius: Tokens.radiusSm
                color: selected ? Tokens.bgSurface : (segArea.containsMouse ? Tokens.bgHover : "transparent")
                border.width: activeFocus ? 2 : (selected ? 1 : 0)
                border.color: activeFocus ? Tokens.borderFocus : (selected ? Tokens.borderStrong : "transparent")
                activeFocusOnTab: true
                Accessible.role: Accessible.PageTab
                Accessible.name: itemLabel

                Keys.onSpacePressed: {
                    root.currentIndex = index
                    root.activated(index)
                }
                Keys.onReturnPressed: {
                    root.currentIndex = index
                    root.activated(index)
                }

                Behavior on color { ColorAnimation { duration: Tokens.animFast } }

                RowLayout {
                    id: segItemRow
                    anchors.centerIn: parent
                    spacing: 6

                    StudioIcon {
                        visible: itemIcon.length > 0
                        name: itemIcon
                        size: 14
                        color: selected ? Tokens.accent : Tokens.textSecondary
                    }

                    Text {
                        text: itemLabel
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontSm
                        font.weight: selected ? Font.DemiBold : Font.Medium
                        color: selected ? Tokens.textPrimary : Tokens.textSecondary
                    }

                    Rectangle {
                        visible: itemBadge.length > 0
                        radius: Tokens.radiusFull
                        color: selected ? Tokens.accentSoft : Tokens.bgHover
                        border.width: 1
                        border.color: selected ? Tokens.accentBorder : Tokens.border
                        implicitHeight: 18
                        implicitWidth: badgeTxt.implicitWidth + 10

                        Text {
                            id: badgeTxt
                            anchors.centerIn: parent
                            text: itemBadge
                            font.family: Tokens.monoFamily
                            font.pixelSize: Tokens.font2Xs
                            font.weight: Font.Medium
                            color: selected ? Tokens.accent : Tokens.textSecondary
                        }
                    }
                }

                MouseArea {
                    id: segArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        root.currentIndex = index
                        root.activated(index)
                    }
                }
            }
        }
    }
}
