import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ScrollView {
    id: root
    property bool wideLayout: width >= 760
    clip: true
    contentWidth: availableWidth
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

    ColumnLayout {
        width: Math.max(200, parent.width - 4)
        spacing: Tokens.spaceLg

        // 1. Independent Audio Mode Switcher
        StudioCard {
            Layout.fillWidth: true
            title: "Audio Mode (Zero-Restart Live Switch)"
            subtitle: "Switch between your existing System Audio setup and Bluetooth Earbuds without overwriting your default mic/speaker settings."
            iconName: "headphones"
            compact: true

            GridLayout {
                Layout.fillWidth: true
                columns: root.wideLayout ? 2 : 1
                columnSpacing: Tokens.spaceLg
                rowSpacing: Tokens.spaceMd

                // System Audio Card
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: sysModeCol.implicitHeight + 24
                    radius: Tokens.radiusLg
                    color: (jarvisBridge && jarvisBridge.audioMode === "system") ? Tokens.accentSoft : Tokens.bgSubtle
                    border.width: (jarvisBridge && jarvisBridge.audioMode === "system") ? 2 : 1
                    border.color: (jarvisBridge && jarvisBridge.audioMode === "system") ? Tokens.accent : Tokens.border

                    ColumnLayout {
                        id: sysModeCol
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            StudioIcon { name: "speaker"; size: 18; color: Tokens.accent }
                            Text {
                                Layout.fillWidth: true
                                text: "System Audio"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontMd
                                font.weight: Font.DemiBold
                                color: Tokens.textPrimary
                            }
                            StudioBadge {
                                visible: jarvisBridge && jarvisBridge.audioMode === "system"
                                text: "Active"
                                tone: "success"
                                showDot: true
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: "Preserves your configured PC microphone and speakers even if Bluetooth earbuds disconnect."
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textSecondary
                            wrapMode: Text.WordWrap
                        }

                        StudioButton {
                            text: (jarvisBridge && jarvisBridge.audioMode === "system") ? "Using System Audio" : "Switch to System Audio"
                            variant: (jarvisBridge && jarvisBridge.audioMode === "system") ? "secondary" : "primary"
                            compact: true
                            enabled: jarvisBridge ? (jarvisBridge.audioMode !== "system" && !jarvisBridge.actionBusy) : false
                            onClicked: { if (jarvisBridge) jarvisBridge.setAudioMode("system") }
                        }
                    }
                }

                // Bluetooth Earbuds Card
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: ebModeCol.implicitHeight + 24
                    radius: Tokens.radiusLg
                    color: (jarvisBridge && jarvisBridge.audioMode === "earbuds") ? Tokens.accentSoft : Tokens.bgSubtle
                    border.width: (jarvisBridge && jarvisBridge.audioMode === "earbuds") ? 2 : 1
                    border.color: (jarvisBridge && jarvisBridge.audioMode === "earbuds") ? Tokens.accent : Tokens.border

                    ColumnLayout {
                        id: ebModeCol
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            StudioIcon { name: "headphones"; size: 18; color: Tokens.accent }
                            Text {
                                Layout.fillWidth: true
                                text: "Bluetooth Earbuds"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontMd
                                font.weight: Font.DemiBold
                                color: Tokens.textPrimary
                            }
                            StudioBadge {
                                visible: jarvisBridge && jarvisBridge.audioMode === "earbuds"
                                text: "Active"
                                tone: "success"
                                showDot: true
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: "Target: " + (jarvisBridge ? jarvisBridge.earbudsTargetName : "OnePlus Nord Buds 4 Pro") + " — " + (jarvisBridge ? jarvisBridge.earbudsStatusText : "Not checked")
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textSecondary
                            wrapMode: Text.WordWrap
                        }

                        StudioButton {
                            text: (jarvisBridge && jarvisBridge.audioMode === "earbuds") ? "Earbuds Mode Enabled" : "Enable Earbuds Mode"
                            variant: (jarvisBridge && jarvisBridge.audioMode === "earbuds") ? "secondary" : "primary"
                            compact: true
                            enabled: jarvisBridge ? (jarvisBridge.audioMode !== "earbuds" && !jarvisBridge.actionBusy) : false
                            onClicked: { if (jarvisBridge) jarvisBridge.setAudioMode("earbuds") }
                        }
                    }
                }
            }
        }

        // 2. Target Device Info, Status & Tests
        StudioCard {
            Layout.fillWidth: true
            title: jarvisBridge ? jarvisBridge.earbudsTargetName : "OnePlus Nord Buds 4 Pro"
            subtitle: jarvisBridge ? jarvisBridge.earbudsDeviceInfo : "Click Refresh Devices to scan Windows Bluetooth audio endpoints."
            iconName: "activity"
            compact: true

            headerActions: [
                StudioBadge {
                    text: jarvisBridge ? jarvisBridge.earbudsStatusText : "Unknown"
                    tone: (jarvisBridge && jarvisBridge.earbudsConnected)
                        ? ((jarvisBridge && jarvisBridge.earbudsMicActive) ? "success" : "warning")
                        : "neutral"
                    showDot: true
                },
                StudioButton {
                    iconName: "refresh"
                    text: "Refresh Devices"
                    compact: true
                    onClicked: { if (jarvisBridge) jarvisBridge.refreshEarbudsState() }
                }
            ]

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceMd

                Flow {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioBadge {
                        text: (jarvisBridge && jarvisBridge.earbudsOutputActive) ? "Speaker (A2DP Stereo): Ready" : "Speaker: Inactive"
                        tone: (jarvisBridge && jarvisBridge.earbudsOutputActive) ? "success" : "neutral"
                    }
                    StudioBadge {
                        text: (jarvisBridge && jarvisBridge.earbudsHfpOutputActive) ? "Call Speaker (Hands-Free): Ready" : "Call Speaker (Hands-Free): Inactive"
                        tone: (jarvisBridge && jarvisBridge.earbudsHfpOutputActive) ? "success" : "neutral"
                    }
                    StudioBadge {
                        text: (jarvisBridge && jarvisBridge.earbudsMicActive)
                            ? "Mic (Hands-Free): Live"
                            : ((jarvisBridge && jarvisBridge.earbudsMicMode === "push_to_talk" && !jarvisBridge.earbudsPttActive)
                                ? "Idle — A2DP Stereo"
                                : "Waiting for HFP Mic — Using PC Mic")
                        tone: (jarvisBridge && jarvisBridge.earbudsMicActive) ? "success" : "warning"
                    }
                }

                // Voice Input Listening Mode (Always-On HFP vs Push-to-Talk A2DP Stereo Idle)
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        Text {
                            text: "Earbuds Voice Input Mode"
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            font.weight: Font.DemiBold
                            color: Tokens.textSecondary
                        }
                        Item { Layout.fillWidth: true }
                        StudioButton {
                            iconName: "mic"
                            text: (jarvisBridge && jarvisBridge.earbudsHfpConnecting) ? "Connecting..." : "Connect Earbuds Mic (HFP)"
                            variant: "primary"
                            compact: true
                            enabled: jarvisBridge ? (!jarvisBridge.earbudsHfpConnecting && !jarvisBridge.actionBusy) : false
                            onClicked: { if (jarvisBridge) jarvisBridge.connectEarbudsMic() }
                        }
                        StudioButton {
                            iconName: "activity"
                            text: (jarvisBridge && jarvisBridge.earbudsPttActive) ? "Listening..." : "Talk Now"
                            compact: true
                            enabled: jarvisBridge ? !jarvisBridge.actionBusy : false
                            onClicked: { if (jarvisBridge) jarvisBridge.triggerEarbudsPtt() }
                        }
                    }

                    StudioSegmentedBar {
                        Layout.fillWidth: true
                        items: [
                            { label: "Always-On Mic (Hands-Free)", icon: "mic" },
                            { label: "Push-to-Talk (Stereo Idle)", icon: "headphones" }
                        ]
                        currentIndex: (jarvisBridge && jarvisBridge.earbudsMicMode === "push_to_talk") ? 1 : 0
                        onActivated: function(idx) {
                            if (jarvisBridge) jarvisBridge.setEarbudsMicMode(idx === 1 ? "push_to_talk" : "always_on")
                        }
                    }

                    // Live Mic Level Meter
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        Text {
                            text: "Live Mic Level"
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textSecondary
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            height: 8
                            radius: 4
                            color: Tokens.bgMuted
                            border.width: 1
                            border.color: Tokens.border
                            Rectangle {
                                height: parent.height
                                radius: 4
                                width: Math.max(0, Math.min(1, jarvisBridge ? (jarvisBridge.micLevel * 3.0) : 0)) * parent.width
                                color: (jarvisBridge && jarvisBridge.earbudsMicActive) ? Tokens.success : Tokens.accent
                                Behavior on width { NumberAnimation { duration: 70 } }
                            }
                        }
                    }

                    // HFP Diagnostics Banner (visible when Windows keeps HFP mic inactive)
                    Rectangle {
                        Layout.fillWidth: true
                        visible: jarvisBridge ? (!jarvisBridge.earbudsMicActive && jarvisBridge.earbudsHfpHint.length > 0) : false
                        implicitHeight: hfpDiagCol.implicitHeight + 16
                        radius: Tokens.radiusMd
                        color: Tokens.warningSoft
                        border.width: 1
                        border.color: Tokens.warning

                        ColumnLayout {
                            id: hfpDiagCol
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6
                            Text {
                                Layout.fillWidth: true
                                text: "Hands-Free mic state: " + (jarvisBridge ? jarvisBridge.earbudsHfpState : "unknown") + " — " + (jarvisBridge ? jarvisBridge.earbudsHfpHint : "")
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.textPrimary
                                wrapMode: Text.WordWrap
                            }
                            RowLayout {
                                spacing: Tokens.spaceSm
                                StudioButton {
                                    text: "Bluetooth Settings"
                                    compact: true
                                    onClicked: { if (jarvisBridge) jarvisBridge.openWindowsBluetoothSettings() }
                                }
                                StudioButton {
                                    text: "Sound Recording"
                                    compact: true
                                    onClicked: { if (jarvisBridge) jarvisBridge.openWindowsSoundRecording() }
                                }
                            }
                        }
                    }

                    // Tap-to-Talk Hotkey + HFP Options
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        Text {
                            text: "Tap-to-Talk Hotkey"
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textSecondary
                        }
                        StudioField {
                            id: pttHotkeyField
                            Layout.preferredWidth: 190
                            text: jarvisBridge ? jarvisBridge.earbudsPttHotkey : "Ctrl+Shift+Space"
                            placeholderText: "Ctrl+Shift+Space"
                        }
                        StudioButton {
                            text: "Apply Hotkey"
                            compact: true
                            onClicked: { if (jarvisBridge) jarvisBridge.setEarbudsPttHotkey(pttHotkeyField.text) }
                        }
                        Item { Layout.fillWidth: true }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceLg
                        StudioSwitch {
                            label: "Pair Hands-Free speaker while mic is open"
                            checked: jarvisBridge ? jarvisBridge.earbudsPairHfpOutput : true
                            onToggled: function(v) { if (jarvisBridge) jarvisBridge.setEarbudsPairHfpOutput(v) }
                        }
                        StudioSwitch {
                            label: "Auto-switch back when earbuds mic activates"
                            checked: jarvisBridge ? jarvisBridge.earbudsAutoWatchHfp : true
                            onToggled: function(v) { if (jarvisBridge) jarvisBridge.setEarbudsAutoWatchHfp(v) }
                        }
                    }
                }

                // Independent Mic & Speaker Override Selectors (WASAPI-preferred)
                GridLayout {
                    Layout.fillWidth: true
                    columns: root.wideLayout ? 2 : 1
                    columnSpacing: Tokens.spaceLg
                    rowSpacing: Tokens.spaceMd

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text { text: "Earbuds Microphone Override"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; font.weight: Font.DemiBold; color: Tokens.textSecondary }
                        StudioCombo {
                            id: ebMicCombo
                            Layout.fillWidth: true
                            model: {
                                var rows = ["Auto (Target Hands-Free or System Mic)"];
                                var opts = jarvisBridge ? jarvisBridge.earbudsMicOptions : [];
                                for (var i = 0; i < opts.length; i++) {
                                    rows.push(opts[i].name + " [" + opts[i].hostapi + "] #" + opts[i].deviceId);
                                }
                                return rows;
                            }
                            onActivated: function(idx) {
                                if (!jarvisBridge) return;
                                if (idx <= 0) { jarvisBridge.selectEarbudsEndpoint("input", ""); return; }
                                var opts = jarvisBridge.earbudsMicOptions;
                                if (opts[idx - 1]) jarvisBridge.selectEarbudsEndpoint("input", String(opts[idx - 1].deviceId));
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text { text: "Earbuds Speaker Override"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; font.weight: Font.DemiBold; color: Tokens.textSecondary }
                        StudioCombo {
                            id: ebSpkCombo
                            Layout.fillWidth: true
                            model: {
                                var rows = ["Auto (Target Headphones)"];
                                var opts = jarvisBridge ? jarvisBridge.earbudsSpeakerOptions : [];
                                for (var i = 0; i < opts.length; i++) {
                                    rows.push(opts[i].name + " [" + opts[i].hostapi + "] #" + opts[i].deviceId);
                                }
                                return rows;
                            }
                            onActivated: function(idx) {
                                if (!jarvisBridge) return;
                                if (idx <= 0) { jarvisBridge.selectEarbudsEndpoint("output", ""); return; }
                                var opts = jarvisBridge.earbudsSpeakerOptions;
                                if (opts[idx - 1]) jarvisBridge.selectEarbudsEndpoint("output", String(opts[idx - 1].deviceId));
                            }
                        }
                    }
                }

                // Diagnostics & Auto-Fallback Bar
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioButton {
                        iconName: "mic"
                        text: (jarvisBridge && jarvisBridge.earbudsTesting) ? "Testing..." : "Test Microphone"
                        compact: true
                        enabled: jarvisBridge ? !jarvisBridge.earbudsTesting : false
                        onClicked: { if (jarvisBridge) jarvisBridge.testEarbudsMic() }
                    }

                    StudioButton {
                        iconName: "speaker"
                        text: "Test Speaker"
                        variant: "primary"
                        compact: true
                        enabled: jarvisBridge ? !jarvisBridge.earbudsTesting : false
                        onClicked: { if (jarvisBridge) jarvisBridge.testEarbudsSpeaker() }
                    }

                    Item { Layout.fillWidth: true }

                    StudioSwitch {
                        label: "Auto-fallback to System Audio on disconnect"
                        checked: jarvisBridge ? jarvisBridge.earbudsAutoFallback : true
                        onToggled: function(v) { if (jarvisBridge) jarvisBridge.setEarbudsAutoFallback(v) }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    visible: jarvisBridge ? jarvisBridge.earbudsTestResult.length > 0 : false
                    implicitHeight: testResTxt.implicitHeight + 14
                    radius: Tokens.radiusMd
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border

                    Text {
                        id: testResTxt
                        anchors.fill: parent
                        anchors.margins: 7
                        text: jarvisBridge ? jarvisBridge.earbudsTestResult : ""
                        font.family: Tokens.monoFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textPrimary
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        // 3. All Detected Bluetooth Earbuds
        StudioCard {
            Layout.fillWidth: true
            title: "Detected Bluetooth Earbuds"
            subtitle: "OnePlus Nord Buds 4 Pro is the default target; select any other paired headset if needed."
            iconName: "speaker"
            compact: true

            EmptyStateCard {
                Layout.fillWidth: true
                visible: !jarvisBridge || jarvisBridge.earbudsDevicesList.length === 0
                iconName: "headphones"
                heading: "No Bluetooth earbuds detected"
                explanation: "Pair your OnePlus Nord Buds 4 Pro in Windows Bluetooth Settings and click Refresh Devices."
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                visible: jarvisBridge && jarvisBridge.earbudsDevicesList.length > 0

                Repeater {
                    model: jarvisBridge ? jarvisBridge.earbudsDevicesList : []
                    delegate: Rectangle {
                        required property var modelData
                        Layout.fillWidth: true
                        implicitHeight: ebRow.implicitHeight + 16
                        radius: Tokens.radiusMd
                        color: modelData.is_target ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: modelData.is_target ? Tokens.accentBorder : Tokens.border

                        RowLayout {
                            id: ebRow
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: Tokens.spaceSm

                            StudioIcon { name: "headphones"; size: 16; color: modelData.is_connected ? Tokens.success : Tokens.textMuted }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    text: modelData.name + (modelData.is_target ? "  (Target)" : "")
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    font.weight: Font.DemiBold
                                    color: Tokens.textPrimary
                                }
                                Text {
                                    text: modelData.status + (modelData.hostapi ? " · " + modelData.hostapi : "")
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontXs
                                    color: Tokens.textSecondary
                                }
                            }

                            StudioBadge {
                                text: modelData.is_connected ? "Connected" : "Paired"
                                tone: modelData.is_connected ? "success" : "neutral"
                                showDot: true
                            }

                            StudioButton {
                                text: modelData.is_target ? "Selected" : "Select Target"
                                variant: modelData.is_target ? "secondary" : "primary"
                                compact: true
                                enabled: !modelData.is_target
                                onClicked: { if (jarvisBridge) jarvisBridge.selectEarbudsTarget(modelData.name) }
                            }
                        }
                    }
                }
            }
        }
    }
}
