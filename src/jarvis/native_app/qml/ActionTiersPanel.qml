import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    spacing: Tokens.spaceMd
    Layout.minimumWidth: 0

    property var collapsedMap: ({})
    property string activeFilter: "all"

    function isCategoryCollapsed(cat) {
        return Boolean(root.collapsedMap[cat])
    }

    function toggleCategory(cat) {
        var next = Object.assign({}, root.collapsedMap)
        next[cat] = !Boolean(next[cat])
        root.collapsedMap = next
    }

    function setAllCollapsed(collapsed) {
        var groups = jarvisBridge ? jarvisBridge.actionTierGroups : []
        var next = {}
        for (var i = 0; i < groups.length; i++) {
            next[groups[i].category] = collapsed
        }
        root.collapsedMap = next
    }

    function tierShortLabel(tier) {
        if (tier === "safe") return "T1"
        if (tier === "confirm") return "T2"
        if (tier === "restricted") return "T3"
        if (tier === "disabled") return "Off"
        return tier
    }

    function applyFilter(q, filt) {
        root.activeFilter = filt
        if (jarvisBridge) {
            jarvisBridge.setActionTierFilter(q, filt)
        }
    }

    // Header Summary & Controls Card
    StudioCard {
        Layout.fillWidth: true
        title: "Action Tiers"
        subtitle: jarvisBridge ? jarvisBridge.actionTierSummary : "Loading actions..."
        iconName: "sliders"
        compact: true

        headerActions: [
            StudioButton {
                text: "Expand All"
                compact: true
                onClicked: root.setAllCollapsed(false)
            },
            StudioButton {
                text: "Collapse All"
                compact: true
                onClicked: root.setAllCollapsed(true)
            },
            StudioButton {
                iconName: "refresh"
                text: jarvisBridge && jarvisBridge.customTierOverrideCount > 0
                    ? ("Reset Custom (" + jarvisBridge.customTierOverrideCount + ")")
                    : "Reset Custom"
                compact: true
                variant: "soft_danger"
                enabled: jarvisBridge ? jarvisBridge.customTierOverrideCount > 0 : false
                onClicked: {
                    if (!jarvisBridge) return
                    var win = root.Window.window
                    if (win && typeof win.confirmUiAction === "function") {
                        win.confirmUiAction(
                            "Reset all custom action tiers?",
                            "This clears all " + jarvisBridge.customTierOverrideCount + " custom override(s) back to the active Safety Preset baseline.",
                            "Reset All",
                            true,
                            function() { jarvisBridge.resetAllToolTiers() }
                        )
                    } else {
                        jarvisBridge.resetAllToolTiers()
                    }
                }
            }
        ]

        Flow {
            Layout.fillWidth: true
            spacing: Tokens.spaceSm

            StudioField {
                id: tierSearch
                width: 260
                leadingIcon: "search"
                clearable: true
                placeholderText: "Search actions or categories..."
                onTextChanged: root.applyFilter(text, root.activeFilter)
            }

            Repeater {
                model: [
                    { id: "all", label: "All", tone: "accent" },
                    { id: "safe", label: "T1 · Auto", tone: "success" },
                    { id: "confirm", label: "T2 · Ask 1x", tone: "warning" },
                    { id: "restricted", label: "T3 · Ask 2x", tone: "danger" },
                    { id: "disabled", label: "Off", tone: "neutral" },
                    {
                        id: "custom",
                        label: "Custom (" + (jarvisBridge ? jarvisBridge.customTierOverrideCount : 0) + ")",
                        tone: "accent"
                    }
                ]
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool selected: root.activeFilter === modelData.id
                    readonly property color chipInk: {
                        if (!selected) return Tokens.textSecondary
                        if (modelData.tone === "success") return Tokens.success
                        if (modelData.tone === "warning") return Tokens.warning
                        if (modelData.tone === "danger") return Tokens.danger
                        if (modelData.tone === "neutral") return Tokens.textPrimary
                        return Tokens.accent
                    }
                    readonly property color chipBg: {
                        if (!selected) return Tokens.bgSubtle
                        if (modelData.tone === "success") return Tokens.successSoft
                        if (modelData.tone === "warning") return Tokens.warningSoft
                        if (modelData.tone === "danger") return Tokens.dangerSoft
                        if (modelData.tone === "neutral") return Tokens.bgMuted
                        return Tokens.accentSoft
                    }

                    height: 30
                    implicitWidth: chipLabel.implicitWidth + 20
                    radius: Tokens.radiusFull
                    color: selected ? chipBg : (chipMouse.containsMouse ? Tokens.bgMuted : Tokens.bgSubtle)
                    border.width: 1
                    border.color: selected ? chipInk : Tokens.border

                    Text {
                        id: chipLabel
                        anchors.centerIn: parent
                        text: modelData.label
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontXs
                        font.weight: selected ? Font.DemiBold : Font.Normal
                        color: chipInk
                    }

                    MouseArea {
                        id: chipMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.applyFilter(tierSearch.text, modelData.id)
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: "Manual T1 / T2 / T3 / Off choices save automatically and survive Safety Preset switches until you click Reset. PathGuard (.env, DPAPI, system folders) and blocked shell rules remain enforced."
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.font2Xs
            color: Tokens.textMuted
            wrapMode: Text.WordWrap
        }
    }

    // Empty State when filters match nothing
    EmptyStateCard {
        Layout.fillWidth: true
        visible: jarvisBridge ? jarvisBridge.actionTierGroups.length === 0 : true
        iconName: "sliders"
        heading: "No matching actions"
        explanation: "Try clearing the search text or switching back to the 'All' tier filter."
    }

    // Scrollable Collapsible Category Groups
    ScrollView {
        id: tierScroll
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.minimumWidth: 0
        visible: jarvisBridge ? jarvisBridge.actionTierGroups.length > 0 : false
        clip: true
        contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        ColumnLayout {
            width: Math.max(200, tierScroll.availableWidth - 8)
            spacing: Tokens.spaceMd

            Repeater {
                model: jarvisBridge ? jarvisBridge.actionTierGroups : []

                delegate: Rectangle {
                    id: groupCard
                    required property var modelData
                    readonly property string catName: String(modelData.category || "Other")
                    readonly property int catCount: Number(modelData.count || 0)
                    readonly property int catCustom: Number(modelData.customCount || 0)
                    readonly property bool collapsed: root.isCategoryCollapsed(catName)

                    Layout.fillWidth: true
                    implicitHeight: groupCol.implicitHeight + 2
                    radius: Tokens.radiusLg
                    color: Tokens.bgSurface
                    border.width: 1
                    border.color: catCustom > 0 ? Tokens.accentBorder : Tokens.border

                    ColumnLayout {
                        id: groupCol
                        width: parent.width
                        spacing: 0

                        // Category Header + Bulk Set Controls
                        Rectangle {
                            Layout.fillWidth: true
                            height: 44
                            radius: Tokens.radiusLg
                            color: catHeaderHover.containsMouse ? Tokens.bgMuted : Tokens.bgSubtle

                            // Square off bottom corners when expanded
                            Rectangle {
                                visible: !groupCard.collapsed
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: Tokens.radiusLg
                                color: parent.color
                            }

                            Rectangle {
                                visible: !groupCard.collapsed
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 1
                                color: Tokens.border
                            }

                            MouseArea {
                                id: catHeaderHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.toggleCategory(groupCard.catName)
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                spacing: Tokens.spaceSm

                                StudioIcon {
                                    name: groupCard.collapsed ? "chevron_right" : "chevron_down"
                                    size: 14
                                    color: Tokens.textSecondary
                                }

                                Text {
                                    text: groupCard.catName
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    font.weight: Font.DemiBold
                                    color: Tokens.textPrimary
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                }

                                StudioBadge {
                                    text: String(groupCard.catCount)
                                    tone: "neutral"
                                }

                                StudioBadge {
                                    visible: groupCard.catCustom > 0
                                    text: groupCard.catCustom + " custom"
                                    tone: "accent"
                                }

                                Item { Layout.fillWidth: true }

                                // Bulk Category Tier Pills
                                Row {
                                    spacing: 4
                                    Repeater {
                                        model: [
                                            { label: "All T1", tier: "safe", ink: Tokens.success, bg: Tokens.successSoft },
                                            { label: "All T2", tier: "confirm", ink: Tokens.warning, bg: Tokens.warningSoft },
                                            { label: "All T3", tier: "restricted", ink: Tokens.danger, bg: Tokens.dangerSoft }
                                        ]
                                        delegate: Rectangle {
                                            required property var modelData
                                            height: 24
                                            implicitWidth: bulkLbl.implicitWidth + 14
                                            radius: Tokens.radiusSm
                                            color: bulkMouse.containsMouse ? modelData.bg : Tokens.bgSurface
                                            border.width: 1
                                            border.color: bulkMouse.containsMouse ? modelData.ink : Tokens.border

                                            Text {
                                                id: bulkLbl
                                                anchors.centerIn: parent
                                                text: modelData.label
                                                font.family: Tokens.fontFamily
                                                font.pixelSize: Tokens.font2Xs
                                                font.weight: Font.DemiBold
                                                color: bulkMouse.containsMouse ? modelData.ink : Tokens.textSecondary
                                            }

                                            MouseArea {
                                                id: bulkMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    if (jarvisBridge) {
                                                        jarvisBridge.setCategoryToolTier(groupCard.catName, modelData.tier)
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    Rectangle {
                                        visible: groupCard.catCustom > 0
                                        height: 24
                                        implicitWidth: bulkResetLbl.implicitWidth + 14
                                        radius: Tokens.radiusSm
                                        color: bulkResetMouse.containsMouse ? Tokens.dangerSoft : Tokens.bgSurface
                                        border.width: 1
                                        border.color: bulkResetMouse.containsMouse ? Tokens.danger : Tokens.border

                                        Text {
                                            id: bulkResetLbl
                                            anchors.centerIn: parent
                                            text: "Reset"
                                            font.family: Tokens.fontFamily
                                            font.pixelSize: Tokens.font2Xs
                                            font.weight: Font.Medium
                                            color: bulkResetMouse.containsMouse ? Tokens.danger : Tokens.textSecondary
                                        }

                                        MouseArea {
                                            id: bulkResetMouse
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                if (jarvisBridge) {
                                                    jarvisBridge.setCategoryToolTier(groupCard.catName, "default")
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // Expanded Tool Rows
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: !groupCard.collapsed
                            spacing: 0

                            Repeater {
                                model: groupCard.modelData.tools || []

                                delegate: Item {
                                    id: toolRow
                                    required property var modelData
                                    required property int index
                                    readonly property string tName: String(modelData.name || "")
                                    readonly property string tDesc: String(modelData.description || "")
                                    readonly property string tEff: String(modelData.effectiveTier || "confirm")
                                    readonly property string tBase: String(modelData.baselineTier || "confirm")
                                    readonly property bool tPreset: String(modelData.presetTier || "").length > 0
                                    readonly property bool tCustom: Boolean(modelData.isCustom)

                                    Layout.fillWidth: true
                                    height: 52

                                    Rectangle {
                                        visible: toolRow.index > 0
                                        anchors.top: parent.top
                                        anchors.left: parent.left
                                        anchors.right: parent.right
                                        anchors.leftMargin: 12
                                        anchors.rightMargin: 12
                                        height: 1
                                        color: Tokens.border
                                        opacity: 0.65
                                    }

                                    Rectangle {
                                        anchors.fill: parent
                                        anchors.margins: 1
                                        radius: Tokens.radiusSm
                                        color: toolRow.tCustom ? Tokens.accentSoft : "transparent"
                                        opacity: toolRow.tCustom ? 0.35 : 0.0
                                    }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 14
                                        anchors.rightMargin: 12
                                        spacing: Tokens.spaceMd

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.preferredWidth: 0
                                            spacing: 1

                                            RowLayout {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                spacing: 6

                                                Text {
                                                    text: toolRow.tName
                                                    font.family: Tokens.monoFamily
                                                    font.pixelSize: Tokens.fontXs
                                                    font.weight: Font.DemiBold
                                                    color: Tokens.textPrimary
                                                    Layout.maximumWidth: 320
                                                    Layout.minimumWidth: 0
                                                    elide: Text.ElideRight
                                                }

                                                StudioBadge {
                                                    visible: toolRow.tCustom
                                                    text: "Custom"
                                                    tone: "accent"
                                                }

                                                Text {
                                                    visible: toolRow.tCustom
                                                    text: (toolRow.tPreset ? "Preset: " : "Default: ") + root.tierShortLabel(toolRow.tBase)
                                                    font.family: Tokens.fontFamily
                                                    font.pixelSize: Tokens.font2Xs
                                                    color: Tokens.textMuted
                                                }

                                                Item { Layout.fillWidth: true }
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 0
                                                Layout.preferredWidth: 0
                                                text: toolRow.tDesc
                                                font.family: Tokens.fontFamily
                                                font.pixelSize: Tokens.font2Xs
                                                color: Tokens.textSecondary
                                                elide: Text.ElideRight
                                                ToolTip.visible: descHover.hovered && truncated
                                                ToolTip.text: toolRow.tDesc
                                                HoverHandler { id: descHover }
                                            }
                                        }

                                        // Reset individual custom override back to preset/default
                                        Rectangle {
                                            visible: toolRow.tCustom
                                            height: 26
                                            implicitWidth: rowResetLbl.implicitWidth + 12
                                            radius: Tokens.radiusSm
                                            color: rowResetMouse.containsMouse ? Tokens.bgMuted : "transparent"
                                            border.width: 1
                                            border.color: rowResetMouse.containsMouse ? Tokens.borderStrong : Tokens.border

                                            Text {
                                                id: rowResetLbl
                                                anchors.centerIn: parent
                                                text: "Reset"
                                                font.family: Tokens.fontFamily
                                                font.pixelSize: Tokens.font2Xs
                                                color: Tokens.textSecondary
                                            }

                                            MouseArea {
                                                id: rowResetMouse
                                                anchors.fill: parent
                                                hoverEnabled: true
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    if (jarvisBridge) {
                                                        jarvisBridge.setToolTierOverride(toolRow.tName, "default")
                                                    }
                                                }
                                            }
                                        }

                                        // Inline Segmented Pill Control: [T1] [T2] [T3] [Off]
                                        Rectangle {
                                            height: 28
                                            implicitWidth: pillRow.implicitWidth + 4
                                            radius: Tokens.radiusMd
                                            color: Tokens.bgMuted
                                            border.width: 1
                                            border.color: Tokens.border

                                            Row {
                                                id: pillRow
                                                anchors.centerIn: parent
                                                spacing: 2

                                                Repeater {
                                                    model: [
                                                        { id: "safe", label: "T1", tip: "Tier 1 — Auto-allow immediately", ink: Tokens.success, bg: Tokens.successSoft },
                                                        { id: "confirm", label: "T2", tip: "Tier 2 — Ask once before running", ink: Tokens.warning, bg: Tokens.warningSoft },
                                                        { id: "restricted", label: "T3", tip: "Tier 3 — Ask twice with warning", ink: Tokens.danger, bg: Tokens.dangerSoft },
                                                        { id: "disabled", label: "Off", tip: "Disabled — Block this action completely", ink: Tokens.textPrimary, bg: Tokens.bgSurface }
                                                    ]

                                                    delegate: Rectangle {
                                                        required property var modelData
                                                        readonly property bool active: toolRow.tEff === modelData.id

                                                        width: 38
                                                        height: 24
                                                        radius: Tokens.radiusSm
                                                        color: active
                                                            ? modelData.bg
                                                            : (pillMouse.containsMouse ? Tokens.bgHover : "transparent")
                                                        border.width: activeFocus ? 2 : (active ? 1 : 0)
                                                        border.color: activeFocus ? Tokens.borderFocus : (active ? modelData.ink : "transparent")
                                                        activeFocusOnTab: true
                                                        Accessible.role: Accessible.RadioButton
                                                        Accessible.name: toolRow.tName + " " + modelData.tip

                                                        Keys.onSpacePressed: {
                                                            if (jarvisBridge) jarvisBridge.setToolTierOverride(toolRow.tName, modelData.id)
                                                        }
                                                        Keys.onReturnPressed: {
                                                            if (jarvisBridge) jarvisBridge.setToolTierOverride(toolRow.tName, modelData.id)
                                                        }

                                                        ToolTip.visible: pillMouse.containsMouse
                                                        ToolTip.text: modelData.tip

                                                        Text {
                                                            anchors.centerIn: parent
                                                            text: modelData.label
                                                            font.family: Tokens.fontFamily
                                                            font.pixelSize: Tokens.fontXs
                                                            font.weight: active ? Font.Bold : Font.Medium
                                                            color: active ? modelData.ink : Tokens.textSecondary
                                                        }

                                                        MouseArea {
                                                            id: pillMouse
                                                            anchors.fill: parent
                                                            hoverEnabled: true
                                                            cursorShape: Qt.PointingHandCursor
                                                            onClicked: {
                                                                if (jarvisBridge) {
                                                                    jarvisBridge.setToolTierOverride(toolRow.tName, modelData.id)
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
                        }
                    }
                }
            }
        }
    }
}
