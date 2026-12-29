import QtQuick
import QtQuick.Effects
import QtQuick.Layouts
import "."

Item {
    id: root
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    anchors.rightMargin: Tokens.spaceXl
    anchors.bottomMargin: Tokens.spaceXl
    width: 380
    height: toastCol.implicitHeight
    z: 90

    ListModel {
        id: toastModel
    }

    function pushToast(message, kind) {
        if (!message || message.trim().length === 0) return
        while (toastModel.count >= 3) {
            toastModel.remove(0)
        }
        toastModel.append({
            "msg": message,
            "kind": kind || "info",
            "ttl": 4500
        })
    }

    Connections {
        target: jarvisBridge ? jarvisBridge : null
        function onToastAdded(msg, kind) {
            root.pushToast(msg, kind)
        }
    }

    Timer {
        interval: 500
        running: toastModel.count > 0
        repeat: true
        onTriggered: {
            for (var i = toastModel.count - 1; i >= 0; i--) {
                var item = toastModel.get(i)
                var nextTtl = item.ttl - 500
                if (nextTtl <= 0) {
                    toastModel.remove(i)
                } else {
                    toastModel.setProperty(i, "ttl", nextTtl)
                }
            }
        }
    }

    Column {
        id: toastCol
        width: parent.width
        spacing: Tokens.spaceSm

        Repeater {
            model: toastModel
            delegate: Item {
                required property int index
                required property string msg
                required property string kind
                width: toastCol.width
                height: toastCard.implicitHeight

                readonly property color accentColor: {
                    if (kind === "error") return Tokens.danger
                    if (kind === "warn") return Tokens.warning
                    if (kind === "success") return Tokens.success
                    return Tokens.accent
                }

                Rectangle {
                    id: toastShadowBase
                    anchors.fill: toastCard
                    radius: Tokens.radiusLg
                    color: Tokens.bgElevated
                    visible: false
                }

                MultiEffect {
                    source: toastShadowBase
                    anchors.fill: toastCard
                    shadowEnabled: true
                    shadowColor: Tokens.shadowColor
                    shadowBlur: 0.5
                    shadowVerticalOffset: 4
                }

                Rectangle {
                    id: toastCard
                    width: parent.width
                    implicitHeight: toastRow.implicitHeight + 22
                    radius: Tokens.radiusLg
                    color: Tokens.bgElevated
                    border.width: 1
                    border.color: Tokens.borderStrong

                    Rectangle {
                        width: 4
                        anchors.left: parent.left
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        anchors.topMargin: 8
                        anchors.bottomMargin: 8
                        anchors.leftMargin: 5
                        radius: 2
                        color: accentColor
                    }

                    RowLayout {
                        id: toastRow
                        anchors.fill: parent
                        anchors.leftMargin: 18
                        anchors.rightMargin: 12
                        anchors.topMargin: 10
                        anchors.bottomMargin: 10
                        spacing: 10

                        StudioIcon {
                            name: kind === "error" || kind === "warn" ? "alert" : (kind === "success" ? "check" : "sparkles")
                            size: 16
                            color: accentColor
                        }

                        Text {
                            Layout.fillWidth: true
                            text: msg
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontSm
                            color: Tokens.textPrimary
                            wrapMode: Text.WordWrap
                        }

                        StudioButton {
                            iconName: "close"
                            variant: "ghost"
                            compact: true
                            onClicked: {
                                if (index >= 0 && index < toastModel.count) {
                                    toastModel.remove(index)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
