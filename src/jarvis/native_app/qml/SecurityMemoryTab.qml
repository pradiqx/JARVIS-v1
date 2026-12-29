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
                    text: "Security, Keys & Memory"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Control approval comfort levels, personal memory, encrypted secrets, guardrails, and audit history."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshSecurityAndMemory() }
            }

            StudioButton {
                iconName: "shield"
                text: "Privacy Emergency Stop"
                variant: "danger"
                onClicked: { if (jarvisBridge) jarvisBridge.runPanicPrivacyLockdown() }
            }
        }

        // Top Safety Comfort Level Selector
        StudioCard {
            Layout.fillWidth: true
            title: "Safety Comfort Level"
            subtitle: "Choose how often JARVIS asks before acting on your computer or accounts."
            iconName: "shield"
            compact: true

            GridLayout {
                Layout.fillWidth: true
                columns: root.wideLayout ? 3 : 1
                columnSpacing: Tokens.spaceMd
                rowSpacing: Tokens.spaceMd

                Repeater {
                    model: [
                        { id: "strict", title: "Cautious", desc: "Always asks before opening apps, websites, files, or sending messages." },
                        { id: "balanced", title: "Balanced (Recommended)", desc: "Reads & lookups run smoothly; writes, sends, and deletes always ask." },
                        { id: "autonomous", title: "Streamlined", desc: "Runs routine local helpers smoothly while guarding sends, deletes, and power." }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool active: jarvisBridge ? jarvisBridge.safetyPreset === modelData.id : false
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        implicitHeight: secCol.implicitHeight + 22
                        radius: Tokens.radiusMd
                        color: active ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: active ? 2 : 1
                        border.color: active ? Tokens.accent : Tokens.border

                        ColumnLayout {
                            id: secCol
                            anchors.fill: parent
                            anchors.margins: 11
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Text { Layout.fillWidth: true; text: modelData.title; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: active ? Tokens.accent : Tokens.textPrimary }
                                StudioBadge { visible: active; text: "Active"; tone: "accent" }
                            }
                            Text { Layout.fillWidth: true; text: modelData.desc; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary; wrapMode: Text.WordWrap }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: { if (jarvisBridge) jarvisBridge.applySafetyPreset(modelData.id) }
                        }
                    }
                }
            }
        }

        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "Personal Memory", icon: "sparkles", badge: jarvisBridge ? jarvisBridge.memoryFactsModel.count : 0 },
                { label: "Keys & Guardrails", icon: "key", badge: jarvisBridge ? jarvisBridge.secretsModel.count : 0 },
                { label: "Activity Audit", icon: "activity" },
                { label: "Setup & Readiness", icon: "check" }
            ]
            onActivated: function(idx) { root.subTab = idx }
        }

        // SUB-TAB 0: Personal Memory Manager + Semantic Search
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
                    title: "What JARVIS Remembers"
                    subtitle: jarvisBridge ? jarvisBridge.memoryCountSummary : ""
                    iconName: "sparkles"

                    Flow {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        StudioField { id: memQuery; width: 240; leadingIcon: "search"; clearable: true; placeholderText: "Search saved memories..."; onAccepted: { if (jarvisBridge) jarvisBridge.searchMemory(text) } }
                        StudioButton { iconName: "search"; text: "Search"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.searchMemory(memQuery.text) } }
                        StudioButton { iconName: "refresh"; text: "Organize Memory"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.consolidateMemory() } }
                        StudioButton { iconName: "download"; text: "Export Backup..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.exportMemoryBackupNative() } }
                        StudioButton { iconName: "upload"; text: "Import Backup..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.importMemoryBackupNative() } }
                    }

                    // Search Results Section (wired to memorySearchModel)
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: memSearchList.count > 0
                        spacing: 6
                        Text { text: "Search Matches"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.accent }
                        ListView {
                            id: memSearchList
                            Layout.fillWidth: true
                            implicitHeight: Math.min(140, count * 44)
                            clip: true
                            spacing: 4
                            model: jarvisBridge ? jarvisBridge.memorySearchModel : null
                            delegate: Rectangle {
                                required property string sourceType
                                required property string text
                                required property string score
                                width: memSearchList.width
                                height: 38
                                radius: Tokens.radiusSm
                                color: Tokens.accentSoft
                                border.width: 1
                                border.color: Tokens.accentBorder
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    spacing: 8
                                    StudioBadge { text: sourceType; tone: "accent" }
                                    Text { Layout.fillWidth: true; text: text; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                    Text { text: score; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                                }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 4 : 2
                        columnSpacing: Tokens.spaceSm
                        rowSpacing: Tokens.spaceSm
                        StudioCombo { id: factCat; Layout.preferredWidth: 135; model: ["preference", "personal", "work", "routine"] }
                        StudioField { id: factKey; Layout.fillWidth: true; placeholderText: "Topic (e.g. preferred_tea)" }
                        StudioField { id: factVal; Layout.fillWidth: true; placeholderText: "Detail (e.g. Filter coffee)" }
                        StudioButton {
                            iconName: "plus"
                            text: "Save Fact"
                            variant: "primary"
                            compact: true
                            onClicked: {
                                if (jarvisBridge && factKey.text.trim().length > 0 && factVal.text.trim().length > 0) {
                                    jarvisBridge.rememberFact(factCat.currentText, factKey.text, factVal.text)
                                    factKey.text = ""
                                    factVal.text = ""
                                }
                            }
                        }
                    }

                    EmptyStateCard {
                        Layout.fillWidth: true
                        visible: factsList.count === 0
                        iconName: "sparkles"
                        heading: "No saved facts yet"
                        explanation: "As you chat with JARVIS or add preferences above, facts appear here so you can review or delete them anytime."
                    }

                    ListView {
                        id: factsList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(220, count * 42)
                        visible: count > 0
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.memoryFactsModel : null
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                        delegate: Rectangle {
                            required property int itemId
                            required property string category
                            required property string key
                            required property string value
                            width: factsList.width
                            height: 38
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8
                                StudioBadge { text: category; tone: "neutral" }
                                Text { Layout.fillWidth: true; text: key + ": " + value; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                StudioButton { iconName: "trash"; text: "Forget"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.forgetFact(itemId) } }
                            }
                        }
                    }

                    ListView {
                        id: memHistList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(130, count * 38)
                        visible: count > 0
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.memoryHistoryModel : null
                        delegate: Rectangle {
                            required property int itemId
                            required property string key
                            required property string oldValue
                            required property string newValue
                            width: memHistList.width
                            height: 34
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 6
                                Text { Layout.fillWidth: true; text: "History — " + key + ": '" + oldValue + "' -> '" + newValue + "'"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary; elide: Text.ElideRight }
                                StudioButton { text: "Undo"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.revertFactHistory(itemId) } }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 1: DPAPI Secrets, Guardrails & Per-Tool Permission Overrides
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    title: "Encrypted Local Keys (Windows DPAPI)"
                    subtitle: "Encrypted per Windows user profile; raw values are never displayed."
                    iconName: "key"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        StudioField { id: secKeyName; Layout.preferredWidth: 190; placeholderText: "Key Name (e.g. GEMINI_API_KEY)" }
                        StudioField { id: secKeyVal; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: "Secret value" }
                        StudioButton {
                            iconName: "lock"
                            text: "Store Encrypted"
                            variant: "primary"
                            compact: true
                            onClicked: {
                                if (jarvisBridge) {
                                    jarvisBridge.saveDpapiSecret(secKeyName.text, secKeyVal.text)
                                    secKeyName.text = ""
                                    secKeyVal.text = ""
                                }
                            }
                        }
                    }

                    ListView {
                        id: secretsList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(150, Math.max(40, count * 40))
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.secretsModel : null
                        delegate: Rectangle {
                            required property string key
                            required property string sourceLabel
                            width: secretsList.width
                            height: 36
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                Text { Layout.fillWidth: true; text: key + " — " + sourceLabel; font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary }
                                StudioButton { iconName: "trash"; text: "Remove"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.deleteDpapiSecret(key) } }
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    title: "Folder, Shell & Tool Guardrails"
                    subtitle: "Manage allowed workspace roots, blocked patterns, timeouts, and per-tool approval tiers."
                    iconName: "shield"

                    headerActions: [
                        StudioButton { text: "Reset Tool Tiers"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.resetAllToolTiers() } }
                    ]

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        Text { text: "Allowed Workspace Folders"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary; Layout.fillWidth: true }
                        StudioButton { iconName: "folder"; text: "Add Folder..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.addAllowedRootNative() } }
                    }

                    ListView {
                        id: rootsList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(130, Math.max(36, count * 38))
                        clip: true
                        spacing: 4
                        model: jarvisBridge ? jarvisBridge.allowedRootsModel : null
                        delegate: Rectangle {
                            required property string path
                            width: rootsList.width
                            height: 34
                            radius: Tokens.radiusSm
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 6
                                Text { Layout.fillWidth: true; text: path; font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                StudioButton { iconName: "trash"; text: "Remove"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeAllowedRoot(path) } }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 2 : 1
                        columnSpacing: Tokens.spaceLg
                        rowSpacing: Tokens.spaceMd

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 6
                            Text { text: "Blocked Paths"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                StudioField { id: blkPathIn; Layout.fillWidth: true; placeholderText: "Path to block..." }
                                StudioButton {
                                    iconName: "plus"
                                    text: "Block"
                                    compact: true
                                    onClicked: {
                                        if (jarvisBridge && blkPathIn.text.trim().length > 0) {
                                            jarvisBridge.addBlockedPath(blkPathIn.text)
                                            blkPathIn.text = ""
                                        }
                                    }
                                }
                            }
                            ListView {
                                id: blockedPathsList
                                Layout.fillWidth: true
                                implicitHeight: Math.min(120, Math.max(34, count * 36))
                                clip: true
                                spacing: 4
                                model: jarvisBridge ? jarvisBridge.blockedPathsModel : null
                                delegate: Rectangle {
                                    required property string path
                                    width: blockedPathsList.width
                                    height: 32
                                    radius: Tokens.radiusSm
                                    color: Tokens.bgSubtle
                                    border.width: 1
                                    border.color: Tokens.border
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        Text { Layout.fillWidth: true; text: path; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                        StudioButton { iconName: "close"; variant: "ghost"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeBlockedPath(path) } }
                                    }
                                }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 6
                            Text { text: "Blocked Shell Patterns"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                StudioField { id: blkShellIn; Layout.fillWidth: true; placeholderText: "Pattern (e.g. rm -rf)..." }
                                StudioButton {
                                    iconName: "plus"
                                    text: "Block"
                                    compact: true
                                    onClicked: {
                                        if (jarvisBridge && blkShellIn.text.trim().length > 0) {
                                            jarvisBridge.addBlockedShellPattern(blkShellIn.text)
                                            blkShellIn.text = ""
                                        }
                                    }
                                }
                            }
                            ListView {
                                id: blockedShellList
                                Layout.fillWidth: true
                                implicitHeight: Math.min(120, Math.max(34, count * 36))
                                clip: true
                                spacing: 4
                                model: jarvisBridge ? jarvisBridge.blockedShellModel : null
                                delegate: Rectangle {
                                    required property string pattern
                                    width: blockedShellList.width
                                    height: 32
                                    radius: Tokens.radiusSm
                                    color: Tokens.bgSubtle
                                    border.width: 1
                                    border.color: Tokens.border
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        Text { Layout.fillWidth: true; text: pattern; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                        StudioButton { iconName: "close"; variant: "ghost"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeBlockedShellPattern(pattern) } }
                                    }
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                    // Guardrail Policy Parameters
                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 3 : 1
                        columnSpacing: Tokens.spaceMd
                        rowSpacing: Tokens.spaceSm

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 4
                            Text { text: "Default External MCP Tier"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioCombo {
                                id: defaultMcpTierBox
                                Layout.fillWidth: true
                                model: ["safe", "confirm", "restricted"]
                                currentIndex: jarvisBridge ? Math.max(0, ["safe", "confirm", "restricted"].indexOf(jarvisBridge.defaultMcpTier)) : 1
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 4
                            Text { text: "Approval Timeout (10-120s)"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioField {
                                id: confirmTimeoutField
                                Layout.fillWidth: true
                                text: jarvisBridge ? String(jarvisBridge.confirmationTimeout) : "30"
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            spacing: 6
                            Text { text: "Screen Capture Opt-In"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioSwitch {
                                id: visionOptInSwitch
                                label: "Require explicit opt-in"
                                checked: jarvisBridge ? jarvisBridge.requireVisionOptIn : true
                                onToggled: function(v) { checked = v }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        StudioButton {
                            iconName: "check"
                            text: "Save Guardrails"
                            variant: "primary"
                            compact: true
                            onClicked: {
                                if (jarvisBridge) {
                                    jarvisBridge.saveSecurityGuardrails(
                                        defaultMcpTierBox.currentText,
                                        parseInt(confirmTimeoutField.text, 10) || 30,
                                        visionOptInSwitch.checked
                                    )
                                }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                    // Per-Tool Permission Tier Overrides
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm
                            Text { Layout.fillWidth: true; text: "Per-Tool Permission Overrides"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                            StudioField {
                                id: toolTierSearch
                                Layout.preferredWidth: 240
                                leadingIcon: "search"
                                clearable: true
                                placeholderText: "Filter tools..."
                                onTextChanged: { if (jarvisBridge) jarvisBridge.searchTools(text) }
                            }
                        }

                        ListView {
                            id: toolTierList
                            Layout.fillWidth: true
                            implicitHeight: Math.min(200, Math.max(44, count * 46))
                            clip: true
                            spacing: 4
                            model: jarvisBridge ? jarvisBridge.toolsModel : null
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                            delegate: Rectangle {
                                required property string name
                                required property string description
                                required property string riskTier
                                required property string tierOverride
                                width: toolTierList.width
                                height: 42
                                radius: Tokens.radiusSm
                                color: Tokens.bgSubtle
                                border.width: 1
                                border.color: tierOverride.length > 0 ? Tokens.accentBorder : Tokens.border

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    spacing: 8

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 0
                                        Text { Layout.fillWidth: true; text: name; font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontXs; font.weight: Font.Medium; color: Tokens.textPrimary; elide: Text.ElideRight }
                                        Text { Layout.fillWidth: true; text: "Default: " + riskTier + " — " + description; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted; elide: Text.ElideRight }
                                    }

                                    StudioCombo {
                                        implicitWidth: 120
                                        model: ["default", "safe", "confirm", "restricted", "disabled"]
                                        currentIndex: tierOverride.length > 0
                                            ? Math.max(0, ["default", "safe", "confirm", "restricted", "disabled"].indexOf(tierOverride))
                                            : 0
                                        onActivated: function(idx) {
                                            if (jarvisBridge) {
                                                var chosen = ["default", "safe", "confirm", "restricted", "disabled"][idx]
                                                jarvisBridge.setToolTierOverride(name, chosen === "default" ? "" : chosen)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 2: Full-Height Activity Audit Log
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            title: "Activity & Approval History"
            subtitle: jarvisBridge ? jarvisBridge.auditSummaryText : ""
            iconName: "activity"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioField {
                    id: auditQ
                    Layout.fillWidth: true
                    leadingIcon: "search"
                    clearable: true
                    placeholderText: "Filter activity by action or outcome..."
                    onAccepted: { if (jarvisBridge) jarvisBridge.searchAudit(text, auditTier.currentText === "All Tiers" ? "" : auditTier.currentText, "") }
                }
                StudioCombo { id: auditTier; implicitWidth: 130; model: ["All Tiers", "safe", "confirm", "restricted"] }
                StudioButton { iconName: "search"; text: "Filter"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.searchAudit(auditQ.text, auditTier.currentText === "All Tiers" ? "" : auditTier.currentText, "") } }
                StudioButton { iconName: "download"; text: "Export CSV..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.exportAuditCsvNative() } }
            }

            ListView {
                id: auditList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 4
                model: jarvisBridge ? jarvisBridge.auditModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string timestamp
                    required property string toolName
                    required property string riskTier
                    required property string decision
                    required property string durationMs
                    width: auditList.width
                    height: 38
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        Text { text: timestamp; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                        Text { Layout.fillWidth: true; text: toolName + " -> " + decision + " (" + durationMs + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                        StudioBadge { text: riskTier; tone: riskTier === "safe" ? "success" : (riskTier === "restricted" ? "danger" : "warning") }
                    }
                }
            }
        }

        // SUB-TAB 3: Windows Setup & Readiness
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 3
            title: "Windows Launch & Readiness"
            iconName: "check"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioSwitch {
                    label: "Start JARVIS automatically when I sign into Windows"
                    checked: jarvisBridge ? jarvisBridge.autostartEnabled : false
                    onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleWindowsAutostart(v) }
                }
                Item { Layout.fillWidth: true }
                StudioButton { iconName: "plus"; text: "Create Desktop Shortcut"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.installWindowsShortcuts() } }
                StudioButton {
                    visible: jarvisBridge ? !jarvisBridge.onboardingCompleted : false
                    iconName: "check"
                    text: "Complete Onboarding"
                    variant: "primary"
                    compact: true
                    onClicked: { if (jarvisBridge) jarvisBridge.markOnboardingComplete() }
                }
            }

            ListView {
                id: checksList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                model: jarvisBridge ? jarvisBridge.onboardingChecksModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string title
                    required property string status
                    required property string detail
                    width: checksList.width
                    height: 42
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        StudioBadge { text: status.toUpperCase(); tone: status === "ok" ? "success" : (status === "warn" ? "warning" : "danger") }
                        Text { Layout.fillWidth: true; text: title + ": " + detail; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                    }
                }
            }
        }
    }
}
