import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property int subTab: 0
    property int setupMode: 0 // 0 = Gmail App Password, 1 = Google OAuth Sign-In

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
                    text: "Workspace & Productivity"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: jarvisBridge ? jarvisBridge.workspaceSummaryText : ""
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
            }

            StudioBadge {
                visible: jarvisBridge ? jarvisBridge.workspaceConnected : false
                iconName: "check"
                text: {
                    if (!jarvisBridge) return ""
                    var auth = jarvisBridge.workspaceAuthMethod === "oauth" ? "OAuth2" : "App Password"
                    return jarvisBridge.gmailAddress ? (jarvisBridge.gmailAddress + " (" + auth + ")") : auth
                }
                tone: "success"
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh Status"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshWorkspaceStatus() }
            }

            StudioButton {
                visible: jarvisBridge ? jarvisBridge.workspaceConnected : false
                iconName: "close"
                text: "Disconnect"
                variant: "soft_danger"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.disconnectGoogleAccount() }
            }
        }

        // Guided Connection Card when Google Account is NOT connected
        StudioCard {
            Layout.fillWidth: true
            visible: jarvisBridge ? !jarvisBridge.workspaceConnected : true
            title: "Connect Your Google Account"
            subtitle: "Choose how JARVIS reads or sends email. Credentials stay encrypted on your PC."
            iconName: "key"
            compact: true

            StudioSegmentedBar {
                Layout.alignment: Qt.AlignLeft
                currentIndex: root.setupMode
                items: [
                    { label: "Simple: Gmail App Password", icon: "key" },
                    { label: "Full Workspace: Google OAuth2", icon: "globe" }
                ]
                onActivated: function(idx) { root.setupMode = idx }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.setupMode === 0
                spacing: Tokens.spaceSm

                Text {
                    Layout.fillWidth: true
                    text: "Google Account -> Security -> 2-Step Verification -> App passwords: create a 16-letter App Password to read, draft, triage, and send emails."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: appPwEmailField; Layout.fillWidth: true; leadingIcon: "mail"; placeholderText: "you@gmail.com" }
                    StudioField { id: appPwSecretField; Layout.fillWidth: true; echoMode: TextInput.Password; placeholderText: "16-character App Password" }
                    StudioButton {
                        iconName: "check"
                        text: "Connect Gmail"
                        variant: "primary"
                        onClicked: {
                            if (jarvisBridge) {
                                jarvisBridge.saveGmailAppPassword(appPwEmailField.text, appPwSecretField.text)
                                appPwSecretField.text = ""
                            }
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: root.setupMode === 1
                spacing: Tokens.spaceSm

                Text {
                    Layout.fillWidth: true
                    text: "Unlocks Gmail plus Google Calendar, Google Drive, and Contacts via official browser sign-in."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: oauthClientIdField; Layout.fillWidth: true; placeholderText: "Google OAuth Client ID (Desktop App)" }
                    StudioField { id: oauthClientSecretField; Layout.preferredWidth: 210; echoMode: TextInput.Password; placeholderText: "Client Secret (optional)" }
                    StudioButton {
                        text: "Save Client ID"
                        onClicked: {
                            if (jarvisBridge) jarvisBridge.saveGoogleOAuthClient(oauthClientIdField.text, oauthClientSecretField.text)
                        }
                    }
                    StudioButton {
                        iconName: "globe"
                        text: "Sign In with Google"
                        variant: "primary"
                        onClicked: { if (jarvisBridge) jarvisBridge.startGoogleSignIn() }
                    }
                }
            }
        }

        // Pro Segmented Sub-Navigation
        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "Mail Inbox", icon: "mail" },
                { label: "Compose & Drafts", icon: "send" },
                { label: "Calendar", icon: "calendar" },
                { label: "Drive & Contacts", icon: "folder" },
                { label: "Notes, Tasks & Timers", icon: "clock", badge: jarvisBridge ? (jarvisBridge.alertsModel.count + jarvisBridge.notesModel.count) : 0 },
                { label: "Telegram Gateway", icon: "chat", badge: jarvisBridge ? jarvisBridge.telegramPairedCount : 0 }
            ]
            onActivated: function(idx) {
                root.subTab = idx
                if (jarvisBridge) {
                    jarvisBridge.notifySubTabChanged(idx)
                    if (idx === 0 && jarvisBridge.workspaceConnected) jarvisBridge.loadGmailInbox(mailLabelBox.currentText, mailQueryField.text)
                    else if (idx === 1 && jarvisBridge.workspaceConnected) jarvisBridge.loadGmailDrafts()
                    else if (idx === 2 && jarvisBridge.workspaceCanWrite) jarvisBridge.loadCalendarEvents(calQ.text)
                    else if (idx === 3 && jarvisBridge.workspaceCanWrite) jarvisBridge.loadDriveFiles(driveQ.text)
                    else if (idx === 4) jarvisBridge.loadProductivity()
                    else if (idx === 5) jarvisBridge.refreshTelegramStatus()
                }
            }
        }

        // SUB-TAB 0: Mail Inbox + Split Reader
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 0
            title: "Gmail Inbox"
            iconName: "mail"

            EmptyStateCard {
                Layout.fillWidth: true
                visible: jarvisBridge ? !jarvisBridge.workspaceConnected : true
                iconName: "mail"
                heading: "Connect Gmail above to view your inbox"
                explanation: "Read threads, download attachments to your Knowledge Base, star, archive, and reply safely."
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: jarvisBridge ? jarvisBridge.workspaceConnected : false
                spacing: Tokens.spaceMd

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioCombo { id: mailLabelBox; implicitWidth: 130; model: ["INBOX", "UNREAD", "STARRED", "SENT", "DRAFTS", "ALL"] }
                    StudioField {
                        id: mailQueryField
                        Layout.fillWidth: true
                        leadingIcon: "search"
                        clearable: true
                        placeholderText: "Search emails..."
                        onAccepted: { if (jarvisBridge) jarvisBridge.loadGmailInbox(mailLabelBox.currentText, text) }
                    }
                    StudioButton {
                        iconName: "refresh"
                        text: "Load Mail"
                        variant: "primary"
                        onClicked: { if (jarvisBridge) jarvisBridge.loadGmailInbox(mailLabelBox.currentText, mailQueryField.text) }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: Tokens.spaceLg

                    ListView {
                        id: mailList
                        Layout.preferredWidth: 340
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.gmailMessagesModel : null
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                        delegate: Rectangle {
                            required property string itemId
                            required property string sender
                            required property string subject
                            required property string snippet
                            required property bool unread
                            readonly property bool sel: jarvisBridge ? jarvisBridge.selectedEmailId === itemId : false

                            width: mailList.width
                            height: 70
                            radius: Tokens.radiusMd
                            color: sel ? Tokens.accentSoft : Tokens.bgSubtle
                            border.width: 1
                            border.color: sel ? Tokens.accentBorder : (unread ? Tokens.accent : Tokens.border)

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 9
                                spacing: 2
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Rectangle { visible: unread; width: 7; height: 7; radius: 4; color: Tokens.accent }
                                    Text { Layout.fillWidth: true; text: subject; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: unread ? Font.Bold : Font.Medium; color: Tokens.textPrimary; elide: Text.ElideRight }
                                }
                                Text { Layout.fillWidth: true; text: sender; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary; elide: Text.ElideRight }
                                Text { Layout.fillWidth: true; text: snippet; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted; elide: Text.ElideRight }
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: { if (jarvisBridge) jarvisBridge.openEmailMessage(itemId) }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: Tokens.spaceSm

                        EmptyStateCard {
                            Layout.fillWidth: true
                            visible: jarvisBridge ? jarvisBridge.selectedEmailId.length === 0 : true
                            iconName: "mail"
                            heading: "Select an email to read"
                            explanation: "Click Load Mail above and select any conversation on the left."
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            visible: jarvisBridge ? jarvisBridge.selectedEmailId.length > 0 : false
                            spacing: Tokens.spaceSm

                            Text {
                                Layout.fillWidth: true
                                text: jarvisBridge ? jarvisBridge.selectedEmailSubject : ""
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontMd
                                font.weight: Font.DemiBold
                                color: Tokens.textPrimary
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                Layout.fillWidth: true
                                text: jarvisBridge ? ("From: " + jarvisBridge.selectedEmailFrom + " · " + jarvisBridge.selectedEmailDate) : ""
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.textSecondary
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                spacing: Tokens.spaceSm
                                StudioButton {
                                    text: (jarvisBridge && jarvisBridge.selectedEmailUnread) ? "Mark Read" : "Mark Unread"
                                    compact: true
                                    onClicked: {
                                        if (jarvisBridge) jarvisBridge.modifyEmail(jarvisBridge.selectedEmailId, jarvisBridge.selectedEmailUnread ? "mark_read" : "mark_unread")
                                    }
                                }
                                StudioButton {
                                    text: (jarvisBridge && jarvisBridge.selectedEmailStarred) ? "Unstar" : "Star"
                                    compact: true
                                    onClicked: {
                                        if (jarvisBridge) jarvisBridge.modifyEmail(jarvisBridge.selectedEmailId, jarvisBridge.selectedEmailStarred ? "unstar" : "star")
                                    }
                                }
                                StudioButton { text: "Archive"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.modifyEmail(jarvisBridge.selectedEmailId, "archive") } }
                                StudioButton { iconName: "trash"; text: "Trash"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.modifyEmail(jarvisBridge.selectedEmailId, "trash") } }
                            }

                            StudioTextArea {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                readOnly: true
                                text: jarvisBridge ? jarvisBridge.selectedEmailBody : ""
                            }

                            Repeater {
                                model: jarvisBridge ? jarvisBridge.gmailAttachmentsModel : null
                                delegate: Rectangle {
                                    required property string filename
                                    required property string sizeDisplay
                                    Layout.fillWidth: true
                                    height: 40
                                    radius: Tokens.radiusSm
                                    color: Tokens.bgSubtle
                                    border.width: 1
                                    border.color: Tokens.border
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.margins: 6
                                        spacing: 8
                                        Text { Layout.fillWidth: true; text: filename + " (" + sizeDisplay + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                                        StudioButton { iconName: "download"; text: "Save..."; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.saveEmailAttachment(filename, false) } }
                                        StudioButton { iconName: "book"; text: "Add to Docs"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.saveEmailAttachment(filename, true) } }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 1: Compose & Drafts
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            title: "Compose Email & Drafts"
            subtitle: "Sending always shows a confirmation screen first so nothing goes out by mistake."
            iconName: "send"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioField { id: compTo; Layout.fillWidth: true; placeholderText: "To (recipient@domain.com)" }
                StudioField { id: compCc; Layout.preferredWidth: 240; placeholderText: "Cc (optional)" }
            }
            StudioField { id: compSubj; Layout.fillWidth: true; placeholderText: "Subject" }
            StudioTextArea {
                id: compBody
                Layout.fillWidth: true
                minHeight: 140
                placeholderText: "Write your message..."
            }
            RowLayout {
                Layout.fillWidth: true
                StudioButton { iconName: "refresh"; text: "Refresh Drafts"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.loadGmailDrafts() } }
                Item { Layout.fillWidth: true }
                StudioButton {
                    text: "Save Draft"
                    enabled: jarvisBridge ? !jarvisBridge.actionBusy : true
                    onClicked: { if (jarvisBridge) jarvisBridge.sendOrDraftEmail("draft", compTo.text, compSubj.text, compBody.text, compCc.text) }
                }
                StudioButton {
                    iconName: "send"
                    text: "Send Email"
                    variant: "primary"
                    enabled: jarvisBridge ? (!jarvisBridge.actionBusy && compTo.text.trim().length > 0) : false
                    onClicked: { if (jarvisBridge) jarvisBridge.sendOrDraftEmail("send", compTo.text, compSubj.text, compBody.text, compCc.text) }
                }
            }

            Connections {
                target: jarvisBridge ? jarvisBridge : null
                function onFormCleared(formId) {
                    if (formId === "compose_email") {
                        compTo.text = ""
                        compCc.text = ""
                        compSubj.text = ""
                        compBody.text = ""
                    }
                }
            }

            ListView {
                id: draftsList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 4
                model: jarvisBridge ? jarvisBridge.gmailDraftsModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string itemId
                    required property string to
                    required property string subject
                    width: draftsList.width
                    height: 42
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        Text { Layout.fillWidth: true; text: subject + (to ? " -> " + to : ""); font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                        StudioButton { iconName: "send"; text: "Send"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.sendDraft(itemId) } }
                        StudioButton { iconName: "trash"; text: "Delete"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.deleteDraft(itemId) } }
                    }
                }
            }
        }

        // SUB-TAB 2: Google Calendar
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            title: "Google Calendar"
            iconName: "calendar"

            EmptyStateCard {
                Layout.fillWidth: true
                visible: jarvisBridge ? !jarvisBridge.workspaceCanWrite : true
                iconName: "calendar"
                heading: "Google Calendar requires OAuth2 Sign-In"
                explanation: "App Password mode covers Gmail only. Sign in with Google OAuth2 above to read and manage Calendar events."
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: jarvisBridge ? jarvisBridge.workspaceCanWrite : false
                spacing: Tokens.spaceMd

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: calQ; Layout.fillWidth: true; leadingIcon: "search"; clearable: true; placeholderText: "Filter calendar events..." }
                    StudioButton { iconName: "refresh"; text: "Load Upcoming"; variant: "primary"; onClicked: { if (jarvisBridge) jarvisBridge.loadCalendarEvents(calQ.text) } }
                }

                ListView {
                    id: calList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: jarvisBridge ? jarvisBridge.calendarEventsModel : null
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                    delegate: Rectangle {
                        required property string itemId
                        required property string summary
                        required property string start
                        required property string location
                        width: calList.width
                        height: 48
                        radius: Tokens.radiusMd
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text { text: summary; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary; elide: Text.ElideRight; Layout.fillWidth: true }
                                Text { text: start + (location ? " · " + location : ""); font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            }
                            StudioButton { iconName: "trash"; text: "Delete"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.deleteCalendarEvent(itemId) } }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: evSummary; Layout.fillWidth: true; placeholderText: "Event title" }
                    StudioField { id: evStart; Layout.preferredWidth: 190; placeholderText: "Start ISO e.g. 2026-12-30T10:00:00+05:30" }
                    StudioField { id: evEnd; Layout.preferredWidth: 190; placeholderText: "End ISO" }
                    StudioButton {
                        iconName: "plus"
                        text: "Create Event"
                        variant: "primary"
                        onClicked: { if (jarvisBridge) jarvisBridge.createCalendarEvent(evSummary.text, evStart.text, evEnd.text, "", "") }
                    }
                }
            }
        }

        // SUB-TAB 3: Drive & Contacts
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 3
            title: "Google Drive & Contacts"
            iconName: "folder"

            EmptyStateCard {
                Layout.fillWidth: true
                visible: jarvisBridge ? !jarvisBridge.workspaceCanWrite : true
                iconName: "folder"
                heading: "Google Drive & Contacts require OAuth2 Sign-In"
                explanation: "Sign in with Google OAuth2 above to search Drive documents and Contacts."
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: jarvisBridge ? jarvisBridge.workspaceCanWrite : false
                spacing: Tokens.spaceMd

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: driveQ; Layout.fillWidth: true; leadingIcon: "search"; clearable: true; placeholderText: "Search Google Drive files..." }
                    StudioButton { iconName: "search"; text: "Search Drive"; variant: "primary"; onClicked: { if (jarvisBridge) jarvisBridge.loadDriveFiles(driveQ.text) } }
                }

                ListView {
                    id: driveList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: jarvisBridge ? jarvisBridge.driveFilesModel : null
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                    delegate: Rectangle {
                        required property string itemId
                        required property string name
                        required property string sizeDisplay
                        width: driveList.width
                        height: 40
                        radius: Tokens.radiusSm
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            Text { Layout.fillWidth: true; text: name + " (" + sizeDisplay + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                            StudioButton { iconName: "download"; text: "Download & Index"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.downloadDriveFileToRag(itemId, name) } }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField { id: contactQ; Layout.fillWidth: true; leadingIcon: "search"; clearable: true; placeholderText: "Search Google Contacts by name or email..." }
                    StudioButton { text: "Find Contact"; onClicked: { if (jarvisBridge) jarvisBridge.searchContacts(contactQ.text) } }
                }

                ListView {
                    id: contactsList
                    Layout.fillWidth: true
                    implicitHeight: Math.min(160, count * 38)
                    clip: true
                    spacing: 4
                    model: jarvisBridge ? jarvisBridge.contactsModel : null
                    delegate: Rectangle {
                        required property string name
                        required property string email
                        required property string phone
                        width: contactsList.width
                        height: 34
                        radius: Tokens.radiusSm
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border
                        Text {
                            anchors.fill: parent
                            anchors.margins: 8
                            text: name + (email ? " · " + email : "") + (phone ? " · " + phone : "")
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textPrimary
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }

        // SUB-TAB 4: Local Notes, Tasks & Timers
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 4
            title: "Personal Notes, To-Do Tasks & Timers"
            subtitle: "Saved locally on this PC — works anytime with or without internet."
            iconName: "clock"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioCombo { id: remKind; implicitWidth: 120; model: ["timer", "alarm", "reminder"] }
                StudioField { id: remTitle; Layout.fillWidth: true; placeholderText: "Label (e.g. Tea break / Call home)" }
                StudioField { id: remWhen; Layout.preferredWidth: 170; placeholderText: "Minutes or time (e.g. 10 / 07:30)" }
                StudioButton {
                    iconName: "plus"
                    text: "Set Alert"
                    variant: "primary"
                    onClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.addReminderOrTimer(remKind.currentText, remTitle.text, remWhen.text)
                            remTitle.text = ""
                            remWhen.text = ""
                        }
                    }
                }
            }

            ListView {
                id: alertList
                Layout.fillWidth: true
                implicitHeight: Math.min(140, Math.max(0, count * 42))
                visible: count > 0
                clip: true
                spacing: 4
                model: jarvisBridge ? jarvisBridge.alertsModel : null
                delegate: Rectangle {
                    required property int itemId
                    required property string kind
                    required property string label
                    required property string status
                    required property string triggerDisplay
                    width: alertList.width
                    height: 38
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        StudioBadge { text: kind.toUpperCase(); tone: "accent" }
                        Text { Layout.fillWidth: true; text: label + " · " + triggerDisplay + " (" + status + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textPrimary; elide: Text.ElideRight }
                        StudioButton { iconName: "close"; text: "Dismiss"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.dismissAlert(itemId) } }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm
                StudioCombo { id: noteKind; implicitWidth: 105; model: ["task", "note"] }
                StudioField { id: noteInput; Layout.fillWidth: true; placeholderText: "Write a quick task or note..." }
                StudioButton {
                    iconName: "plus"
                    text: "Add"
                    variant: "primary"
                    onClicked: {
                        if (jarvisBridge && noteInput.text.trim().length > 0) {
                            jarvisBridge.addNoteOrTask(noteKind.currentText, noteInput.text)
                            noteInput.text = ""
                        }
                    }
                }
            }

            ListView {
                id: noteList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 4
                model: jarvisBridge ? jarvisBridge.notesModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property int itemId
                    required property string kind
                    required property string content
                    required property bool completed
                    width: noteList.width
                    height: 38
                    radius: Tokens.radiusSm
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border
                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 8
                        StudioBadge { text: kind.toUpperCase(); tone: completed ? "success" : "neutral" }
                        Text { Layout.fillWidth: true; text: content + (completed ? " (Done)" : ""); font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: completed ? Tokens.textMuted : Tokens.textPrimary; elide: Text.ElideRight }
                        StudioButton { visible: kind === "task" && !completed; iconName: "check"; text: "Done"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.completeTask(itemId) } }
                        StudioButton { iconName: "trash"; text: "Delete"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.deleteNoteTask(itemId) } }
                    }
                }
            }
        }

        // SUB-TAB 5: Always-On Telegram Mobile Gateway
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 5
            title: "Telegram Mobile Gateway & Remote Approvals"
            subtitle: jarvisBridge ? jarvisBridge.telegramStatusText : "Connect a personal Telegram bot for away alerts and 1-tap action approvals."
            iconName: "chat"

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioBadge {
                    text: (jarvisBridge && jarvisBridge.telegramHasToken) ? "Token Saved" : "No Token"
                    tone: (jarvisBridge && jarvisBridge.telegramHasToken) ? "success" : "warning"
                }
                StudioBadge {
                    text: (jarvisBridge && jarvisBridge.telegramRunning) ? "Bot Online" : "Offline"
                    tone: (jarvisBridge && jarvisBridge.telegramRunning) ? "accent" : "neutral"
                }
                StudioBadge {
                    text: (jarvisBridge ? jarvisBridge.telegramPairedCount : 0) + " Paired"
                    tone: (jarvisBridge && jarvisBridge.telegramPairedCount > 0) ? "success" : "neutral"
                }
                Item { Layout.fillWidth: true }
                StudioButton {
                    iconName: "refresh"
                    text: "Refresh"
                    compact: true
                    onClicked: { if (jarvisBridge) jarvisBridge.refreshTelegramStatus() }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioField {
                    id: tgTokenField
                    Layout.fillWidth: true
                    echoMode: TextInput.Password
                    placeholderText: (jarvisBridge && jarvisBridge.telegramHasToken) ? "Bot token stored encrypted (enter new token to replace)" : "Paste BotFather token (123456:ABC...)"
                }

                StudioButton {
                    iconName: "check"
                    text: "Save Bot Settings"
                    variant: "primary"
                    onClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.saveTelegramConfig(
                                tgTokenField.text,
                                tgEnabledSwitch.checked,
                                tgAlertsSwitch.checked,
                                tgConfirmSwitch.checked,
                                tgRepliesSwitch.checked
                            )
                            tgTokenField.text = ""
                        }
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceXs

                StudioSwitch {
                    id: tgEnabledSwitch
                    label: "Enable always-on Telegram Bot long-polling"
                    checked: jarvisBridge ? jarvisBridge.telegramEnabled : false
                    onToggled: function(v) { checked = v }
                }
                StudioSwitch {
                    id: tgConfirmSwitch
                    label: "Send Tier-2 & Tier-3 Approve/Deny buttons to Telegram"
                    checked: jarvisBridge ? jarvisBridge.telegramForwardConfirmations : true
                    onToggled: function(v) { checked = v }
                }
                StudioSwitch {
                    id: tgAlertsSwitch
                    label: "Forward timers, routines & warning alerts to phone"
                    checked: jarvisBridge ? jarvisBridge.telegramForwardAlerts : true
                    onToggled: function(v) { checked = v }
                }
                StudioSwitch {
                    id: tgRepliesSwitch
                    label: "Forward JARVIS spoken/text replies to paired Telegram chat"
                    checked: jarvisBridge ? jarvisBridge.telegramForwardReplies : true
                    onToggled: function(v) { checked = v }
                }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceMd

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        text: "One-Time Phone Pairing"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontSm
                        font.weight: Font.DemiBold
                        color: Tokens.textPrimary
                    }
                    Text {
                        Layout.fillWidth: true
                        text: (jarvisBridge && jarvisBridge.telegramPairingCode)
                              ? ("Send `/pair " + jarvisBridge.telegramPairingCode + "` to your bot in Telegram within 5 minutes.")
                              : "Generate a 6-digit code, then message `/pair <code>` to your Telegram bot from your phone."
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textSecondary
                        wrapMode: Text.WordWrap
                    }
                }

                StudioBadge {
                    visible: jarvisBridge ? jarvisBridge.telegramPairingCode.length > 0 : false
                    text: jarvisBridge ? jarvisBridge.telegramPairingCode : ""
                    tone: "accent"
                }

                StudioButton {
                    iconName: "key"
                    text: "Generate Pairing Code"
                    variant: "secondary"
                    onClicked: { if (jarvisBridge) jarvisBridge.startTelegramPairing() }
                }

                StudioButton {
                    visible: jarvisBridge ? jarvisBridge.telegramPairedCount > 0 : false
                    iconName: "trash"
                    text: "Unpair All"
                    variant: "soft_danger"
                    onClicked: { if (jarvisBridge) jarvisBridge.unpairTelegramAll() }
                }
            }
        }
    }
}
