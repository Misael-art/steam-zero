// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Wheel de master único (seção 22.5) desenhada pelo SceneRepeater do motor.
// `wheel.states[i]` é o layout já resolvido pela Theme Engine com o item `i`
// no centro; trocar de foco troca de estado e o SceneRepeater reaproveita os
// delegates pela chave, então as transições continuam interrompíveis. Este
// arquivo não calcula geometria nem receitas.
import QtQuick
import QtQuick.Window

Item {
    id: wheelView
    objectName: "sceneWheelView"

    property var wheel: ({})
    property int selected: wheel && wheel.selected !== undefined ? wheel.selected : 0
    property bool reducedMotion: false
    property bool highContrast: false
    property color focusColor: wheel && wheel.focusIndicator ? wheel.focusIndicator.outlineColor : "#ffffff"

    readonly property int count: wheel && wheel.count ? wheel.count : 0
    readonly property int currentIndex: count > 0 ? ((selected % count) + count) % count : 0
    // Sem MultiEffect (renderer de software) ou em alto contraste, cor e contorno
    // por alpha não são desenhados: o foco continua distinguível por escala,
    // opacidade e um marcador geométrico que não depende de efeito.
    readonly property bool effectsAvailable: GraphicsInfo.api !== GraphicsInfo.Software && !highContrast
    readonly property var stateLayout: {
        const states = wheel && wheel.states ? wheel.states : []
        if (states.length === 0)
            return ({"entries": []})
        const layout = states[currentIndex]
        if (!reducedMotion && effectsAvailable)
            return layout
        const entries = []
        for (let i = 0; i < layout.entries.length; ++i) {
            const entry = Object.assign({}, layout.entries[i])
            if (reducedMotion) {
                delete entry.motionTransitions
                entry.interruption = "snap"
            }
            if (!effectsAvailable && entry.state === "focused") {
                entry.outlineWidth = 3
                entry.outlineColor = String(wheelView.focusColor)
            }
            entries.push(entry)
        }
        return Object.assign({}, layout, {"entries": entries})
    }
    readonly property real boundsWidth: wheel && wheel.bounds ? wheel.bounds.width : 1
    readonly property real boundsHeight: wheel && wheel.bounds ? wheel.bounds.height : 1
    readonly property alias renderFeedback: repeater.renderFeedback

    function next() { selected = currentIndex + 1 }
    function previous() { selected = currentIndex - 1 }

    clip: false

    SceneRepeater {
        id: repeater
        objectName: "sceneWheelRepeater"
        width: wheelView.boundsWidth
        height: wheelView.boundsHeight
        transformOrigin: Item.TopLeft
        scale: Math.min(wheelView.width / Math.max(1, wheelView.boundsWidth),
                        wheelView.height / Math.max(1, wheelView.boundsHeight))
        layout: wheelView.stateLayout
    }

    Text {
        anchors.centerIn: parent
        visible: wheelView.count === 0
        text: qsTr("Wheel sem logos")
        color: "#e8eef6"
    }
}
