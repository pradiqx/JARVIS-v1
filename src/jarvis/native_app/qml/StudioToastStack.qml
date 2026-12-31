import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import "."

Item {
    id: root
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    anchors.rightMargin: (jarvisBridge && (jarvisBridge.guideOpen || jarvisBridge.conversationOpen))
        ? 404
        : Tokens.spaceXl
    anchors.bottomMargin: Tokens.spaceXl
    width: 400
    height: toastCol.implicitHeight
    z: 92

    property int _nextId: 1

    ListModel {
        id: toastModel
    }

    function removeById(tid) {
        for (var i = toastModel.count - 1; i >= 0; i--) {
            if (toastModel.get(i).toastId === tid) {
                toastModel.remove(i)
                return
            }
        }
    }

    function pushToast(message, kind, actionLabel, actionId, sticky) {
        if (!message || String(message).trim().length === 0) return
        var k = String(kind || "info")
        var isSticky = (sticky !== undefined) ? Boolean(sticky) : (k === "error")
        var ttlMs = isSticky ? -1 : (actionId && String(actionId).length > 0 ? 6500 : (k === "warn" ? 7000 : 4500))
        while (toastModel.count >= 4) {
            toastModel.remove(0)
        }
        var tid = root._nextId++
        toastModel.append({
            "toastId": tid,
            "msg": String(message),
            "kind": k,
            "ttl": ttlMs,
            "sticky": isSticky,
            "paused": false,
            "actionLabel": String(actionLabel || ""),
            "actionId": String(actionId || "")
        })
    }

    Connections {
        target: jarvisBridge ? jarvisBridge : null
        function onToastAdded(msg, kind) {
            root.pushToast(msg, kind, "", "", kind === "error")
        }
        function onToastAddedEx(_id, msg, kind, actionLabel, actionId, sticky) {
            root.pushToast(msg, kind, actionLabel, actionId, sticky)
        }
    }

    Timer {
        interval: 400
        running: toastModel.count > 0
        repeat: true
        onTriggered: {
            for (var i = toastModel.count - 1; i >= 0; i--) {
                var item = toastModel.get(i)
                if (item.sticky || item.paused || item.ttl < 0) continue
                var nextTtl = item.ttl - 400
                if (nextTtl <= 0) {
                    toastModel.remove(i)
                } else {
                    toastModel.setProperty(i, "ttl", nextTtl)
                }
            }
        }
    }

    TextEdit {
        id: clipHelper
        visible: false
    }

    Column {
        id: toastCol
        width: parent.width
        spacing: Tokens.spaceSm

        Repeater {
            model: toastModel
            delegate: Item {
                id: toastItem
                required property int index
                required property int toastId
                required property string msg
                required property string kind
                required property bool sticky
                required property string actionLabel
                required property string actionId
                width: toastCol.width
                height: toastCard.implicitHeight

                readonly property color accentColor: {
                    if (kind === "error") return Tokens.danger
                    if (kind === "warn" || kind === "warning") return Tokens.warning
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
                    implicitHeight: toastRow.implicitHeight + 20
                    radius: Tokens.radiusLg
                    color: Tokens.bgElevated
                    border.width: 1
                    border.color: toastItem.kind === "error" ? Tokens.danger : Tokens.borderStrong

                    HoverHandler {
                        onHoveredChanged: {
                            for (var j = 0; j < toastModel.count; j++) {
                                if (toastModel.get(j).toastId === toastItem.toastId) {
                                    toastModel.setProperty(j, "paused", hovered)
                                    break
                                }
                            }
                        }
                    }

                    Rectangle {
                        width: 4
                        anchors.left: parent.left
                        anchors.top: parent.top
                        anchors.bottom: parent.bottom
                        anchors.topMargin: 8
                        anchors.bottomMargin: 8
                        anchors.leftMargin: 5
                        radius: 2
                        color: toastItem.accentColor
                    }

                    RowLayout {
                        id: toastRow
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: 10
                        anchors.topMargin: 10
                        anchors.bottomMargin: 10
                        spacing: 8

                        StudioIcon {
                            name: toastItem.kind === "error" || toastItem.kind === "warn" || toastItem.kind === "warning"
                                ? "alert"
                                : (toastItem.kind === "success" ? "check" : "sparkles")
                            size: 16
                            color: toastItem.accentColor
                        }

                        Text {
                            Layout.fillWidth: true
                            text: toastItem.msg
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textPrimary
                            wrapMode: Text.WordWrap
                        }

                        StudioButton {
                            visible: toastItem.actionLabel.length > 0 && toastItem.actionId.length > 0
                            text: toastItem.actionLabel
                            variant: "primary"
                            compact: true
                            onClicked: {
                                if (jarvisBridge) {
                                    jarvisBridge.executeToastAction(toastItem.actionId)
                                }
                                root.removeById(toastItem.toastId)
                            }
                        }

                        StudioButton {
                            visible: toastItem.kind === "error"
                            iconName: "copy"
                            variant: "ghost"
                            compact: true
                            ToolTip.visible: hovered
                            ToolTip.text: "Copy error message"
                            onClicked: {
                                clipHelper.text = toastItem.msg
                                clipHelper.selectAll()
                                clipHelper.copy()
                            }
                        }

                        StudioButton {
                            iconName: "close"
                            variant: "ghost"
                            compact: true
                            ToolTip.visible: hovered
                            ToolTip.text: "Dismiss notification"
                            onClicked: root.removeById(toastItem.toastId)
                        }
                    }
                }
            }
        }
    }
}
