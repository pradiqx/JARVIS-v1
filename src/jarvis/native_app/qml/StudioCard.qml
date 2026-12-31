import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: card
    property string title: ""
    property string subtitle: ""
    property string iconName: ""
    property bool compact: false
    default property alias bodyContent: innerCol.data
    property alias headerActions: actionRow.data

    color: Tokens.bgSurface
    radius: Tokens.radiusLg
    border.width: 1
    border.color: Tokens.border
    implicitHeight: mainCol.implicitHeight + (compact ? 28 : 36)

    ColumnLayout {
        id: mainCol
        anchors.fill: parent
        anchors.margins: card.compact ? 14 : 18
        spacing: Tokens.spaceMd

        RowLayout {
            Layout.fillWidth: true
            visible: card.title.length > 0 || card.subtitle.length > 0 || actionRow.children.length > 0
            spacing: Tokens.spaceSm

            Rectangle {
                visible: card.iconName.length > 0
                width: 30
                height: 30
                radius: Tokens.radiusMd
                color: Tokens.accentSoft
                border.width: 1
                border.color: Tokens.accentBorder
                Layout.alignment: Qt.AlignTop

                StudioIcon {
                    anchors.centerIn: parent
                    name: card.iconName
                    size: 15
                    color: Tokens.accent
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2

                Text {
                    Layout.fillWidth: true
                    visible: card.title.length > 0
                    text: card.title
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                    wrapMode: Text.WordWrap
                }

                Text {
                    Layout.fillWidth: true
                    visible: card.subtitle.length > 0
                    text: card.subtitle
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
            }

            RowLayout {
                id: actionRow
                spacing: Tokens.spaceSm
                Layout.alignment: Qt.AlignTop
            }
        }

        ColumnLayout {
            id: innerCol
            Layout.fillWidth: true
            spacing: Tokens.spaceMd
        }
    }
}
