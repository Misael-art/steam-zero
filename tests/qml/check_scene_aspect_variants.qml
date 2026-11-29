// SPDX-License-Identifier: GPL-3.0-or-later
// The shared renderer draws each aspect variant of a Studio scene.

import QtQuick
import QtTest
import "../../src/steamzero/ui/qml"

Item {
    id: harness
    width: 2600
    height: 1100
    readonly property var element: ({
        id: "scene-1-text-1", name: "Título", kind: "text", text: "Meridiano",
        layout: {x: 0.1, y: 0.1, width: 0.3, height: 0.1, fontSize: 0.05},
        appearance: {layer: 0, visible: true, color: "#f2b84b"},
        variants: {"16:10": {x: 0.2, y: 0.3, width: 0.4, height: 0.1},
                   "21:9": {x: 0.05, y: 0.6, width: 0.2, height: 0.1}}
    })

    SceneEsdeView {
        id: view
        viewData: ({id: "system", elements: [harness.element]})
    }

    TestCase {
        name: "SceneAspectVariants"
        when: windowShown


        function check(width, height, aspect, layout) {
            view.width = width
            view.height = height
            tryCompare(view, "aspectName", aspect)
            tryVerify(function() {
                const item = view.elementAt(0)
                if (!item) return false
                const box = item.parent
                return Math.abs(box.x - layout.x * width) < 2 && Math.abs(box.width - layout.width * width) < 2
            }, 3000, aspect)
        }

        function test_each_aspect_uses_its_geometry() {
            check(1280, 800, "16:10", harness.element.variants["16:10"])
            check(1920, 1080, "16:9", harness.element.layout)
            check(2560, 1080, "21:9", harness.element.variants["21:9"])
        }
    }
}
