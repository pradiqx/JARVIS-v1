import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: panel

    property bool autoFollow: true

    Rectangle {
        anchors.fill: parent
        radius: 12
        color: "#800B111C"
        border.width: 1
        border.color: "#223247"

        // Empty-state prompt card
        Column {
            anchors.centerIn: parent
            spacing: 6
            visible: listView.count === 0

            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "JARVIS Arc-Reactor HUD"
                color: "#00E5FF"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 15
                font.bold: true
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "Speak or type in English · தமிழ் · Tanglish"
                color: "#8FA8BD"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 12
            }
        }

        ListView {
            id: listView
            anchors.fill: parent
            anchors.margins: 10
            clip: true
            spacing: 8
            model: transcriptModel

            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AsNeeded
            }

            onAtYEndChanged: {
                panel.autoFollow = atYEnd
            }
            onCountChanged: {
                if (panel.autoFollow) {
                    Qt.callLater(listView.positionViewAtEnd)
                }
            }
            onContentHeightChanged: {
                if (panel.autoFollow) {
                    Qt.callLater(listView.positionViewAtEnd)
                }
            }

            delegate: Item {
                id: rowItem
                required property int itemId
                required property string speaker
                required property string text
                required property string language
                required property string timestamp
                required property bool isFinal
                required property string kind
                required property string meta

                width: listView.width - 8
                height: rowItem.kind === "chat" ? chatCard.implicitHeight : noteBar.implicitHeight

                // Chat message bubble (User vs JARVIS)
                Rectangle {
                    id: chatCard
                    visible: rowItem.kind === "chat"
                    width: Math.min(rowItem.width * 0.88, Math.max(150, chatCol.implicitWidth + 24))
                    anchors.right: rowItem.speaker === "user" ? parent.right : undefined
                    anchors.left: rowItem.speaker !== "user" ? parent.left : undefined
                    radius: 11
                    color: rowItem.speaker === "user" ? "#C811293B" : "#D40E1624"
                    border.width: 1
                    border.color: rowItem.speaker === "user" ? "#1E6F8C" : "#22364F"
                    implicitHeight: chatCol.implicitHeight + 16

                    ColumnLayout {
                        id: chatCol
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Text {
                                text: rowItem.speaker === "user" ? "YOU" : "JARVIS"
                                color: rowItem.speaker === "user" ? "#5CE1E6" : "#FFB300"
                                font.family: jarvisBridge.tamilFont
                                font.pixelSize: 10
                                font.bold: true
                                font.letterSpacing: 0.7
                            }
                            Text {
                                visible: rowItem.language !== ""
                                text: "[" + rowItem.language + "]"
                                color: "#6E889E"
                                font.family: jarvisBridge.tamilFont
                                font.pixelSize: 10
                            }
                            Rectangle {
                                visible: !rowItem.isFinal
                                width: 6
                                height: 6
                                radius: 3
                                color: "#00E5FF"
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: rowItem.timestamp
                                color: "#587086"
                                font.pixelSize: 10
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            Layout.maximumWidth: rowItem.width * 0.84 - 24
                            text: rowItem.text
                            color: "#EAF4FA"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 13
                            wrapMode: Text.Wrap
                        }
                    }
                }

                // Compact tool / alert pill
                Rectangle {
                    id: noteBar
                    visible: rowItem.kind !== "chat"
                    width: rowItem.width
                    radius: 8
                    color: rowItem.kind === "tool" ? "#90121B28" : "#90191E2A"
                    border.width: 1
                    border.color: rowItem.meta === "BLOCKED" || rowItem.meta === "DENIED" || rowItem.meta === "ERROR"
                                  ? "#B8404B"
                                  : (rowItem.meta === "VISION" || rowItem.meta === "OK" || rowItem.meta === "APPROVED"
                                     ? "#1F7A5A"
                                     : "#2B3D54")
                    implicitHeight: noteRow.implicitHeight + 10

                    RowLayout {
                        id: noteRow
                        anchors.fill: parent
                        anchors.margins: 6
                        spacing: 8

                        Rectangle {
                            radius: 5
                            color: rowItem.meta === "BLOCKED" || rowItem.meta === "DENIED" || rowItem.meta === "ERROR"
                                   ? "#421B22"
                                   : (rowItem.meta === "VISION" || rowItem.meta === "OK" || rowItem.meta === "APPROVED"
                                      ? "#133B2E"
                                      : "#1A2B3E")
                            implicitWidth: metaText.implicitWidth + 10
                            implicitHeight: metaText.implicitHeight + 4

                            Text {
                                id: metaText
                                anchors.centerIn: parent
                                text: rowItem.meta || rowItem.kind.toUpperCase()
                                color: "#DCEBF5"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: rowItem.text
                            color: "#C4D6E5"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }

                        Text {
                            text: rowItem.timestamp
                            color: "#5C748A"
                            font.pixelSize: 10
                        }
                    }
                }
            }
        }
    }
}
