import QtQuick
import QtQuick.Controls
import "."

Rectangle {
    id: root
    property alias text: area.text
    property alias placeholderText: area.placeholderText
    property alias readOnly: area.readOnly
    property bool monospace: false
    property int minHeight: 120

    implicitHeight: minHeight
    radius: Tokens.radiusMd
    color: area.readOnly ? Tokens.bgSubtle : Tokens.bgMuted
    border.width: area.activeFocus ? 2 : 1
    border.color: area.activeFocus ? Tokens.borderFocus : Tokens.border

    Behavior on border.color { ColorAnimation { duration: Tokens.animFast } }

    ScrollView {
        anchors.fill: parent
        anchors.margins: 8
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 6
        }

        TextArea {
            id: area
            font.family: root.monospace ? Tokens.monoFamily : Tokens.fontFamily
            font.pixelSize: root.monospace ? Tokens.fontXs : Tokens.fontSm
            color: Tokens.textPrimary
            placeholderTextColor: Tokens.textMuted
            selectedTextColor: Tokens.accentTextOnSolid
            selectionColor: Tokens.accent
            wrapMode: TextEdit.Wrap
            background: Item {}
        }
    }
}
