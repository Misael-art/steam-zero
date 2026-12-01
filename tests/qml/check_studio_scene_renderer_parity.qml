// SPDX-License-Identifier: GPL-3.0-or-later
// Same saved revision, two consumers: Studio stage and the shared scene renderer.

import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtTest
import "../../src/steamzero/ui/qml"

Item {
    id: harness
    width: 1440
    height: 1400
    property var config: ({})

    function readConfig() {
        const request = new XMLHttpRequest()
        request.open("GET", Qt.resolvedUrl("../../build/studio-scene-parity.json"), false)
        request.send()
        return JSON.parse(request.responseText)
    }

    function fake(action, payload, ok, fail) {
        if (action === "studio.scene.list") { ok({projects: [harness.config.snapshot.projectId]}); return true }
        ok(harness.config.snapshot)
        return true
    }

    Loader {
        id: editorLoader
        width: 1440; height: 900
        active: false
        sourceComponent: StudioSceneEditor {
            projectId: harness.config.snapshot.projectId
            requestAction: harness.fake
        }
    }

    // Below the editor, never overlapping it in the shared offscreen window.
    Rectangle {
        id: launcherStage
        y: 900
        color: "#0b1620"
        visible: false
        SceneEsdeView {
            id: renderer
            anchors.fill: parent
            viewData: harness.config.compiled ? harness.config.compiled.views[0] : ({"id": "", "elements": []})
        }
    }

    Component {
        id: motionRenderer
        SceneEsdeView { width: 640; height: 360; y: 900; motionPreviewTime: 0 }
    }

    TestCase {
        name: "StudioRendererParity"
        when: windowShown

        function test_same_revision_same_pixels() {
            harness.config = readConfig()
            editorLoader.active = true
            const editor = editorLoader.item
            tryVerify(function() { return editor.snapshot !== null }, 5000)
            const stage = findChild(editor, "sceneStage")
            tryVerify(function() { return stage.width > 100 }, 5000)
            wait(400)
            launcherStage.width = stage.width
            launcherStage.height = stage.height
            launcherStage.visible = true
            wait(400)
            // Renderer observations: every element drawn; effects honest per backend.
            const observed = renderer.renderObservations
            compare(observed.length, harness.config.compiled.views[0].elements.length)
            const software = GraphicsInfo.api === GraphicsInfo.Software
            for (let i = 0; i < observed.length; ++i) {
                const element = harness.config.compiled.views[0].elements[i]
                const effects = element.appearance.effects || []
                const masked = !!element.appearance.mask && element.appearance.mask.shape !== "none"
                const expected = software && (effects.length > 0 || masked) ? "partial" : "rendered"
                compare(observed[i].state, expected, element.id)
            }
            // The editor-only "recipe not drawn" badge is chrome, not composition.
            for (let i = 0; i < stage.children.length; ++i) {
                const badge = findChild(stage.children[i], "sceneLayerRecipeFallback")
                if (badge)
                    badge.opacity = 0
            }
            if (!software) {
                // RHI draws the mono recipe in both consumers.
                verify(observed.some(function(row) { return row.state === "rendered" }))
            }
            wait(100)
            // Grab whole items and sample the stage through its mapped origin:
            // grabbing an item inside the editor Flickable crops with an offset.
            const a = grabImage(editor)
            const b = grabImage(launcherStage)
            const origin = stage.mapToItem(editor, 0, 0)
            a.save(harness.config.captureDir + "/studio-editor.png")
            b.save(harness.config.captureDir + "/launcher-renderer.png")
            let compared = 0, differing = 0
            const margin = 3
            for (let y = margin; y < stage.height - margin; y += 4) {
                for (let x = margin; x < stage.width - margin; x += 4) {
                    const pa = a.pixel(Math.round(origin.x) + x, Math.round(origin.y) + y), pb = b.pixel(x, y)
                    compared += 1
                    if (Math.abs(pa.r - pb.r) > 0.03 || Math.abs(pa.g - pb.g) > 0.03
                            || Math.abs(pa.b - pb.b) > 0.03)
                        differing += 1
                }
            }
            console.log("PARITY compared=" + compared + " differing=" + differing
                        + " backend=" + GraphicsInfo.api + " size=" + stage.width + "x" + stage.height)
            // Text antialiasing may differ on a handful of edge pixels; geometry,
            // framing, focal crop and color must match.
            verify(differing / compared < 0.01, "differing=" + differing + "/" + compared)
        }

        function test_timed_blur_changes_rendered_pixels() {
            const config = readConfig()
            verify(!!config.motionView)
            const view = createTemporaryObject(motionRenderer, harness, {viewData: config.motionView})
            tryVerify(() => view.elementAt(0)?.sourceStatus === Image.Ready)
            const image = view.elementAt(0)
            const middle = image.mapToItem(view, image.width / 2, image.height / 2)
            const x = Math.round(middle.x) - 3, y = Math.round(middle.y)
            const software = GraphicsInfo.api === GraphicsInfo.Software
            tryCompare(image, "effectsDrawn", !software)
            view.motionPreviewTime = 1000
            tryCompare(image, "timelineBlur", 64)
            waitForRendering(view)
            const soft = grabImage(view).pixel(x, y)
            view.motionPreviewTime = 1500
            tryCompare(image, "timelineBlur", 32)
            view.motionPreviewTime = 2000
            tryCompare(image, "timelineBlur", 0)
            waitForRendering(view)
            const sharp = grabImage(view).pixel(x, y)
            verify(sharp.r > 0.8 && sharp.b < 0.2, "the sharp logo edge is red")
            if (software)
                compare(soft, sharp)
            else
                verify(soft.b > sharp.b + 0.06, "the blue side diffuses into the red edge")
        }
    }
}
