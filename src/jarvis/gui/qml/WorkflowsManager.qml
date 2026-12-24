import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: wfRoot
    clip: true

    property bool editorOpen: false
    property bool historyOpen: false
    property string formId: ""
    property string formName: ""
    property string formDescription: ""
    property string formTriggerType: "cron"
    property string formCronExpr: "0 8 * * 1-5"
    property int formIntervalSec: 3600
    property string formEventKind: "battery_below"
    property string formThreshold: "20"
    property string formWatchPath: ""
    property string formWindowPattern: ""
    property int formCooldownSec: 60
    property bool formAllowUnattended: false
    property bool formQuietBypass: false
    property string formStepsJson: JSON.stringify([
        {
            "id": "notify",
            "kind": "notify",
            "title": "Routine Alert",
            "message": "Scheduled routine triggered.",
            "announce_voice": true
        }
    ], null, 2)

    function openBlank() {
        formId = "my_routine"
        formName = "My Routine"
        formDescription = "Automated scheduled check"
        formTriggerType = "cron"
        formCronExpr = "0 9 * * 1-5"
        formIntervalSec = 3600
        formEventKind = "battery_below"
        formThreshold = "20"
        formWatchPath = ""
        formWindowPattern = ""
        formCooldownSec = 60
        formAllowUnattended = false
        formQuietBypass = false
        formStepsJson = JSON.stringify([
            {
                "id": "status",
                "kind": "tool",
                "tool_name": "get_system_status",
                "args": {},
                "save_as": "status"
            },
            {
                "id": "notify",
                "kind": "notify",
                "title": "System Routine",
                "message": "CPU {steps.status.cpu_percent}%, RAM {steps.status.ram_percent}%.",
                "announce_voice": true
            }
        ], null, 2)
        editorOpen = true
    }

    function loadForEdit(configJson) {
        try {
            var wf = JSON.parse(configJson || "{}")
            var trig = wf.trigger || {}
            formId = wf.id || ""
            formName = wf.name || ""
            formDescription = wf.description || ""
            formTriggerType = trig.type || "cron"
            formCronExpr = trig.cron_expr || "0 8 * * 1-5"
            formIntervalSec = trig.interval_seconds || 3600
            formEventKind = trig.event_kind || "battery_below"
            formThreshold = trig.threshold !== null && trig.threshold !== undefined ? String(trig.threshold) : "20"
            formWatchPath = trig.watch_path || ""
            formWindowPattern = trig.window_pattern || ""
            formCooldownSec = wf.cooldown_seconds !== undefined ? wf.cooldown_seconds : 60
            formAllowUnattended = Boolean(wf.allow_unattended_tier2)
            formQuietBypass = Boolean(wf.quiet_hours_bypass)
            formStepsJson = JSON.stringify(wf.steps || [], null, 2)
            editorOpen = true
        } catch (e) {
            editorOpen = true
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        // Top Toolbar
        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                text: jarvisBridge.workflowStatusText
                color: "#9EC2D8"
                font.pixelSize: 11
                elide: Text.ElideRight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }

            Button {
                implicitHeight: 26
                leftPadding: 10
                rightPadding: 10
                text: wfRoot.historyOpen ? "Workflows" : "Run History"
                onClicked: {
                    wfRoot.historyOpen = !wfRoot.historyOpen
                    jarvisBridge.refreshWorkflowRuns()
                }
                contentItem: Text {
                    text: parent.text
                    color: "#C4DCEB"
                    font.pixelSize: 10
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#1E3046" : "#121E2E"
                    border.width: 1
                    border.color: "#27415C"
                }
            }

            Button {
                implicitHeight: 26
                leftPadding: 10
                rightPadding: 10
                text: wfRoot.editorOpen ? "Close" : "+ New Workflow"
                onClicked: {
                    if (wfRoot.editorOpen) {
                        wfRoot.editorOpen = false
                    } else {
                        wfRoot.openBlank()
                    }
                }
                contentItem: Text {
                    text: parent.text
                    color: wfRoot.editorOpen ? "#FFB4BE" : "#04161F"
                    font.pixelSize: 10
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: wfRoot.editorOpen ? "#2D141C" : (parent.hovered ? "#33EEFF" : "#00E5FF")
                    border.width: 1
                    border.color: wfRoot.editorOpen ? "#7C3646" : "#00B8D4"
                }
            }
        }

        // Starter Templates Strip (1-Click Install)
        Rectangle {
            Layout.fillWidth: true
            visible: !wfRoot.editorOpen && !wfRoot.historyOpen
            radius: 8
            color: "#A00D1724"
            border.width: 1
            border.color: "#20364D"
            implicitHeight: tplCol.implicitHeight + 12

            ColumnLayout {
                id: tplCol
                anchors.fill: parent
                anchors.margins: 6
                spacing: 4

                Text {
                    text: "1-Click Starter Templates:"
                    color: "#80AFC8"
                    font.pixelSize: 10
                    font.bold: true
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: 5

                    Repeater {
                        model: jarvisBridge.workflowTemplates
                        delegate: Button {
                            required property var modelData
                            implicitHeight: 22
                            leftPadding: 8
                            rightPadding: 8
                            text: "+ " + modelData.name
                            onClicked: jarvisBridge.installWorkflowTemplate(modelData.id)
                            contentItem: Text {
                                text: parent.text
                                color: "#9FE8FF"
                                font.pixelSize: 9
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 5
                                color: parent.hovered ? "#1A3248" : "#112233"
                                border.width: 1
                                border.color: "#284B6B"
                            }
                        }
                    }
                }
            }
        }

        // Workflow Builder Editor Drawer
        Rectangle {
            Layout.fillWidth: true
            visible: wfRoot.editorOpen
            radius: 10
            color: "#D80E1724"
            border.width: 1
            border.color: "#284866"
            implicitHeight: Math.min(360, wfEditScroll.implicitHeight + 16)

            ScrollView {
                id: wfEditScroll
                anchors.fill: parent
                anchors.margins: 8
                clip: true

                ColumnLayout {
                    width: wfEditScroll.availableWidth
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        TextField {
                            Layout.preferredWidth: 130
                            implicitHeight: 28
                            text: wfRoot.formId
                            placeholderText: "id (e.g. morning_check)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formId = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        TextField {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 28
                            text: wfRoot.formName
                            placeholderText: "Workflow Name"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formName = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        ComboBox {
                            Layout.preferredWidth: 140
                            implicitHeight: 26
                            textRole: "label"
                            valueRole: "val"
                            model: [
                                {"val": "cron", "label": "Cron Schedule"},
                                {"val": "interval", "label": "Interval (sec)"},
                                {"val": "event", "label": "Local OS Event"}
                            ]
                            currentIndex: {
                                if (wfRoot.formTriggerType === "interval") return 1
                                if (wfRoot.formTriggerType === "event") return 2
                                return 0
                            }
                            onActivated: function(idx) {
                                var item = model[idx]
                                if (item) wfRoot.formTriggerType = item.val
                            }
                        }

                        TextField {
                            visible: wfRoot.formTriggerType === "cron"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            text: wfRoot.formCronExpr
                            placeholderText: "0 8 * * 1-5 or @daily"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formCronExpr = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        TextField {
                            visible: wfRoot.formTriggerType === "interval"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            text: String(wfRoot.formIntervalSec)
                            placeholderText: "Seconds (>= 5)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: {
                                var n = parseInt(text, 10)
                                if (!isNaN(n) && n >= 5) wfRoot.formIntervalSec = n
                            }
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        ComboBox {
                            visible: wfRoot.formTriggerType === "event"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            model: [
                                "battery_below",
                                "battery_plugged_in",
                                "cpu_above",
                                "ram_above",
                                "clipboard_changed",
                                "window_focused",
                                "file_created",
                                "file_modified",
                                "state_changed",
                                "reminder_triggered"
                            ]
                            currentIndex: Math.max(0, model.indexOf(wfRoot.formEventKind))
                            onActivated: function(idx) { wfRoot.formEventKind = model[idx] }
                        }
                    }

                    RowLayout {
                        visible: wfRoot.formTriggerType === "event"
                        Layout.fillWidth: true
                        spacing: 6

                        TextField {
                            visible: wfRoot.formEventKind === "battery_below"
                                     || wfRoot.formEventKind === "cpu_above"
                                     || wfRoot.formEventKind === "ram_above"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            text: wfRoot.formThreshold
                            placeholderText: "Threshold % (e.g. 20)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formThreshold = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        TextField {
                            visible: wfRoot.formEventKind === "file_created"
                                     || wfRoot.formEventKind === "file_modified"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            text: wfRoot.formWatchPath
                            placeholderText: "PathGuard folder path (e.g. d:\\JARVIS v1)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formWatchPath = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        TextField {
                            visible: wfRoot.formEventKind === "window_focused"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            text: wfRoot.formWindowPattern
                            placeholderText: "Window/process filter substring"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: wfRoot.formWindowPattern = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: wfRoot.formAllowUnattended
                                  ? "Unattended Tier-2: PRE-AUTHORIZED"
                                  : "Unattended Tier-2: SAFE ONLY"
                            onClicked: wfRoot.formAllowUnattended = !wfRoot.formAllowUnattended
                            contentItem: Text {
                                text: parent.text
                                color: wfRoot.formAllowUnattended ? "#FFD166" : "#9CBAD0"
                                font.pixelSize: 10
                                font.bold: wfRoot.formAllowUnattended
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 5
                                color: wfRoot.formAllowUnattended ? "#38280D" : "#0D1623"
                                border.width: 1
                                border.color: wfRoot.formAllowUnattended ? "#A6771B" : "#243950"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: wfRoot.formQuietBypass ? "Quiet Hours: BYPASS" : "Quiet Hours: RESPECT"
                            onClicked: wfRoot.formQuietBypass = !wfRoot.formQuietBypass
                            contentItem: Text {
                                text: parent.text
                                color: wfRoot.formQuietBypass ? "#FFB4BE" : "#7CFFC4"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 5
                                color: "#0D1623"
                                border.width: 1
                                border.color: "#243950"
                            }
                        }
                    }

                    Text {
                        text: "Steps JSON Array (kinds: tool | ai_summarize | notify):"
                        color: "#88A8C0"
                        font.pixelSize: 10
                    }

                    TextArea {
                        Layout.fillWidth: true
                        implicitHeight: 104
                        text: wfRoot.formStepsJson
                        color: "#DCEEF9"
                        font.pixelSize: 10
                        wrapMode: TextArea.WrapAnywhere
                        onTextChanged: wfRoot.formStepsJson = text
                        background: Rectangle {
                            radius: 5
                            color: "#09101A"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                        }
                    }

                    Button {
                        Layout.alignment: Qt.AlignRight
                        implicitHeight: 28
                        leftPadding: 14
                        rightPadding: 14
                        text: "Save & Schedule"
                        onClicked: {
                            var trig = { "type": wfRoot.formTriggerType }
                            if (wfRoot.formTriggerType === "cron") {
                                trig["cron_expr"] = wfRoot.formCronExpr.trim()
                            } else if (wfRoot.formTriggerType === "interval") {
                                trig["interval_seconds"] = wfRoot.formIntervalSec
                            } else {
                                trig["event_kind"] = wfRoot.formEventKind
                                var th = parseFloat(wfRoot.formThreshold)
                                if (!isNaN(th)) trig["threshold"] = th
                                if (wfRoot.formWatchPath.trim().length > 0) trig["watch_path"] = wfRoot.formWatchPath.trim()
                                if (wfRoot.formWindowPattern.trim().length > 0) trig["window_pattern"] = wfRoot.formWindowPattern.trim()
                            }
                            var obj = {
                                "id": wfRoot.formId.trim(),
                                "name": wfRoot.formName.trim() || wfRoot.formId.trim(),
                                "description": wfRoot.formDescription.trim(),
                                "enabled": true,
                                "allow_unattended_tier2": wfRoot.formAllowUnattended,
                                "quiet_hours_bypass": wfRoot.formQuietBypass,
                                "cooldown_seconds": wfRoot.formCooldownSec,
                                "trigger": trig,
                                "steps": JSON.parse(wfRoot.formStepsJson || "[]")
                            }
                            jarvisBridge.saveWorkflow(JSON.stringify(obj))
                            wfRoot.editorOpen = false
                        }
                        contentItem: Text {
                            text: parent.text
                            color: "#04161F"
                            font.pixelSize: 10
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            radius: 6
                            color: parent.hovered ? "#33EEFF" : "#00E5FF"
                        }
                    }
                }
            }
        }

        // Configured Workflows List
        ListView {
            id: wfList
            visible: !wfRoot.historyOpen
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: workflowModel

            delegate: Rectangle {
                id: wCard
                required property string workflowId
                required property string name
                required property string description
                required property bool enabled
                required property bool allowUnattendedTier2
                required property int cooldownSeconds
                required property string triggerType
                required property string triggerSummary
                required property int stepsCount
                required property string nextRunLocal
                required property string lastStatus
                required property string configJson

                width: Math.max(200, wfList.width - 4)
                implicitHeight: wCol.implicitHeight + 18
                radius: 10
                color: "#C8101826"
                border.width: 1
                border.color: wCard.lastStatus === "failed"
                              ? "#782936"
                              : (wCard.enabled ? "#1E5F48" : "#273A50")

                ColumnLayout {
                    id: wCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 5

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Text {
                            text: wCard.name
                            color: "#EAF5FB"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 13
                            font.bold: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }

                        Rectangle {
                            visible: wCard.allowUnattendedTier2
                            radius: 4
                            color: "#38280D"
                            implicitWidth: u2Lbl.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: u2Lbl
                                anchors.centerIn: parent
                                text: "AUTO T2"
                                color: "#FFD166"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }

                        Rectangle {
                            radius: 4
                            color: wCard.enabled ? "#123A2B" : "#192636"
                            implicitWidth: enLbl.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: enLbl
                                anchors.centerIn: parent
                                text: wCard.enabled ? "ACTIVE" : "PAUSED"
                                color: wCard.enabled ? "#7CFFC4" : "#9CB6CA"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: wCard.triggerSummary + " · Next: " + wCard.nextRunLocal + " · Last: " + wCard.lastStatus.toUpperCase()
                        color: "#9CBAD0"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: wCard.description.length > 0
                        text: wCard.description + " (" + wCard.stepsCount + " step(s))"
                        color: "#7FA5BF"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Button {
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: wCard.enabled ? "Pause" : "Enable"
                            onClicked: jarvisBridge.toggleWorkflow(wCard.workflowId, !wCard.enabled)
                            contentItem: Text {
                                text: parent.text
                                color: wCard.enabled ? "#FFB4BE" : "#04161F"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: wCard.enabled ? "#2D141C" : "#00E5FF"
                                border.width: 1
                                border.color: wCard.enabled ? "#7C3646" : "#00B8D4"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: "Run Now"
                            onClicked: jarvisBridge.runWorkflowNow(wCard.workflowId)
                            contentItem: Text {
                                text: parent.text
                                color: "#7CFFC4"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#194836" : "#103225"
                                border.width: 1
                                border.color: "#287458"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: wCard.allowUnattendedTier2 ? "Lock T2" : "Allow Auto T2"
                            onClicked: jarvisBridge.setWorkflowUnattended(wCard.workflowId, !wCard.allowUnattendedTier2)
                            contentItem: Text {
                                text: parent.text
                                color: "#FFD166"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#30230D" : "#1F1709"
                                border.width: 1
                                border.color: "#6B4D17"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: "Edit"
                            onClicked: wfRoot.loadForEdit(wCard.configJson)
                            contentItem: Text {
                                text: parent.text
                                color: "#C4DCEB"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#1E3046" : "#121E2E"
                                border.width: 1
                                border.color: "#27415C"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: "Remove"
                            onClicked: jarvisBridge.removeWorkflow(wCard.workflowId)
                            contentItem: Text {
                                text: parent.text
                                color: "#FF9AA2"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#3E1B24" : "#22131A"
                                border.width: 1
                                border.color: "#69313E"
                            }
                        }
                    }
                }
            }
        }

        // Execution Run History List
        ListView {
            id: runList
            visible: wfRoot.historyOpen
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 6
            model: workflowRunModel

            delegate: Rectangle {
                id: runCard
                required property int runId
                required property string workflowId
                required property string workflowName
                required property string triggerSource
                required property string finishedAtUtc
                required property string status
                required property string summary
                required property string errorMessage

                width: Math.max(200, runList.width - 4)
                implicitHeight: runCol.implicitHeight + 14
                radius: 8
                color: "#B80D1522"
                border.width: 1
                border.color: "#203347"

                ColumnLayout {
                    id: runCol
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 3

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            text: "#" + runCard.runId + " " + runCard.workflowName + " (" + runCard.triggerSource + ")"
                            color: "#DCEEF9"
                            font.pixelSize: 11
                            font.bold: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        Text {
                            text: runCard.status.toUpperCase()
                            color: runCard.status === "succeeded" ? "#7CFFC4" : (runCard.status === "failed" ? "#FF9AA2" : "#FFD166")
                            font.pixelSize: 9
                            font.bold: true
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: runCard.summary
                        color: "#98B8CE"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: runCard.errorMessage.length > 0
                        text: runCard.errorMessage
                        color: "#FFAEBA"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
