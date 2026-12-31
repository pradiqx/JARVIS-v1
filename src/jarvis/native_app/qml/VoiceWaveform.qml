import QtQuick
import "."

Item {
    id: root
    property bool compact: false
    property real phase: 0.0

    implicitWidth: compact ? 28 : 168
    implicitHeight: compact ? 16 : 36

    readonly property bool activeAudio: jarvisBridge
        ? (jarvisBridge.isListening && !jarvisBridge.muted)
        : false
    readonly property string stateKey: jarvisBridge ? jarvisBridge.stateName : "SLEEPING"

    Timer {
        interval: 60
        running: root.visible && root.activeAudio && !Tokens.reducedMotion
        repeat: true
        onTriggered: {
            root.phase = (root.phase + 0.35) % 6.283
            canvas.requestPaint()
        }
    }

    Connections {
        target: jarvisBridge ? jarvisBridge : null
        function onAudioLevelChanged() { canvas.requestPaint() }
        function onStateChanged() { canvas.requestPaint() }
        function onMutedChanged() { canvas.requestPaint() }
        function onThemeChanged() { canvas.requestPaint() }
    }

    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var w = width
            var h = height
            var bars = root.compact ? 5 : 16
            var spectrum = jarvisBridge ? (jarvisBridge.audioSpectrum || []) : []
            var mic = jarvisBridge ? jarvisBridge.micLevel : 0.0
            var muted = jarvisBridge ? jarvisBridge.muted : false
            var isResponding = root.stateKey === "THINKING_SPEAKING"
            var isSleeping = root.stateKey === "SLEEPING"

            var gap = root.compact ? 3 : 4
            var barW = Math.max(2, (w - gap * (bars - 1)) / bars)
            var activeColor = isResponding
                ? String(Tokens.info)
                : (muted ? String(Tokens.danger) : (root.activeAudio ? String(Tokens.accent) : String(Tokens.borderStrong)))

            ctx.fillStyle = activeColor

            for (var i = 0; i < bars; i++) {
                var specIdx = root.compact ? Math.min(15, 11 + i) : i
                var amp = (spectrum && spectrum.length > specIdx) ? Number(spectrum[specIdx]) : 0.0
                var norm = Math.max(amp, mic * (0.45 + 0.55 * Math.sin(root.phase + i * 0.6)))
                if (isResponding && norm < 0.25) {
                    norm = 0.28 + 0.24 * Math.abs(Math.sin(root.phase * 1.4 + i * 0.55))
                } else if (root.activeAudio && norm < 0.08) {
                    norm = 0.12 + 0.08 * Math.abs(Math.sin(root.phase + i * 0.45))
                } else if (isSleeping || muted) {
                    norm = 0.08
                }
                norm = Math.max(0.08, Math.min(1.0, norm))
                var barH = Math.max(3, Math.round(norm * (h - 2)))
                var x = Math.round(i * (barW + gap))
                var y = Math.round((h - barH) / 2)
                var r = Math.min(barW / 2, barH / 2)

                ctx.beginPath()
                ctx.roundedRect(x, y, barW, barH, r, r)
                ctx.fill()
            }
        }
    }
}
