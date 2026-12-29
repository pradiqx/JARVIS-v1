import QtQuick
import QtQuick.Controls
import "."

Row {
    id: root
    property string label: ""
    property string hint: ""
    property bool checked: false
    property bool enabled: true
    signal toggled(bool newValue)

    spacing: Tokens.spaceMd

    Rectangle {
        id: track
        width: 44
        height: 24
        radius: 12
        anchors.verticalCenter: parent.verticalCenter
        color: !root.enabled
            ? Tokens.bgMuted
            : (root.checked ? Tokens.accent : (switchArea.containsMouse ? Tokens.textMuted : Tokens.borderStrong))
        border.width: 1
        border.color: switchArea.activeFocus ? Tokens.borderFocus : "transparent"

        Behavior on color { ColorAnimation { duration: Tokens.animFast } }

        Rectangle {
            id: knob
            width: 18
            height: 18
            radius: 9
            y: 3
            x: root.checked ? 23 : 3
            color: "#FFFFFF"
            Behavior on x { NumberAnimation { duration: Tokens.animFast; easing.type: Easing.OutCubic } }
        }

        MouseArea {
            id: switchArea
            anchors.fill: parent
            enabled: root.enabled
            hoverEnabled: true
            cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            activeFocusOnTab: true
            Keys.onSpacePressed: root.toggled(!root.checked)
            onClicked: root.toggled(!root.checked)
        }
    }

    Column {
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2
        visible: root.label.length > 0 || root.hint.length > 0

        Text {
            visible: root.label.length > 0
            text: root.label
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.fontSm
            font.weight: Font.Medium
            color: root.enabled ? Tokens.textPrimary : Tokens.textMuted
        }

        Text {
            visible: root.hint.length > 0
            text: root.hint
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.fontXs
            color: Tokens.textSecondary
        }
    }
}
