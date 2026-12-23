// SPDX-License-Identifier: GPL-3.0-or-later
// Wheel de master único (22.5) pelo renderer comum: navegação, interrupção,
// arte ausente, movimento reduzido e foco sem depender de cor/efeito.

import QtQuick
import QtQuick.Window
import QtTest
import "../../src/steamzero/ui/qml"

Item {
    id: harness
    width: 1100
    height: 420
    property var config: ({})

    function readConfig() {
        const request = new XMLHttpRequest()
        request.open("GET", Qt.resolvedUrl("../../build/scene-wheel-view.json"), false)
        request.send()
        return JSON.parse(request.responseText)
    }

    Rectangle { anchors.fill: parent; color: "#0b1620" }

    SceneWheelView {
        id: wheel
        x: 20; y: 20
        width: 1024; height: 384
        wheel: harness.config.wheel || ({})
    }

    TestCase {
        name: "SceneWheelView"
        when: windowShown

        function repeater() { return findChild(wheel, "sceneWheelRepeater") }
        function focusedIndex() {
            const entries = wheel.stateLayout.entries
            for (let i = 0; i < entries.length; ++i)
                if (entries[i].state === "focused") return i
            return -1
        }
        function settle() { wait(Number(harness.config.durationMs) + 150) }
        function delegateScale(index) { return repeater().entryAt(index).scale }

        function initTestCase() {
            harness.config = readConfig()
            tryVerify(function() { return wheel.count === harness.config.count }, 5000)
        }

        function test_01_both_directions_wrap_and_keep_identity() {
            wheel.selected = 0
            settle()
            compare(focusedIndex(), 0)
            const keys = wheel.stateLayout.entries.map(function(e) { return e.key })
            wheel.next(); settle()
            compare(focusedIndex(), 1)
            wheel.previous(); wheel.previous(); settle()
            compare(focusedIndex(), wheel.count - 1)
            compare(wheel.stateLayout.entries.map(function(e) { return e.key }), keys)
            wheel.next(); settle()
            compare(focusedIndex(), 0)
            // Focused item is larger and opaque; sides follow the authored side scale.
            const entries = wheel.stateLayout.entries
            fuzzyCompare(delegateScale(0), entries[0].scale, 0.02)
            verify(delegateScale(1) < delegateScale(0))
        }

        function test_02_rapid_changes_interrupt_and_land_on_last_focus() {
            wheel.selected = 0
            settle()
            wheel.next(); wait(20); wheel.next(); wait(20); wheel.next()
            compare(focusedIndex(), 3 % wheel.count)
            settle()
            const entries = wheel.stateLayout.entries
            for (let i = 0; i < entries.length; ++i) {
                const item = repeater().entryAt(i)
                fuzzyCompare(item.x, entries[i].x, 1.0)
                fuzzyCompare(item.scale, entries[i].scale, 0.02)
            }
        }

        function test_03_reduced_motion_snaps_without_transitions() {
            wheel.reducedMotion = true
            wheel.selected = 1
            wait(30)
            const entries = wheel.stateLayout.entries
            verify(entries.every(function(e) { return e.motionTransitions === undefined }))
            fuzzyCompare(repeater().entryAt(1).scale, entries[1].scale, 0.02)
            wheel.reducedMotion = false
        }

        function test_04_focus_is_visible_without_effects() {
            wheel.selected = 2
            settle()
            if (!wheel.effectsAvailable) {
                const focused = wheel.stateLayout.entries[2]
                compare(focused.outlineWidth, 3)
                verify(repeater().outlineAt(0) !== null && repeater().outlineAt(0).visible)
            }
            const shot = grabImage(wheel)
            shot.save(harness.config.captureDir + "/wheel-focus-2-backend-" + GraphicsInfo.api + ".png")
            console.log("WHEEL backend=" + GraphicsInfo.api + " effects=" + wheel.effectsAvailable)
        }

        function test_05_missing_art_keeps_focus_and_reports_it() {
            const broken = JSON.parse(JSON.stringify(harness.config.wheel))
            for (let s = 0; s < broken.states.length; ++s)
                broken.states[s].entries[0].source = ""
            wheel.wheel = broken
            wheel.selected = 0
            settle()
            compare(focusedIndex(), 0)
            tryVerify(function() {
                const feedback = wheel.renderFeedback
                return feedback.length > 0 && feedback[0].state === "missing"
            }, 3000)
            verify(delegateScale(0) > delegateScale(1))
            wheel.wheel = harness.config.wheel
        }
    }
}
