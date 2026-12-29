import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ColumnLayout {
    id: root
    property string schemaJson: "{}"
    property var fieldsList: []
    property var valueMap: ({})
    property string submitLabel: "Run Action"
    property bool showSubmit: true
    signal submitted(string argsJson)

    spacing: Tokens.spaceMd

    onSchemaJsonChanged: parseSchema()
    Component.onCompleted: parseSchema()

    function parseSchema() {
        var parsed = {}
        try {
            parsed = JSON.parse(root.schemaJson || "{}")
        } catch (e) {
            parsed = {}
        }
        var props = parsed.properties || {}
        var reqList = parsed.required || []
        var list = []
        var vals = {}
        var keys = Object.keys(props)
        for (var i = 0; i < keys.length; i++) {
            var k = keys[i]
            var spec = props[k] || {}
            var typ = spec.type || "string"
            if (Array.isArray(spec.anyOf) && spec.anyOf.length > 0) {
                for (var j = 0; j < spec.anyOf.length; j++) {
                    if (spec.anyOf[j].type && spec.anyOf[j].type !== "null") {
                        typ = spec.anyOf[j].type
                        if (!spec.enum && spec.anyOf[j].enum) spec.enum = spec.anyOf[j].enum
                        break
                    }
                }
            }
            var enums = spec.enum || []
            var defVal = spec.default !== undefined ? spec.default : ""
            if (typ === "boolean" && spec.default === undefined) defVal = false
            vals[k] = defVal
            list.push({
                name: k,
                label: spec.title || k.replace(/_/g, " "),
                type: typ,
                description: spec.description || "",
                required: reqList.indexOf(k) !== -1,
                enumVals: enums,
                defaultVal: defVal
            })
        }
        root.valueMap = vals
        root.fieldsList = list
    }

    function setVal(key, val) {
        var copy = Object.assign({}, root.valueMap)
        copy[key] = val
        root.valueMap = copy
    }

    function buildArgsJson() {
        var out = {}
        for (var i = 0; i < root.fieldsList.length; i++) {
            var f = root.fieldsList[i]
            var raw = root.valueMap[f.name]
            if (f.type === "boolean") {
                out[f.name] = Boolean(raw)
            } else if (f.type === "integer") {
                if (raw !== "" && raw !== undefined && raw !== null) {
                    var iv = parseInt(String(raw), 10)
                    if (!isNaN(iv)) out[f.name] = iv
                }
            } else if (f.type === "number") {
                if (raw !== "" && raw !== undefined && raw !== null) {
                    var fv = parseFloat(String(raw))
                    if (!isNaN(fv)) out[f.name] = fv
                }
            } else {
                var sv = raw === undefined || raw === null ? "" : String(raw)
                if (sv.length > 0 || f.required) {
                    out[f.name] = sv
                }
            }
        }
        return JSON.stringify(out)
    }

    Text {
        Layout.fillWidth: true
        visible: root.fieldsList.length === 0
        text: "No inputs needed — you can run this right away."
        font.family: Tokens.fontFamily
        font.pixelSize: Tokens.fontSm
        color: Tokens.textSecondary
    }

    Repeater {
        model: root.fieldsList

        delegate: ColumnLayout {
            required property var modelData
            Layout.fillWidth: true
            spacing: 4

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: modelData.label + (modelData.required ? " *" : "")
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    font.weight: Font.Medium
                    color: Tokens.textPrimary
                }

                Text {
                    visible: modelData.type !== "string"
                    text: "(" + modelData.type + ")"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textMuted
                }
            }

            StudioSwitch {
                visible: modelData.type === "boolean"
                checked: Boolean(root.valueMap[modelData.name])
                label: modelData.description || "Enable option"
                onToggled: function(newVal) { root.setVal(modelData.name, newVal) }
            }

            StudioCombo {
                visible: modelData.type !== "boolean" && modelData.enumVals.length > 0
                Layout.fillWidth: true
                model: modelData.enumVals
                currentIndex: Math.max(0, modelData.enumVals.indexOf(root.valueMap[modelData.name]))
                onActivated: function(idx) {
                    root.setVal(modelData.name, modelData.enumVals[idx])
                }
            }

            StudioField {
                visible: modelData.type !== "boolean" && modelData.enumVals.length === 0
                Layout.fillWidth: true
                text: root.valueMap[modelData.name] !== undefined && root.valueMap[modelData.name] !== null
                    ? String(root.valueMap[modelData.name])
                    : ""
                placeholderText: modelData.description || ("Enter " + modelData.label)
                onTextChanged: root.setVal(modelData.name, text)
            }

            Text {
                visible: modelData.type !== "boolean" && modelData.description.length > 0
                Layout.fillWidth: true
                text: modelData.description
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontXs
                color: Tokens.textMuted
                wrapMode: Text.WordWrap
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: root.showSubmit

        Item { Layout.fillWidth: true }

        StudioButton {
            text: root.submitLabel
            variant: "primary"
            onClicked: root.submitted(root.buildArgsJson())
        }
    }
}
