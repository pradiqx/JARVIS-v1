import QtQuick
import QtQuick.Controls
import "."

TextField {
    id: field
    property string leadingIcon: ""
    property bool clearable: false

    implicitHeight: 38
    font.family: Tokens.fontFamily
    font.pixelSize: Tokens.fontSm
    color: Tokens.textPrimary
    placeholderTextColor: Tokens.textMuted
    selectedTextColor: Tokens.accentTextOnSolid
    selectionColor: Tokens.accent
    verticalAlignment: TextInput.AlignVCenter
    leftPadding: leadingIcon.length > 0 ? 34 : 12
    rightPadding: (clearable && text.length > 0) ? 32 : 12
    Accessible.role: Accessible.EditableText
    Accessible.name: field.placeholderText

    StudioIcon {
        visible: field.leadingIcon.length > 0
        name: field.leadingIcon
        size: 15
        color: field.activeFocus ? Tokens.accent : Tokens.textMuted
        anchors.left: parent.left
        anchors.leftMargin: 11
        anchors.verticalCenter: parent.verticalCenter
    }

    MouseArea {
        id: clearBtn
        visible: field.clearable && field.text.length > 0
        width: 24
        height: 24
        anchors.right: parent.right
        anchors.rightMargin: 6
        anchors.verticalCenter: parent.verticalCenter
        cursorShape: Qt.PointingHandCursor
        hoverEnabled: true
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: "Clear text"
        Keys.onSpacePressed: field.text = ""
        Keys.onReturnPressed: field.text = ""
        onClicked: field.text = ""
        ToolTip.visible: containsMouse
        ToolTip.text: "Clear"

        StudioIcon {
            anchors.centerIn: parent
            name: "close"
            size: 13
            color: clearBtn.containsMouse ? Tokens.textPrimary : Tokens.textMuted
        }
    }

    background: Rectangle {
        radius: Tokens.radiusMd
        color: field.activeFocus ? Tokens.bgSurface : Tokens.bgMuted
        border.width: field.activeFocus ? 2 : 1
        border.color: field.activeFocus ? Tokens.borderFocus : Tokens.border

        Behavior on color { ColorAnimation { duration: Tokens.animFast } }
        Behavior on border.color { ColorAnimation { duration: Tokens.animFast } }
    }
}
