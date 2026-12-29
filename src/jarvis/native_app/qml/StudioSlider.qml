import QtQuick
import QtQuick.Controls
import "."

Slider {
    id: control
    implicitHeight: 28
    implicitWidth: 180
    hoverEnabled: true

    background: Rectangle {
        x: control.leftPadding
        y: control.topPadding + control.availableHeight / 2 - height / 2
        implicitWidth: 180
        implicitHeight: 6
        width: control.availableWidth
        height: implicitHeight
        radius: 3
        color: Tokens.bgMuted
        border.width: 1
        border.color: Tokens.border

        Rectangle {
            width: control.visualPosition * parent.width
            height: parent.height
            radius: 3
            color: control.enabled ? Tokens.accent : Tokens.borderStrong
        }
    }

    handle: Rectangle {
        x: control.leftPadding + control.visualPosition * (control.availableWidth - width)
        y: control.topPadding + control.availableHeight / 2 - height / 2
        implicitWidth: 18
        implicitHeight: 18
        radius: 9
        color: control.pressed ? Tokens.accentHover : Tokens.bgSurface
        border.width: control.pressed || control.hovered || control.activeFocus ? 2 : 1
        border.color: (control.pressed || control.hovered || control.activeFocus) ? Tokens.accent : Tokens.borderStrong

        Behavior on border.color { ColorAnimation { duration: Tokens.animFast } }

        Rectangle {
            anchors.centerIn: parent
            width: 6
            height: 6
            radius: 3
            color: Tokens.accent
            visible: control.hovered || control.pressed
        }
    }
}
