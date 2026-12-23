import QtQuick

Item {
    id: root

    property string stateName: "sleeping"
    property real audioLevel: 0.0
    property bool visionEnabled: false
    property bool compact: false

    property real smoothLevel: 0.0
    property real angleOuter: 0.0
    property real angleInner: 0.0
    property real breathPhase: 0.0

    readonly property string accentHex: {
        if (stateName === "listening") return "#00E5FF"
        if (stateName === "thinking_speaking") return "#FFB300"
        if (stateName === "waking") return "#26FFE6"
        if (stateName === "warm_standby") return "#4FC3F7"
        if (stateName === "offline_mode") return "#BA68C8"
        if (stateName === "error") return "#FF5252"
        return "#546E7A"
    }

    readonly property real speedFactor: {
        if (stateName === "thinking_speaking") return 2.4
        if (stateName === "waking") return 3.0
        if (stateName === "listening") return 1.25
        if (stateName === "offline_mode") return 0.95
        if (stateName === "warm_standby") return 0.7
        return 0.35
    }

    Timer {
        interval: 16
        repeat: true
        running: root.visible
        onTriggered: {
            var target = Math.max(0.0, Math.min(1.0, root.audioLevel))
            root.smoothLevel = root.smoothLevel + (target - root.smoothLevel) * 0.28
            var spd = root.speedFactor
            root.angleOuter = (root.angleOuter + 0.85 * spd) % 360.0
            root.angleInner = (root.angleInner - 1.35 * spd + 360.0) % 360.0
            root.breathPhase = (root.breathPhase + 0.045) % (Math.PI * 2.0)
            canvas.requestPaint()
        }
    }

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: true
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()

        onPaint: {
            var ctx = getContext("2d")
            var w = width
            var h = height
            if (w <= 4 || h <= 4) return

            ctx.clearRect(0, 0, w, h)
            var cx = w / 2.0
            var cy = h / 2.0
            var maxR = Math.min(w, h) * 0.48
            var accent = root.accentHex
            var lvl = root.smoothLevel
            var breath = 0.5 + 0.5 * Math.sin(root.breathPhase)

            // Outer radial halo
            var glow = ctx.createRadialGradient(cx, cy, maxR * 0.18, cx, cy, maxR)
            glow.addColorStop(0.0, Qt.rgba(0.0, 0.9, 1.0, 0.14 + 0.22 * lvl))
            glow.addColorStop(0.65, Qt.rgba(0.03, 0.06, 0.11, 0.88))
            glow.addColorStop(1.0, Qt.rgba(0.03, 0.05, 0.09, 0.0))
            ctx.fillStyle = glow
            ctx.beginPath()
            ctx.arc(cx, cy, maxR, 0, Math.PI * 2.0)
            ctx.fill()

            // Obsidian core disc
            ctx.fillStyle = Qt.rgba(8 / 255.0, 12 / 255.0, 20 / 255.0, 0.94)
            ctx.beginPath()
            ctx.arc(cx, cy, maxR * 0.88, 0, Math.PI * 2.0)
            ctx.fill()

            // Outer Emerald vision halo when Tier-3 vision is active
            if (root.visionEnabled) {
                ctx.save()
                ctx.translate(cx, cy)
                ctx.rotate(root.angleOuter * Math.PI / 180.0)
                ctx.strokeStyle = "#00E676"
                ctx.lineWidth = root.compact ? 2.2 : 2.8
                for (var v = 0; v < 4; v++) {
                    var va0 = v * (Math.PI / 2.0) + 0.14
                    var va1 = va0 + 0.85
                    ctx.beginPath()
                    ctx.arc(0, 0, maxR * 0.91, va0, va1)
                    ctx.stroke()
                }
                ctx.restore()
            }

            // Segmented outer Arc-Reactor ring
            ctx.save()
            ctx.translate(cx, cy)
            ctx.rotate(root.angleOuter * Math.PI / 180.0)
            ctx.strokeStyle = accent
            ctx.lineWidth = root.compact ? 2.8 : 3.4
            ctx.lineCap = "round"
            for (var i = 0; i < 3; i++) {
                var a0 = i * (Math.PI * 2.0 / 3.0) + 0.22
                var a1 = a0 + 1.48
                ctx.beginPath()
                ctx.arc(0, 0, maxR * 0.78, a0, a1)
                ctx.stroke()
            }
            ctx.restore()

            // Audio-reactive radial equalizer ticks
            var bars = root.compact ? 18 : 24
            var barBase = maxR * 0.54
            var barAmp = maxR * (0.04 + 0.18 * lvl)
            ctx.save()
            ctx.translate(cx, cy)
            ctx.strokeStyle = accent
            ctx.globalAlpha = 0.48 + 0.45 * lvl
            ctx.lineWidth = root.compact ? 1.6 : 2.0
            for (var b = 0; b < bars; b++) {
                var theta = (b / bars) * Math.PI * 2.0
                var harmonic = 0.55 + 0.45 * Math.sin(b * 1.7 + root.breathPhase * 2.0)
                var len = barBase + barAmp * harmonic
                ctx.beginPath()
                ctx.moveTo(Math.cos(theta) * barBase, Math.sin(theta) * barBase)
                ctx.lineTo(Math.cos(theta) * len, Math.sin(theta) * len)
                ctx.stroke()
            }
            ctx.restore()

            // Counter-rotating inner ring
            ctx.save()
            ctx.translate(cx, cy)
            ctx.rotate(root.angleInner * Math.PI / 180.0)
            ctx.strokeStyle = accent
            ctx.globalAlpha = 0.75
            ctx.lineWidth = root.compact ? 1.8 : 2.2
            for (var j = 0; j < 4; j++) {
                var ia0 = j * (Math.PI / 2.0) + 0.25
                var ia1 = ia0 + 0.95
                ctx.beginPath()
                ctx.arc(0, 0, maxR * 0.44, ia0, ia1)
                ctx.stroke()
            }
            ctx.restore()

            // Inner glowing core sphere
            var coreR = maxR * (0.24 + 0.04 * breath + 0.09 * lvl)
            var coreGrad = ctx.createRadialGradient(cx, cy, 1.0, cx, cy, coreR)
            coreGrad.addColorStop(0.0, "#FFFFFF")
            coreGrad.addColorStop(0.45, accent)
            coreGrad.addColorStop(1.0, Qt.rgba(0, 0, 0, 0))
            ctx.fillStyle = coreGrad
            ctx.beginPath()
            ctx.arc(cx, cy, coreR, 0, Math.PI * 2.0)
            ctx.fill()
        }
    }
}
