import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: auditRoot

    property string tierFilter: "all"
    property string decisionFilter: "all"

    function reload() {
        jarvisBridge.refreshAudit(auditSearch.text, auditRoot.tierFilter, auditRoot.decisionFilter)
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            TextField {
                id: auditSearch
                Layout.fillWidth: true
                implicitHeight: 32
                placeholderText: "Filter audit log (tool name, args, outcome)..."
                placeholderTextColor: "#637E96"
                color: "#EAF6FC"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 12
                selectByMouse: true
                leftPadding: 10
                rightPadding: 10
                background: Rectangle {
                    radius: 8
                    color: "#C00D1522"
                    border.width: 1
                    border.color: parent.activeFocus ? "#00E5FF" : "#24384E"
                }
                onAccepted: auditRoot.reload()
            }

            Button {
                implicitWidth: 68
                implicitHeight: 32
                text: "Filter"
                onClicked: auditRoot.reload()
                contentItem: Text {
                    text: parent.text
                    color: "#04161F"
                    font.pixelSize: 11
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 8
                    color: parent.hovered ? "#33EEFF" : "#00E5FF"
                }
            }
        }

        // Tier & Decision filter pill rows
        RowLayout {
            Layout.fillWidth: true
            spacing: 4

            Text {
                text: "Tier:"
                color: "#7FA0BA"
                font.pixelSize: 10
            }
            Repeater {
                model: ["all", "safe", "confirm", "restricted"]
                delegate: Button {
                    required property string modelData
                    implicitHeight: 22
                    text: modelData.toUpperCase()
                    onClicked: {
                        auditRoot.tierFilter = modelData
                        auditRoot.reload()
                    }
                    contentItem: Text {
                        text: parent.text
                        color: auditRoot.tierFilter === modelData ? "#04161F" : "#C4DCEB"
                        font.pixelSize: 9
                        font.bold: auditRoot.tierFilter === modelData
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 5
                        color: auditRoot.tierFilter === modelData ? "#00E5FF" : "#131F2E"
                        border.width: 1
                        border.color: "#273E56"
                    }
                }
            }

            Item { Layout.fillWidth: true }

            Text {
                text: "Verdict:"
                color: "#7FA0BA"
                font.pixelSize: 10
            }
            Repeater {
                model: ["all", "allowed", "denied"]
                delegate: Button {
                    required property string modelData
                    implicitHeight: 22
                    text: modelData.toUpperCase()
                    onClicked: {
                        auditRoot.decisionFilter = modelData
                        auditRoot.reload()
                    }
                    contentItem: Text {
                        text: parent.text
                        color: auditRoot.decisionFilter === modelData ? "#04161F" : "#C4DCEB"
                        font.pixelSize: 9
                        font.bold: auditRoot.decisionFilter === modelData
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 5
                        color: auditRoot.decisionFilter === modelData ? "#FFB300" : "#131F2E"
                        border.width: 1
                        border.color: "#273E56"
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: jarvisBridge.auditSummaryText
            color: "#8EC3D8"
            font.pixelSize: 11
            elide: Text.ElideRight
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 12
            color: "#800B111C"
            border.width: 1
            border.color: "#223247"

            Text {
                anchors.centerIn: parent
                visible: auditList.count === 0
                text: "No audit entries match current filters."
                color: "#6C88A0"
                font.pixelSize: 12
            }

            ListView {
                id: auditList
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                spacing: 6
                model: auditModel

                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                }

                delegate: Rectangle {
                    id: auditRow
                    required property int entryId
                    required property string timestamp
                    required property string toolName
                    required property string argsJson
                    required property string riskTier
                    required property string decision
                    required property string channel
                    required property string outcome
                    required property real durationMs

                    property bool showArgs: false

                    width: auditList.width - 6
                    implicitHeight: auditCol.implicitHeight + 14
                    radius: 8
                    color: "#C8101826"
                    border.width: 1
                    border.color: auditRow.decision.indexOf("denied") === 0
                                  ? "#6B2732"
                                  : (auditRow.decision === "allowed" ? "#1C5944" : "#273A50")

                    ColumnLayout {
                        id: auditCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Text {
                                text: "#" + auditRow.entryId + " " + auditRow.toolName
                                color: "#EAF5FB"
                                font.pixelSize: 12
                                font.bold: true
                                elide: Text.ElideRight
                            }

                            Rectangle {
                                radius: 4
                                color: auditRow.riskTier === "restricted"
                                       ? "#3D1820"
                                       : (auditRow.riskTier === "confirm" ? "#38280D" : "#112E3D")
                                implicitWidth: rtTxt.implicitWidth + 8
                                implicitHeight: 16
                                Text {
                                    id: rtTxt
                                    anchors.centerIn: parent
                                    text: auditRow.riskTier.toUpperCase()
                                    color: auditRow.riskTier === "restricted"
                                           ? "#FF8A80"
                                           : (auditRow.riskTier === "confirm" ? "#FFD166" : "#6CE5F5")
                                    font.pixelSize: 9
                                    font.bold: true
                                }
                            }

                            Rectangle {
                                radius: 4
                                color: auditRow.decision === "allowed" ? "#123A2B" : "#401820"
                                implicitWidth: decTxt.implicitWidth + 8
                                implicitHeight: 16
                                Text {
                                    id: decTxt
                                    anchors.centerIn: parent
                                    text: auditRow.decision
                                    color: auditRow.decision === "allowed" ? "#7CFFC4" : "#FF9AA2"
                                    font.pixelSize: 9
                                    font.bold: true
                                }
                            }

                            Item { Layout.fillWidth: true }

                            Text {
                                text: auditRow.durationMs.toFixed(1) + "ms (" + auditRow.channel + ")"
                                color: "#7998B0"
                                font.pixelSize: 10
                            }

                            Button {
                                implicitWidth: 44
                                implicitHeight: 18
                                text: auditRow.showArgs ? "Hide" : "Args"
                                onClicked: auditRow.showArgs = !auditRow.showArgs
                                contentItem: Text {
                                    text: parent.text
                                    color: "#98D8EC"
                                    font.pixelSize: 9
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 4
                                    color: parent.hovered ? "#1E3046" : "#121E2D"
                                }
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: auditRow.outcome
                            color: "#BDD1E1"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 11
                            wrapMode: Text.Wrap
                        }

                        Text {
                            Layout.fillWidth: true
                            text: auditRow.timestamp.slice(0, 19).replace("T", " ")
                            color: "#5D7890"
                            font.pixelSize: 9
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            visible: auditRow.showArgs
                            implicitHeight: argsTxt.implicitHeight + 10
                            radius: 6
                            color: "#070B12"
                            border.width: 1
                            border.color: "#1F3145"

                            Text {
                                id: argsTxt
                                anchors.fill: parent
                                anchors.margins: 5
                                text: auditRow.argsJson
                                color: "#8ECAE0"
                                font.family: "Consolas"
                                font.pixelSize: 10
                                wrapMode: Text.WrapAnywhere
                            }
                        }
                    }
                }
            }
        }
    }
}
