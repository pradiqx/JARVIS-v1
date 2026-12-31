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
                    text: "PC, Screen & Browser"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Adjust volume and brightness, share your screen, manage apps and browser tabs, or edit local files."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh PC Status"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshPcState() }
            }
        }

        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "Sound, Screen & Power", icon: "monitor" },
                { label: "Apps & Windows", icon: "sliders", badge: jarvisBridge ? jarvisBridge.windowsModel.count : 0 },
                { label: "Browser Tabs", icon: "globe", badge: jarvisBridge ? jarvisBridge.browserTabsModel.count : 0 },
                { label: "Files & Clipboard", icon: "folder" }
            ]
            onActivated: function(idx) { root.subTab = idx }
        }

        // SUB-TAB 0: Sound, Media, Screen Sharing & Power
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

                GridLayout {
                    Layout.fillWidth: true
                    columns: root.wideLayout ? 2 : 1
                    columnSpacing: Tokens.spaceLg
                    rowSpacing: Tokens.spaceLg

                    StudioCard {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Sound, Brightness & Media"
                        iconName: "speaker"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm
                            Text {
                                text: "Volume"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                font.weight: Font.Medium
                                color: Tokens.textPrimary
                                Layout.preferredWidth: 80
                            }
                            StudioSlider {
                                Layout.fillWidth: true
                                from: 0
                                to: 100
                                stepSize: 2
                                value: jarvisBridge ? jarvisBridge.systemVolume : 0
                                onMoved: { if (jarvisBridge) jarvisBridge.setSystemVolume(Math.round(value)) }
                            }
                            Text {
                                text: (jarvisBridge ? jarvisBridge.systemVolume : 0) + "%"
                                font.family: Tokens.monoFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.accent
                                Layout.preferredWidth: 40
                            }
                            StudioButton {
                                iconName: (jarvisBridge && jarvisBridge.systemMuted) ? "speaker" : "mic_off"
                                text: (jarvisBridge && jarvisBridge.systemMuted) ? "Unmute" : "Mute"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.toggleSystemMute() }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm
                            Text {
                                text: "Brightness"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                font.weight: Font.Medium
                                color: Tokens.textPrimary
                                Layout.preferredWidth: 80
                            }
                            StudioSlider {
                                Layout.fillWidth: true
                                from: 0
                                to: 100
                                stepSize: 5
                                value: jarvisBridge ? jarvisBridge.screenBrightness : 0
                                onMoved: { if (jarvisBridge) jarvisBridge.setScreenBrightness(Math.round(value)) }
                            }
                            Text {
                                text: (jarvisBridge ? jarvisBridge.screenBrightness : 0) + "%"
                                font.family: Tokens.monoFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.accent
                                Layout.preferredWidth: 40
                            }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    Layout.fillWidth: true
                                    text: (jarvisBridge && jarvisBridge.mediaTitle.length > 0)
                                        ? (jarvisBridge.mediaTitle + (jarvisBridge.mediaArtist ? " — " + jarvisBridge.mediaArtist : ""))
                                        : "No media playing right now"
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    font.weight: Font.Medium
                                    color: Tokens.textPrimary
                                    elide: Text.ElideRight
                                }
                                StudioBadge {
                                    visible: jarvisBridge ? jarvisBridge.mediaStatus.length > 0 : false
                                    text: jarvisBridge ? (jarvisBridge.mediaApp ? (jarvisBridge.mediaApp + " · " + jarvisBridge.mediaStatus) : jarvisBridge.mediaStatus) : ""
                                    tone: "neutral"
                                }
                            }
                            RowLayout {
                                spacing: Tokens.spaceSm
                                StudioButton { iconName: "skip_prev"; text: "Prev"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.mediaTransport("previous") } }
                                StudioButton { iconName: "play"; text: "Play / Pause"; variant: "primary"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.mediaTransport("play_pause") } }
                                StudioButton { iconName: "skip_next"; text: "Next"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.mediaTransport("next") } }
                                StudioButton { iconName: "stop"; text: "Stop"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.mediaTransport("stop") } }
                            }
                        }
                    }

                    StudioCard {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Screen Sharing"
                        subtitle: "Stays OFF until you turn it on and resets automatically on sleep."
                        iconName: "monitor"

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm

                            StudioSwitch {
                                label: (jarvisBridge && jarvisBridge.visionEnabled) ? "Sharing Screen" : "Screen Off"
                                checked: jarvisBridge ? jarvisBridge.visionEnabled : false
                                onToggled: { if (jarvisBridge) jarvisBridge.toggleVision() }
                            }

                            Item { Layout.fillWidth: true }

                            StudioCombo {
                                id: visionTargetBox
                                implicitWidth: 145
                                model: ["primary", "active_window", "monitor:1", "monitor:2"]
                                currentIndex: jarvisBridge ? Math.max(0, ["primary", "active_window", "monitor:1", "monitor:2"].indexOf(jarvisBridge.visionTarget)) : 0
                                onActivated: function(idx) {
                                    if (jarvisBridge) jarvisBridge.setVisionTarget(visionTargetBox.model[idx])
                                }
                            }

                            StudioButton {
                                iconName: "eye"
                                text: "Snapshot"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.captureVisionSnapshot() }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 170
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border
                            clip: true

                            Image {
                                anchors.fill: parent
                                anchors.margins: 6
                                fillMode: Image.PreserveAspectFit
                                visible: jarvisBridge ? jarvisBridge.visionPreviewUrl.length > 0 : false
                                source: jarvisBridge ? jarvisBridge.visionPreviewUrl : ""
                                cache: false
                            }

                            Text {
                                anchors.centerIn: parent
                                width: parent.width - 28
                                visible: jarvisBridge ? jarvisBridge.visionPreviewUrl.length === 0 : true
                                text: (jarvisBridge && jarvisBridge.visionBlockedReason.length > 0)
                                    ? jarvisBridge.visionBlockedReason
                                    : "Click Snapshot to preview what JARVIS sees (" + (jarvisBridge ? jarvisBridge.visionFramesSent : 0) + " frames shared)."
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                color: Tokens.textSecondary
                                horizontalAlignment: Text.AlignHCenter
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    title: "Computer Power"
                    subtitle: "Critical power actions always require explicit two-step confirmation before running."
                    iconName: "power"

                    Flow {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceSm
                        StudioButton { iconName: "lock"; text: "Lock Screen"; onClicked: { if (jarvisBridge) jarvisBridge.triggerPowerAction("lock") } }
                        StudioButton { iconName: "moon"; text: "Sleep PC"; onClicked: { if (jarvisBridge) jarvisBridge.triggerPowerAction("sleep") } }
                        StudioButton { iconName: "refresh"; text: "Restart PC"; variant: "soft_danger"; onClicked: { if (jarvisBridge) jarvisBridge.triggerPowerAction("restart") } }
                        StudioButton { iconName: "power"; text: "Shut Down"; variant: "soft_danger"; onClicked: { if (jarvisBridge) jarvisBridge.triggerPowerAction("shutdown") } }
                    }
                }
            }
        }

        // SUB-TAB 1: Apps & Open Windows
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            spacing: Tokens.spaceMd

            StudioCard {
                Layout.fillWidth: true
                compact: true
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioField {
                        id: appQuickInput
                        Layout.fillWidth: true
                        leadingIcon: "search"
                        clearable: true
                        placeholderText: "Filter installed apps and open windows, or type an app name to launch..."
                        onTextChanged: {
                            if (jarvisBridge) {
                                jarvisBridge.refreshApps(text)
                                jarvisBridge.refreshWindows(text)
                            }
                        }
                        onAccepted: {
                            if (jarvisBridge && text.trim().length > 0) jarvisBridge.launchApp(text)
                        }
                    }

                    StudioButton {
                        iconName: "play"
                        text: "Launch App"
                        variant: "primary"
                        enabled: appQuickInput.text.trim().length > 0
                        onClicked: { if (jarvisBridge) jarvisBridge.launchApp(appQuickInput.text) }
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                columns: root.wideLayout ? 2 : 1
                columnSpacing: Tokens.spaceLg
                rowSpacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    title: "Installed Start Menu Apps"
                    iconName: "sparkles"
                    compact: true

                    ListView {
                        id: appsList
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.appsModel : null
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                        delegate: Rectangle {
                            required property string name
                            required property string queryKey
                            width: appsList.width
                            height: 40
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: name
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    color: Tokens.textPrimary
                                    elide: Text.ElideRight
                                }
                                StudioButton {
                                    iconName: "play"
                                    text: "Open"
                                    compact: true
                                    onClicked: { if (jarvisBridge) jarvisBridge.launchApp(queryKey) }
                                }
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    title: "Open Desktop Windows"
                    iconName: "monitor"
                    compact: true

                    ListView {
                        id: winList
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.windowsModel : null
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                        delegate: Rectangle {
                            required property string title
                            required property string processName
                            width: winList.width
                            height: 46
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    Text { Layout.fillWidth: true; text: title; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary; elide: Text.ElideRight }
                                    Text { text: processName; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted }
                                }
                                StudioButton { text: "Focus"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.focusWindow(title) } }
                                StudioButton { iconName: "close"; variant: "soft_danger"; compact: true; ToolTip.visible: hovered; ToolTip.text: "Close window"; onClicked: { if (jarvisBridge) jarvisBridge.closeWindow(title) } }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 2: Browser Tabs (CDP Bridge)
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            title: "Chrome / Edge Browser Tabs"
            subtitle: jarvisBridge ? jarvisBridge.browserStatusText : ""
            iconName: "globe"

            headerActions: [
                StudioButton {
                    iconName: "refresh"
                    text: "Refresh Tabs"
                    compact: true
                    onClicked: { if (jarvisBridge) jarvisBridge.refreshBrowserTabs() }
                }
            ]

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioField {
                    id: newTabUrlField
                    Layout.fillWidth: true
                    leadingIcon: "globe"
                    clearable: true
                    placeholderText: "Enter URL to open in isolated browser (e.g. https://github.com)..."
                    onAccepted: {
                        if (jarvisBridge && text.trim().length > 0) {
                            jarvisBridge.browserNewTab(text)
                            text = ""
                        }
                    }
                }

                StudioButton {
                    iconName: "plus"
                    text: "Open Tab"
                    variant: "primary"
                    onClicked: {
                        if (jarvisBridge && newTabUrlField.text.trim().length > 0) {
                            jarvisBridge.browserNewTab(newTabUrlField.text)
                            newTabUrlField.text = ""
                        }
                    }
                }
            }

            EmptyStateCard {
                Layout.fillWidth: true
                visible: browserList.count === 0
                iconName: "globe"
                heading: "No browser tabs connected"
                explanation: "Open a URL above to launch Chrome/Edge with isolated CDP tab control."
            }

            ListView {
                id: browserList
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: count > 0
                clip: true
                spacing: 6
                model: jarvisBridge ? jarvisBridge.browserTabsModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string targetId
                    required property string title
                    required property string url
                    required property bool isActive
                    width: browserList.width
                    height: 52
                    radius: Tokens.radiusMd
                    color: isActive ? Tokens.accentSoft : Tokens.bgSubtle
                    border.width: 1
                    border.color: isActive ? Tokens.accentBorder : Tokens.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 10

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            RowLayout {
                                spacing: 6
                                Text { Layout.fillWidth: true; text: title || "Untitled Tab"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary; elide: Text.ElideRight }
                                StudioBadge { visible: isActive; text: "Active"; tone: "accent" }
                            }
                            Text { Layout.fillWidth: true; text: url; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted; elide: Text.ElideRight }
                        }

                        StudioButton { text: "Switch"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.browserSwitchTab(targetId) } }
                        StudioButton { iconName: "close"; variant: "soft_danger"; compact: true; ToolTip.visible: hovered; ToolTip.text: "Close browser tab"; onClicked: { if (jarvisBridge) jarvisBridge.browserCloseTab(targetId) } }
                    }
                }
            }
        }

        // SUB-TAB 3: Split-Pane File Explorer, Editor & Clipboard
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 3
            title: "Folders, Files & Clipboard"
            subtitle: jarvisBridge ? jarvisBridge.currentFolder : ""
            iconName: "folder"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioButton { iconName: "chevron_left"; text: "Up"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.openParentFolder() } }
                StudioButton { iconName: "folder"; text: "Choose Folder..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.browseFolderNative() } }
                StudioField {
                    id: fileFilterField
                    Layout.fillWidth: true
                    leadingIcon: "search"
                    clearable: true
                    placeholderText: "Filter files in current folder..."
                    onTextChanged: { if (jarvisBridge) jarvisBridge.filterFolder(text) }
                }
                StudioButton { text: "Preview Organize"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.organizeCurrentFolder(true) } }
                StudioButton { text: "Organize"; variant: "primary"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.organizeCurrentFolder(false) } }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Tokens.spaceLg

                ListView {
                    id: fileList
                    Layout.preferredWidth: 320
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: jarvisBridge ? jarvisBridge.filesModel : null
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                    delegate: Rectangle {
                        required property string name
                        required property string path
                        required property bool isDir
                        required property string sizeDisplay
                        readonly property bool sel: jarvisBridge ? jarvisBridge.selectedFilePath === path : false

                        width: fileList.width
                        height: 38
                        radius: Tokens.radiusSm
                        color: sel ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: sel ? Tokens.accentBorder : Tokens.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6
                            StudioIcon { name: isDir ? "folder" : "book"; size: 14; color: isDir ? Tokens.accent : Tokens.textMuted }
                            Text {
                                Layout.fillWidth: true
                                text: name
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                font.weight: sel ? Font.DemiBold : Font.Normal
                                color: Tokens.textPrimary
                                elide: Text.ElideRight
                            }
                            Text {
                                text: sizeDisplay
                                font.family: Tokens.monoFamily
                                font.pixelSize: Tokens.font2Xs
                                color: Tokens.textMuted
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: { if (jarvisBridge) jarvisBridge.selectFile(path) }
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Tokens.spaceSm

                    RowLayout {
                        Layout.fillWidth: true
                        Text {
                            Layout.fillWidth: true
                            text: (jarvisBridge && jarvisBridge.selectedFileName.length > 0)
                                ? (jarvisBridge.selectedFileName + " · " + jarvisBridge.selectedFileMeta)
                                : "Select a file on the left to inspect or edit"
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontSm
                            font.weight: Font.Medium
                            color: Tokens.textPrimary
                            elide: Text.ElideRight
                        }
                        StudioButton {
                            visible: jarvisBridge ? jarvisBridge.selectedFilePath.length > 0 : false
                            iconName: "check"
                            text: "Save"
                            variant: "primary"
                            compact: true
                            onClicked: { if (jarvisBridge) jarvisBridge.saveCurrentFileContent(fileEditor.text) }
                        }
                        StudioButton {
                            visible: jarvisBridge ? jarvisBridge.selectedFilePath.length > 0 : false
                            iconName: "trash"
                            text: "Recycle"
                            variant: "soft_danger"
                            compact: true
                            onClicked: {
                                if (!jarvisBridge) return
                                var win = root.Window.window
                                if (win && typeof win.confirmUiAction === "function") {
                                    win.confirmUiAction(
                                        "Move file to Recycle Bin?",
                                        "Move '" + jarvisBridge.selectedFileName + "' to the Windows Recycle Bin?",
                                        "Move to Recycle Bin",
                                        true,
                                        function() { jarvisBridge.recycleSelectedFile() }
                                    )
                                } else {
                                    jarvisBridge.recycleSelectedFile()
                                }
                            }
                        }
                    }

                    StudioTextArea {
                        id: fileEditor
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        monospace: true
                        placeholderText: "File preview or editor contents..."
                    }
                }
            }

            Connections {
                target: jarvisBridge ? jarvisBridge : null
                function onFilesChanged() {
                    fileEditor.text = jarvisBridge.selectedFileContent
                    clipField.text = jarvisBridge.clipboardText
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioField {
                    id: clipField
                    Layout.fillWidth: true
                    leadingIcon: "copy"
                    clearable: true
                    placeholderText: "Windows clipboard contents..."
                }
                StudioButton { iconName: "refresh"; text: "Read Clipboard"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.readClipboard() } }
                StudioButton { iconName: "copy"; text: "Copy Text"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.writeClipboard(clipField.text) } }
            }
        }
    }
}
