import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Window {
    id: orbWin
    width: 410
    height: 60
    flags: Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    color: "transparent"
    visible: jarvisBridge ? jarvisBridge.miniOrbVisible : false
    title: "JARVIS Mini-Orb"

    property point _dragStart: Qt.point(0, 0)

    Rectangle {
        anchors.fill: parent
        radius: 30
        color: Tokens.bgElevated
        border.width: 1
        border.color: (jarvisBridge && jarvisBridge.isListening && !jarvisBridge.muted)
            ? Tokens.accent
            : Tokens.borderStrong

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 10
            anchors.rightMargin: 10
            spacing: 8

            // Drag & Orb Pulse Anchor
            Rectangle {
                width: 34
                height: 34
                radius: 17
                color: Tokens.accentSoft
                border.width: 1
                border.color: Tokens.accentBorder

                StudioIcon {
                    anchors.centerIn: parent
                    name: (jarvisBridge && jarvisBridge.isListening) ? "sparkles" : "moon"
                    size: 16
                    color: Tokens.accent
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.SizeAllCursor
                    onPressed: function(mouse) { orbWin._dragStart = Qt.point(mouse.x, mouse.y) }
                    onPositionChanged: function(mouse) {
                        if (mouse.buttons & Qt.LeftButton) {
                            orbWin.x += mouse.x - orbWin._dragStart.x
                            orbWin.y += mouse.y - orbWin._dragStart.y
                        }
                    }
                    onDoubleClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.setMiniOrbVisible(false)
                            jarvisBridge.showRequested()
                        }
                    }
                }
            }

            VoiceWaveform {
                compact: true
            }

            StudioField {
                id: pillAsk
                Layout.fillWidth: true
                implicitHeight: 34
                placeholderText: "Quick command..."
                onAccepted: {
                    if (jarvisBridge && text.trim().length > 0) {
                        jarvisBridge.sendText(text)
                        text = ""
                    }
                }
            }

            StudioButton {
                iconName: (jarvisBridge && jarvisBridge.muted) ? "mic_off" : "mic"
                variant: (jarvisBridge && jarvisBridge.muted) ? "soft_danger" : "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: (jarvisBridge && jarvisBridge.muted) ? "Unmute Mic" : "Mute Mic"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleMute() }
            }

            StudioButton {
                iconName: "monitor"
                variant: "ghost"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Expand Control Panel"
                onClicked: {
                    if (jarvisBridge) {
                        jarvisBridge.setMiniOrbVisible(false)
                        jarvisBridge.showRequested()
                    }
                }
            }

            StudioButton {
                iconName: "close"
                variant: "ghost"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Hide Mini-Orb"
                onClicked: { if (jarvisBridge) jarvisBridge.setMiniOrbVisible(false) }
            }
        }
    }
}
