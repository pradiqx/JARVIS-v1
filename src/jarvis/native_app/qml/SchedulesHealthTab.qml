import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property int subTab: 0
    readonly property bool wideLayout: width >= 760

    ColumnLayout {
        anchors.fill: parent
        spacing: Tokens.spaceLg

        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spaceMd

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    text: "Schedules, Knowledge & Health"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Automate daily routines, index local documents for accurate recall, and inspect PC telemetry and logs."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh Health"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshSchedulesAndHealth() }
            }
        }

        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "Routines & History", icon: "clock", badge: jarvisBridge ? jarvisBridge.workflowsModel.count : 0 },
                { label: "Knowledge Docs (RAG)", icon: "book", badge: jarvisBridge ? jarvisBridge.ragDocsModel.count : 0 },
                { label: "System Health & Logs", icon: "activity" }
            ]
            onActivated: function(idx) { root.subTab = idx }
        }

        // SUB-TAB 0: Automated Routines, Templates & Run History
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 0
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    title: "Starter Routine Templates"
                    subtitle: "Install ready-to-use routines with one click."
                    iconName: "sparkles"

                    EmptyStateCard {
                        Layout.fillWidth: true
                        visible: tmplList.count === 0
                        iconName: "clock"
                        heading: "Routine templates available when session starts"
                        explanation: "Starter templates appear automatically once the background engine initializes."
                    }

                    ListView {
                        id: tmplList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(180, Math.max(0, count * 60 - 6))
                        visible: count > 0
                        clip: true
                        spacing: 6
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }
                        model: jarvisBridge ? jarvisBridge.workflowTemplatesModel : null
                        delegate: Rectangle {
                            required property string itemId
                            required property string name
                            required property string category
                            required property string description
                            width: tmplList.width
                            height: 54
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    RowLayout {
                                        spacing: 6
                                        Text { text: name; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                                        StudioBadge { text: category; tone: "neutral" }
                                    }
                                    Text { Layout.fillWidth: true; text: description; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary; elide: Text.ElideRight }
                                }
                                StudioButton { iconName: "plus"; text: "Install"; variant: "primary"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.installWorkflowTemplate(itemId) } }
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    title: "Your Automated Routines"
                    iconName: "clock"

                    EmptyStateCard {
                        Layout.fillWidth: true
                        visible: wfList.count === 0
                        iconName: "clock"
                        heading: "No routines scheduled yet"
                        explanation: "Install a starter template above or create your own interval/cron routine below."
                    }

                    ListView {
                        id: wfList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(220, count * 62)
                        visible: count > 0
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.workflowsModel : null
                        delegate: Rectangle {
                            required property string itemId
                            required property string name
                            required property bool isEnabled
                            required property string triggerSummary
                            required property string lastStatus
                            width: wfList.width
                            height: 56
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: isEnabled ? Tokens.accentBorder : Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Text { text: name; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                                    Text { text: triggerSummary + " · Last: " + lastStatus; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                                }
                                StudioButton { iconName: "play"; text: "Run Now"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.runWorkflowNow(itemId) } }
                                StudioSwitch { checked: isEnabled; onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleWorkflow(itemId, v) } }
                                StudioButton { iconName: "trash"; text: "Delete"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeWorkflow(itemId) } }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 3 : 1
                        columnSpacing: Tokens.spaceSm
                        rowSpacing: Tokens.spaceSm
                        StudioField { id: wfName; Layout.fillWidth: true; placeholderText: "Routine Name" }
                        StudioCombo { id: wfTrigType; Layout.fillWidth: true; model: ["interval", "cron", "voice_phrase"] }
                        StudioField {
                            id: wfSchedule
                            Layout.fillWidth: true
                            placeholderText: wfTrigType.currentText === "voice_phrase"
                                ? "Phrases, comma-separated (e.g. morning briefing, kalai update)"
                                : (wfTrigType.currentText === "cron"
                                    ? "Cron expression (e.g. 0 8 * * 1-5)"
                                    : "Repeat every N minutes (e.g. 60)")
                        }
                        StudioField { id: wfTool; Layout.fillWidth: true; placeholderText: "Optional tool (e.g. get_weather)" }
                        StudioField { id: wfMsg; Layout.fillWidth: true; placeholderText: "Notification message" }
                        StudioButton {
                            iconName: "plus"
                            text: "Create Routine"
                            variant: "primary"
                            onClicked: {
                                if (jarvisBridge && wfName.text.trim().length > 0) {
                                    jarvisBridge.createSimpleWorkflow(wfName.text, wfTrigType.currentText, wfSchedule.text, wfTool.text, "{}", "", wfMsg.text)
                                    wfName.text = ""
                                }
                            }
                        }
                    }
                }

                // Recent Execution Runs (wired to workflowRunsModel)
                StudioCard {
                    Layout.fillWidth: true
                    visible: wfRunsList.count > 0
                    title: "Recent Routine Runs"
                    iconName: "activity"
                    compact: true

                    ListView {
                        id: wfRunsList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(180, count * 46)
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.workflowRunsModel : null
                        delegate: Rectangle {
                            required property string workflowName
                            required property string startedAt
                            required property string status
                            required property string summary
                            width: wfRunsList.width
                            height: 40
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8
                                Text { text: startedAt; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                                Text { Layout.fillWidth: true; text: workflowName + (summary ? " — " + summary : ""); font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                StudioBadge { text: status; tone: status === "completed" || status === "success" ? "success" : (status === "failed" ? "danger" : "neutral") }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 1: Local Knowledge Documents (RAG)
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            title: "Knowledge Documents (Private Local RAG)"
            subtitle: jarvisBridge ? jarvisBridge.ragStatsText : ""
            iconName: "book"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioButton { iconName: "folder"; text: "Index Folder..."; variant: "primary"; onClicked: { if (jarvisBridge) jarvisBridge.indexRagFolderNative() } }
                StudioButton { iconName: "plus"; text: "Index File..."; onClicked: { if (jarvisBridge) jarvisBridge.indexRagFileNative() } }
                StudioButton { iconName: "refresh"; text: "Re-index All"; onClicked: { if (jarvisBridge) jarvisBridge.reindexAllRag(false) } }
                Item { Layout.fillWidth: true }
                StudioSwitch {
                    label: "Auto-use matching docs when answering"
                    checked: jarvisBridge ? jarvisBridge.ragAutoInject : false
                    onToggled: function(v) { if (jarvisBridge) jarvisBridge.setRagAutoInject(v) }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioField { id: ragSearchInput; Layout.fillWidth: true; leadingIcon: "search"; clearable: true; placeholderText: "Search indexed PDFs, Word docs, spreadsheets, notes..."; onAccepted: { if (jarvisBridge) jarvisBridge.searchRag(text) } }
                StudioButton { iconName: "search"; text: "Search Knowledge"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.searchRag(ragSearchInput.text) } }
            }

            ListView {
                id: ragMatchList
                Layout.fillWidth: true
                implicitHeight: Math.min(200, count * 68)
                visible: count > 0
                clip: true
                spacing: 6
                model: jarvisBridge ? jarvisBridge.ragMatchesModel : null
                delegate: Rectangle {
                    required property string citation
                    required property string text
                    required property string score
                    width: ragMatchList.width
                    height: 62
                    radius: Tokens.radiusSm
                    color: Tokens.accentSoft
                    border.width: 1
                    border.color: Tokens.accentBorder
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 2
                        Text { text: citation + " (match " + score + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; font.weight: Font.DemiBold; color: Tokens.accent }
                        Text { Layout.fillWidth: true; text: text; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                    }
                }
            }

            EmptyStateCard {
                Layout.fillWidth: true
                visible: ragDocsList.count === 0
                iconName: "book"
                heading: "No documents indexed yet"
                explanation: "Index a folder of PDFs, Word files, spreadsheets, or notes. Everything is indexed 100% locally on your PC."
            }

            ListView {
                id: ragDocsList
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: count > 0
                clip: true
                spacing: 4
                model: jarvisBridge ? jarvisBridge.ragDocsModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property int itemId
                    required property string filename
                    required property string sizeDisplay
                    required property int chunkCount
                    width: ragDocsList.width
                    height: 40
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        Text { Layout.fillWidth: true; text: filename + " · " + sizeDisplay + " · " + chunkCount + " chunks"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                        StudioButton { iconName: "trash"; text: "Remove"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeRagDoc(itemId) } }
                    }
                }
            }
        }

        // SUB-TAB 2: Computer Health, Diagnostics & Logs
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    title: "Computer Performance & Status"
                    subtitle: jarvisBridge ? (jarvisBridge.osSummary + " · Running for " + jarvisBridge.uptimeText) : ""
                    iconName: "cpu"

                    headerActions: [
                        StudioButton {
                            iconName: "activity"
                            text: "Run Diagnostics"
                            compact: true
                            onClicked: { if (jarvisBridge) jarvisBridge.runEnvDiagnostics() }
                        }
                    ]

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 4 : 2
                        columnSpacing: Tokens.spaceSm
                        rowSpacing: Tokens.spaceSm

                        StudioMetricTile {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.fillHeight: true
                            title: "Processor"
                            iconName: "cpu"
                            valueText: (jarvisBridge ? jarvisBridge.cpuPercent.toFixed(0) : "0") + "%"
                            progress: jarvisBridge ? (jarvisBridge.cpuPercent / 100.0) : 0
                            tone: (jarvisBridge && jarvisBridge.cpuPercent > 85) ? "danger" : "accent"
                        }

                        StudioMetricTile {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.fillHeight: true
                            title: "Memory"
                            iconName: "database"
                            valueText: jarvisBridge ? (jarvisBridge.ramUsedGb.toFixed(1) + " / " + jarvisBridge.ramTotalGb.toFixed(1) + " GB") : "0 GB"
                            subtitle: (jarvisBridge ? jarvisBridge.ramPercent.toFixed(0) : "0") + "% used"
                            progress: jarvisBridge ? (jarvisBridge.ramPercent / 100.0) : 0
                            tone: "info"
                        }

                        StudioMetricTile {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.fillHeight: true
                            title: "Power"
                            iconName: "power"
                            valueText: (jarvisBridge && jarvisBridge.batteryPercent >= 0) ? (jarvisBridge.batteryPercent + "%") : "AC Mains"
                            subtitle: (jarvisBridge && jarvisBridge.batteryPercent >= 0) ? (jarvisBridge.batteryPlugged ? "Charging" : "On Battery") : "Desktop"
                            progress: (jarvisBridge && jarvisBridge.batteryPercent >= 0) ? (jarvisBridge.batteryPercent / 100.0) : -1
                            tone: "success"
                        }

                        StudioMetricTile {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.fillHeight: true
                            title: "Offline AI & Voice"
                            iconName: "activity"
                            valueText: (jarvisBridge && jarvisBridge.ttfaMs > 0) ? (jarvisBridge.ttfaMs + " ms") : "Standby"
                            subtitle: (jarvisBridge && jarvisBridge.ollamaReachable) ? jarvisBridge.ollamaModel : "Ollama stopped"
                            tone: (jarvisBridge && jarvisBridge.ollamaReachable) ? "success" : "warning"
                        }
                    }

                    Text {
                        visible: jarvisBridge ? jarvisBridge.envCheckSummary.length > 0 : false
                        Layout.fillWidth: true
                        text: jarvisBridge ? jarvisBridge.envCheckSummary : ""
                        font.family: Tokens.monoFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textSecondary
                        wrapMode: Text.WordWrap
                    }

                    // Responsive 24-tick CPU & RAM Canvas sparklines
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceLg

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "CPU History (recent samples)"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                            StudioSparkline {
                                Layout.fillWidth: true
                                height: 28
                                values: jarvisBridge ? jarvisBridge.cpuHistory : []
                                maxValue: 100
                                barColor: (jarvisBridge && jarvisBridge.cpuPercent > 85) ? Tokens.danger : Tokens.accent
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Memory History (recent samples)"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                            StudioSparkline {
                                Layout.fillWidth: true
                                height: 28
                                values: jarvisBridge ? jarvisBridge.ramHistory : []
                                maxValue: 100
                                barColor: Tokens.info
                            }
                        }
                    }

                    ListView {
                        id: diskList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(120, count * 36)
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.telemetryDisksModel : null
                        delegate: Rectangle {
                            required property string mount
                            required property string usedGb
                            required property string totalGb
                            required property int percent
                            width: diskList.width
                            height: 30
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 10
                                Text { text: "Drive " + mount; font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontXs; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                                Rectangle {
                                    Layout.fillWidth: true; height: 6; radius: 3; color: Tokens.bgMuted
                                    Rectangle { width: Math.min(1, percent / 100.0) * parent.width; height: parent.height; radius: 3; color: percent > 85 ? Tokens.warning : Tokens.accent }
                                }
                                Text { text: usedGb + " / " + totalGb + " GB (" + percent + "%)"; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textSecondary }
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    title: "Diagnostic Logs"
                    subtitle: "Sensitive tokens are automatically redacted before display."
                    iconName: "sliders"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        StudioField { id: logFilterField; Layout.fillWidth: true; leadingIcon: "search"; clearable: true; placeholderText: "Filter log lines..." }
                        StudioButton { iconName: "refresh"; text: "Refresh Logs"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.refreshLogs(logFilterField.text) } }
                    }

                    ListView {
                        id: logsList
                        Layout.fillWidth: true
                        implicitHeight: 240
                        clip: true
                        spacing: 2
                        model: jarvisBridge ? jarvisBridge.logsModel : null
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }
                        delegate: Text {
                            required property string line
                            width: logsList.width
                            text: line
                            font.family: Tokens.monoFamily
                            font.pixelSize: Tokens.font2Xs
                            color: Tokens.textSecondary
                            wrapMode: Text.WrapAnywhere
                        }
                    }
                }
            }
        }
    }
}
