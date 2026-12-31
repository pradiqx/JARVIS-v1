import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import "."

Rectangle {
    id: overlay
    anchors.fill: parent
    color: Tokens.bgScrim
    visible: false
    z: 96

    property string heading: "Confirm action"
    property string message: ""
    property string confirmLabel: "Confirm"
    property bool destructive: true
    property var onConfirmed: null

    function ask(title, body, label, isDanger, callback) {
        heading = title || "Confirm action"
        message = body || ""
        confirmLabel = label || "Confirm"
        destructive = (isDanger !== undefined) ? Boolean(isDanger) : true
        onConfirmed = callback || null
        visible = true
        cancelBtn.forceActiveFocus()
    }

    function closeModal() {
        visible = false
        onConfirmed = null
    }

    function accept() {
        var cb = onConfirmed
        closeModal()
        if (typeof cb === "function") cb()
    }

    Keys.onEscapePressed: overlay.closeModal()

    MouseArea {
        anchors.fill: parent
        onClicked: overlay.closeModal()
    }

    Rectangle {
        id: shadowBase
        anchors.fill: dlg
        radius: Tokens.radiusXl
        color: Tokens.bgElevated
        visible: false
    }

    MultiEffect {
        source: shadowBase
        anchors.fill: dlg
        shadowEnabled: true
        shadowColor: Tokens.shadowColor
        shadowBlur: 0.65
        shadowVerticalOffset: 8
    }

    Rectangle {
        id: dlg
        width: Math.min(parent.width - 48, 440)
        implicitHeight: col.implicitHeight + 36
        anchors.centerIn: parent
        radius: Tokens.radiusXl
        color: Tokens.bgElevated
        border.width: 1
        border.color: overlay.destructive ? Tokens.danger : Tokens.borderStrong

        MouseArea {
            anchors.fill: parent
            onClicked: {}
        }

        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.margins: 18
            spacing: Tokens.spaceMd

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                Rectangle {
                    width: 28
                    height: 28
                    radius: Tokens.radiusMd
                    color: overlay.destructive ? Tokens.dangerSoft : Tokens.accentSoft

                    StudioIcon {
                        anchors.centerIn: parent
                        name: overlay.destructive ? "alert" : "shield"
                        size: 15
                        color: overlay.destructive ? Tokens.danger : Tokens.accent
                    }
                }

                Text {
                    Layout.fillWidth: true
                    text: overlay.heading
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                    wrapMode: Text.WordWrap
                }
            }

            Text {
                Layout.fillWidth: true
                text: overlay.message
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontSm
                color: Tokens.textSecondary
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                Item { Layout.fillWidth: true }

                StudioButton {
                    id: cancelBtn
                    text: "Cancel"
                    variant: "secondary"
                    compact: true
                    onClicked: overlay.closeModal()
                }

                StudioButton {
                    text: overlay.confirmLabel
                    variant: overlay.destructive ? "danger" : "primary"
                    compact: true
                    onClicked: overlay.accept()
                }
            }
        }
    }
}
