import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: modalRoot

    visible: jarvisBridge.hasPendingConfirmation
    focus: visible
    z: 50

    Keys.onPressed: function(event) {
        if (!modalRoot.visible) return
        if (event.key === Qt.Key_Y || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            jarvisBridge.resolveConfirmation(true)
            event.accepted = true
        } else if (event.key === Qt.Key_N || event.key === Qt.Key_Escape) {
            jarvisBridge.resolveConfirmation(false)
            event.accepted = true
        }
    }

    onVisibleChanged: {
        if (visible) {
            forceActiveFocus()
        }
    }

    readonly property bool isRestricted: jarvisBridge.pendingRiskTier === "restricted"
    readonly property string tierColor: isRestricted ? "#FF5252" : "#FFB300"

    // Backdrop dimming layer capturing stray clicks behind modal
    Rectangle {
        anchors.fill: parent
        radius: 18
        color: "#CC04070D"

        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
        }
    }

    Rectangle {
        id: card
        width: Math.min(parent.width - 36, 460)
        implicitHeight: col.implicitHeight + 28
        anchors.centerIn: parent
        radius: 14
        color: "#F50B111E"
        border.width: 2
        border.color: modalRoot.tierColor

        ColumnLayout {
            id: col
            anchors.fill: parent
            anchors.margins: 14
            spacing: 10

            // Header: Risk tier badge + queue count + countdown seconds
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Rectangle {
                    radius: 6
                    color: modalRoot.isRestricted ? "#42151C" : "#3A280A"
                    border.width: 1
                    border.color: modalRoot.tierColor
                    implicitWidth: tierLbl.implicitWidth + 14
                    implicitHeight: 22

                    Text {
                        id: tierLbl
                        anchors.centerIn: parent
                        text: modalRoot.isRestricted
                              ? ("TIER 3 · RESTRICTED" + (jarvisBridge.pendingTotalSteps > 1
                                 ? (" · STEP " + jarvisBridge.pendingStep + "/" + jarvisBridge.pendingTotalSteps)
                                 : ""))
                              : "TIER 2 · CONFIRM"
                        color: modalRoot.tierColor
                        font.pixelSize: 10
                        font.bold: true
                        font.letterSpacing: 0.7
                    }
                }

                Rectangle {
                    visible: jarvisBridge.pendingCount > 1
                    radius: 6
                    color: "#152538"
                    border.width: 1
                    border.color: "#00E5FF"
                    implicitWidth: queueLbl.implicitWidth + 12
                    implicitHeight: 22

                    Text {
                        id: queueLbl
                        anchors.centerIn: parent
                        text: "1 of " + jarvisBridge.pendingCount + " queued"
                        color: "#7CEEFF"
                        font.pixelSize: 10
                        font.bold: true
                    }
                }

                Item { Layout.fillWidth: true }

                Text {
                    text: jarvisBridge.pendingRemainingSeconds + "s"
                    color: "#FF9E80"
                    font.pixelSize: 12
                    font.bold: true
                }
            }

            Text {
                Layout.fillWidth: true
                text: "Tool: " + jarvisBridge.pendingToolName
                color: "#00E5FF"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 14
                font.bold: true
                elide: Text.ElideRight
            }

            Text {
                Layout.fillWidth: true
                text: jarvisBridge.pendingSummary
                color: "#EAF5FB"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }

            Rectangle {
                Layout.fillWidth: true
                visible: jarvisBridge.pendingWarningMessage !== ""
                implicitHeight: warnTxt.implicitHeight + 12
                radius: 8
                color: "#3A1118"
                border.width: 1
                border.color: "#FF5252"

                Text {
                    id: warnTxt
                    anchors.fill: parent
                    anchors.margins: 6
                    text: jarvisBridge.pendingWarningMessage
                    color: "#FFC8CE"
                    font.family: jarvisBridge.tamilFont
                    font.pixelSize: 11
                    font.bold: true
                    wrapMode: Text.Wrap
                }
            }

            // Formatted redacted tool arguments inspector
            Rectangle {
                Layout.fillWidth: true
                visible: jarvisBridge.pendingArgumentsText !== ""
                implicitHeight: Math.min(115, Math.max(44, argsEdit.contentHeight + 14))
                radius: 8
                color: "#070B13"
                border.width: 1
                border.color: "#223449"

                Flickable {
                    anchors.fill: parent
                    anchors.margins: 7
                    contentWidth: width
                    contentHeight: argsEdit.contentHeight
                    clip: true

                    TextEdit {
                        id: argsEdit
                        width: parent.width
                        readOnly: true
                        selectByMouse: true
                        text: jarvisBridge.pendingArgumentsText
                        color: "#9CD6EA"
                        font.family: "Consolas"
                        font.pixelSize: 11
                        wrapMode: TextEdit.Wrap
                    }
                }
            }

            // Animated timeout progress bar
            Rectangle {
                Layout.fillWidth: true
                height: 5
                radius: 2.5
                color: "#182436"

                Rectangle {
                    height: parent.height
                    radius: 2.5
                    color: modalRoot.tierColor
                    width: parent.width * Math.max(
                        0.0,
                        Math.min(
                            1.0,
                            jarvisBridge.pendingRemainingSeconds / Math.max(1, jarvisBridge.pendingTimeoutSeconds)
                        )
                    )
                }
            }

            Text {
                Layout.fillWidth: true
                text: "Say 'yes approve' / 'no cancel', or press Y / N"
                color: "#7C97AE"
                font.pixelSize: 10
                horizontalAlignment: Text.AlignHCenter
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                Button {
                    Layout.fillWidth: true
                    implicitHeight: 34
                    text: jarvisBridge.pendingTotalSteps > 1
                          ? ("Confirm " + jarvisBridge.pendingStep + "/" + jarvisBridge.pendingTotalSteps + " (Y)")
                          : "Approve (Y)"
                    onClicked: jarvisBridge.resolveConfirmation(true)
                    contentItem: Text {
                        text: parent.text
                        color: "#041F14"
                        font.pixelSize: 12
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 8
                        color: parent.hovered ? "#33F296" : "#00E676"
                    }
                }

                Button {
                    Layout.fillWidth: true
                    implicitHeight: 34
                    text: "Deny (N)"
                    onClicked: jarvisBridge.resolveConfirmation(false)
                    contentItem: Text {
                        text: parent.text
                        color: "#FFE5E8"
                        font.pixelSize: 12
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 8
                        color: parent.hovered ? "#FF5252" : "#B8323F"
                    }
                }
            }
        }
    }
}
