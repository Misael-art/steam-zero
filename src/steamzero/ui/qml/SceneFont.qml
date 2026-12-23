// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

FontLoader {
    id: loader
    property string masterSource: ""
    property string fallbackFamily: ""
    property bool fallbackBold: false
    readonly property bool ready: status === FontLoader.Ready
    readonly property string resolvedFamily: ready ? font.family : fallbackFamily
    readonly property string resolvedStyle: ready ? font.styleName : ""
    readonly property int resolvedWeight: ready ? font.weight : fallbackBold ? Font.Bold : Font.Normal
    // Only addresses resolved by the Studio's content-addressed master store.
    source: /^file:\/\/\/[^?#]*\/masters\/[a-f0-9]{64}$/.test(masterSource) ? masterSource : ""
}
