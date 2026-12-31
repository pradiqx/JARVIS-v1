pragma Singleton
import QtQuick

QtObject {
    id: root

    property bool isDark: (typeof jarvisBridge !== "undefined" && jarvisBridge) ? jarvisBridge.isDark : false
    property bool reducedMotion: (typeof jarvisBridge !== "undefined" && jarvisBridge) ? jarvisBridge.reducedMotion : false

    // Font families & integer pixel scale (Qt 6 requires integer pixelSize)
    readonly property string fontFamily: "Segoe UI"
    readonly property string monoFamily: "Consolas"
    readonly property int font2Xs: 11
    readonly property int fontXs: 12
    readonly property int fontSm: 13
    readonly property int fontBase: 14
    readonly property int fontMd: 16
    readonly property int fontLg: 20
    readonly property int fontXl: 24
    readonly property int font2Xl: 28

    // Spacing & Radius scale (4px grid)
    readonly property int spaceXs: 4
    readonly property int spaceSm: 8
    readonly property int spaceMd: 12
    readonly property int spaceLg: 16
    readonly property int spaceXl: 20
    readonly property int space2Xl: 24

    readonly property int radiusXs: 4
    readonly property int radiusSm: 6
    readonly property int radiusMd: 8
    readonly property int radiusLg: 12
    readonly property int radiusXl: 16
    readonly property int radiusFull: 999

    // Motion durations (respects reducedMotion setting)
    readonly property int animFast: reducedMotion ? 0 : 120
    readonly property int animNormal: reducedMotion ? 0 : 180

    // Modern Pro Desktop Studio Surfaces (Light Porcelain / Dark Obsidian)
    readonly property color bgCanvas: isDark ? "#0B0D12" : "#F5F5F2"
    readonly property color bgSurface: isDark ? "#13161F" : "#FFFFFF"
    readonly property color bgElevated: isDark ? "#181C27" : "#FFFFFF"
    readonly property color bgSubtle: isDark ? "#161A24" : "#FAFAF7"
    readonly property color bgMuted: isDark ? "#1E2330" : "#EEEDE7"
    readonly property color bgHover: isDark ? "#262C3C" : "#E5E3DB"
    readonly property color bgScrim: isDark ? "#CC05070B" : "#78111318"
    readonly property color shadowColor: isDark ? "#70000000" : "#18000000"

    // Hairline Borders
    readonly property color border: isDark ? "#252B3B" : "#E1DFD7"
    readonly property color borderStrong: isDark ? "#363E54" : "#CBC8BE"
    readonly property color borderFocus: isDark ? "#2DD4BF" : "#0D9488"

    // High-contrast ink (WCAG AA >= 4.5:1)
    readonly property color textPrimary: isDark ? "#F3F4F6" : "#16181D"
    readonly property color textSecondary: isDark ? "#B4BAC8" : "#4A4F5C"
    readonly property color textMuted: isDark ? "#8E97AA" : "#5B616E"

    // Studio Teal Primary Accent + Secondary Sky Telemetry Accent
    readonly property color accent: isDark ? "#2DD4BF" : "#0F766E"
    readonly property color accentHover: isDark ? "#5EEAD4" : "#115E59"
    readonly property color accentSoft: isDark ? "#123335" : "#E6F7F5"
    readonly property color accentBorder: isDark ? "#1F5452" : "#99E6DC"
    readonly property color accentTextOnSolid: isDark ? "#06201E" : "#FFFFFF"

    readonly property color info: isDark ? "#38BDF8" : "#0369A1"
    readonly property color infoSoft: isDark ? "#122B3F" : "#E0F2FE"

    // Semantic Status Colors
    readonly property color success: isDark ? "#34D399" : "#15803D"
    readonly property color successSoft: isDark ? "#112D21" : "#DCFCE7"
    readonly property color warning: isDark ? "#FBBF24" : "#92400E"
    readonly property color warningSoft: isDark ? "#33240C" : "#FEF3C7"
    readonly property color danger: isDark ? "#F87171" : "#B91C1C"
    readonly property color dangerSoft: isDark ? "#3A161A" : "#FEE2E2"
}
