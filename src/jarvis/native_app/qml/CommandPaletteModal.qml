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
    z: 95

    property var resultsList: []
    property int selectedIndex: 0

    function openPalette() {
        searchField.text = ""
        refreshResults("")
        visible = true
        searchField.forceActiveFocus()
    }

    function closePalette() {
        visible = false
    }

    function refreshResults(query) {
        if (jarvisBridge) {
            resultsList = jarvisBridge.searchCommandPalette(query)
        } else {
            resultsList = []
        }
        selectedIndex = 0
    }

    function activateSelected() {
        if (resultsList.length === 0) return
        var item = resultsList[Math.max(0, Math.min(resultsList.length - 1, selectedIndex))]
        closePalette()
        if (jarvisBridge && item) {
            jarvisBridge.executeCommandPaletteItem(item.actionType, item.payload)
        }
    }

    Keys.onEscapePressed: closePalette()

    MouseArea {
        anchors.fill: parent
        onClicked: overlay.closePalette()
    }

    Rectangle {
        id: modalShadowBase
        anchors.fill: modalBox
        radius: Tokens.radiusXl
        color: Tokens.bgElevated
        visible: false
    }

    MultiEffect {
        source: modalShadowBase
        anchors.fill: modalBox
        shadowEnabled: true
        shadowColor: Tokens.shadowColor
        shadowBlur: 0.7
        shadowVerticalOffset: 10
    }

    Rectangle {
        id: modalBox
        width: Math.min(parent.width - 48, 640)
        height: Math.min(parent.height - 96, 468)
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.max(48, Math.round((parent.height - height) * 0.25))
        radius: Tokens.radiusXl
        color: Tokens.bgElevated
        border.width: 1
        border.color: Tokens.borderStrong

        MouseArea {
            anchors.fill: parent
            onClicked: {}
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.margins: 14
                spacing: 10

                StudioIcon {
                    name: "search"
                    size: 18
                    color: Tokens.accent
                }

                TextField {
                    id: searchField
                    Layout.fillWidth: true
                    placeholderText: "Jump to a tab, trigger a quick action, or search " + (jarvisBridge ? jarvisBridge.toolsModel.count : 0) + " tools..."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    color: Tokens.textPrimary
                    placeholderTextColor: Tokens.textMuted
                    background: Item {}
                    onTextChanged: overlay.refreshResults(text)
                    Keys.onUpPressed: function(e) {
                        e.accepted = true
                        if (overlay.resultsList.length > 0) {
                            overlay.selectedIndex = Math.max(0, overlay.selectedIndex - 1)
                            resultsView.positionViewAtIndex(overlay.selectedIndex, ListView.Contain)
                        }
                    }
                    Keys.onDownPressed: function(e) {
                        e.accepted = true
                        if (overlay.resultsList.length > 0) {
                            overlay.selectedIndex = Math.min(overlay.resultsList.length - 1, overlay.selectedIndex + 1)
                            resultsView.positionViewAtIndex(overlay.selectedIndex, ListView.Contain)
                        }
                    }
                    Keys.onReturnPressed: overlay.activateSelected()
                    Keys.onEnterPressed: overlay.activateSelected()
                    Keys.onEscapePressed: overlay.closePalette()
                }

                Rectangle {
                    radius: Tokens.radiusXs
                    color: Tokens.bgMuted
                    border.width: 1
                    border.color: Tokens.border
                    implicitWidth: escTxt.implicitWidth + 12
                    implicitHeight: 22
                    Text {
                        id: escTxt
                        anchors.centerIn: parent
                        text: "ESC"
                        font.family: Tokens.monoFamily
                        font.pixelSize: Tokens.font2Xs
                        color: Tokens.textMuted
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Tokens.border
            }

            EmptyStateCard {
                Layout.fillWidth: true
                Layout.margins: 16
                visible: overlay.resultsList.length === 0
                iconName: "search"
                heading: "No matching command or tool"
                explanation: "Try searching for 'audio', 'weather', 'gmail', 'diagnostics', or 'dark'."
            }

            ListView {
                id: resultsView
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: 8
                visible: overlay.resultsList.length > 0
                clip: true
                spacing: 4
                model: overlay.resultsList

                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                    width: 6
                }

                delegate: Rectangle {
                    required property int index
                    required property var modelData
                    readonly property bool active: overlay.selectedIndex === index

                    width: resultsView.width
                    height: 52
                    radius: Tokens.radiusMd
                    color: active ? Tokens.accentSoft : (rowMouse.containsMouse ? Tokens.bgMuted : "transparent")
                    border.width: active ? 1 : 0
                    border.color: active ? Tokens.accentBorder : "transparent"

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        spacing: 10

                        Rectangle {
                            width: 30
                            height: 30
                            radius: Tokens.radiusSm
                            color: active ? Tokens.accent : Tokens.bgMuted

                            StudioIcon {
                                anchors.centerIn: parent
                                name: modelData.icon || "sparkles"
                                size: 15
                                color: active ? Tokens.accentTextOnSolid : Tokens.textSecondary
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1

                            Text {
                                Layout.fillWidth: true
                                text: modelData.title || ""
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                font.weight: Font.DemiBold
                                color: active ? Tokens.accent : Tokens.textPrimary
                                elide: Text.ElideRight
                            }

                            Text {
                                Layout.fillWidth: true
                                text: modelData.subtitle || ""
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.font2Xs
                                color: Tokens.textMuted
                                elide: Text.ElideRight
                            }
                        }

                        StudioBadge {
                            text: modelData.category || ""
                            tone: active ? "accent" : "neutral"
                        }

                        Rectangle {
                            visible: (modelData.shortcut || "").length > 0
                            radius: Tokens.radiusXs
                            color: Tokens.bgMuted
                            border.width: 1
                            border.color: Tokens.border
                            implicitWidth: scTxt.implicitWidth + 10
                            implicitHeight: 22
                            Text {
                                id: scTxt
                                anchors.centerIn: parent
                                text: modelData.shortcut || ""
                                font.family: Tokens.monoFamily
                                font.pixelSize: Tokens.font2Xs
                                color: Tokens.textSecondary
                            }
                        }
                    }

                    MouseArea {
                        id: rowMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onEntered: overlay.selectedIndex = index
                        onClicked: {
                            overlay.selectedIndex = index
                            overlay.activateSelected()
                        }
                    }
                }
            }
        }
    }
}
