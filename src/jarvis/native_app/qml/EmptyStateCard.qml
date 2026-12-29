import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    property string heading: ""
    property string explanation: ""
    property string iconName: "sparkles"
    property string actionLabel: ""
    property string secondaryLabel: ""
    signal primaryTriggered()
    signal secondaryTriggered()

    color: Tokens.bgSubtle
    radius: Tokens.radiusLg
    border.width: 1
    border.color: Tokens.border
    implicitHeight: rowWrap.implicitHeight + 32

    RowLayout {
        id: rowWrap
        anchors.fill: parent
        anchors.margins: 16
        spacing: Tokens.spaceMd

        Rectangle {
            width: 40
            height: 40
            radius: Tokens.radiusMd
            color: Tokens.accentSoft
            border.width: 1
            border.color: Tokens.accentBorder
            Layout.alignment: Qt.AlignTop

            StudioIcon {
                anchors.centerIn: parent
                name: root.iconName
                size: 18
                color: Tokens.accent
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 4

            Text {
                Layout.fillWidth: true
                text: root.heading
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontBase
                font.weight: Font.DemiBold
                color: Tokens.textPrimary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                text: root.explanation
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontSm
                color: Tokens.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.topMargin: 6
                spacing: Tokens.spaceSm
                visible: root.actionLabel.length > 0 || root.secondaryLabel.length > 0

                StudioButton {
                    visible: root.actionLabel.length > 0
                    text: root.actionLabel
                    variant: "primary"
                    compact: true
                    onClicked: root.primaryTriggered()
                }

                StudioButton {
                    visible: root.secondaryLabel.length > 0
                    text: root.secondaryLabel
                    variant: "secondary"
                    compact: true
                    onClicked: root.secondaryTriggered()
                }
            }
        }
    }
}
