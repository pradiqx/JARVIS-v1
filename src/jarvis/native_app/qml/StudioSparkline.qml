import QtQuick
import "."

Canvas {
    id: spark
    property var values: []
    property color barColor: Tokens.accent
    property color emptyColor: Tokens.bgMuted
    property real maxValue: 100
    property int barSpacing: 3

    implicitHeight: 28
    implicitWidth: 160

    onValuesChanged: requestPaint()
    onBarColorChanged: requestPaint()
    onEmptyColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        var arr = spark.values || []
        var count = arr.length
        if (count <= 0) return

        var peak = spark.maxValue > 0 ? spark.maxValue : 1
        for (var k = 0; k < count; k++) {
            var num = Number(arr[k]) || 0
            if (num > peak) peak = num
        }

        var gap = spark.barSpacing
        var barW = Math.max(2, (width - gap * (count - 1)) / count)
        for (var i = 0; i < count; i++) {
            var v = Math.max(0, Number(arr[i]) || 0)
            var h = v > 0 ? Math.max(3, Math.min(height, (v / peak) * height)) : 2
            var x = i * (barW + gap)
            var y = height - h
            ctx.fillStyle = v > 0 ? spark.barColor : spark.emptyColor
            ctx.beginPath()
            ctx.roundedRect(x, y, barW, h, 2, 2)
            ctx.fill()
        }
    }
}
