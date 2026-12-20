// SPDX-License-Identifier: GPL-3.0-or-later
// Autoria direta de cena e mapa da Jornada pela bridge real (offscreen).

import QtQuick
import QtQuick.Controls
import QtTest
import QtQuick.Window
import "../../src/steamzero/ui/qml"
import "../../src/steamzero/ui/qml/sceneTransform.js" as SceneTransform

Item {
    id: harness
    width: 1440
    height: 900
    property var bridgeConfig: ({})
    property var contracts: ({byId: ({})})
    property bool bridgeReady: false
    property string requestedRecoveryPath: ""

    function readConfig() {
        const request = new XMLHttpRequest()
        request.open("GET", Qt.resolvedUrl("../../build/studio-scene-e2e.json"), false)
        request.send()
        return JSON.parse(request.responseText)
    }

    function requestAction(actionId, payload, success, failure) {
        const action = contracts.byId ? contracts.byId[actionId] : null
        if (!action || !action.endpoint || !action.method)
            return false
        if (actionId === "studio.scene.restore-media")
            requestedRecoveryPath = payload.path
        const request = new XMLHttpRequest()
        request.onreadystatechange = function() {
            if (request.readyState !== XMLHttpRequest.DONE)
                return
            const value = request.responseText ? JSON.parse(request.responseText) : ({})
            if (request.status >= 200 && request.status < 300)
                success(value)
            else if (failure)
                failure(value.error || value)
        }
        request.open(action.method, bridgeConfig.apiUrl + action.endpoint, true)
        request.setRequestHeader("X-SteamZero-Token", bridgeConfig.apiToken)
        request.setRequestHeader("Content-Type", "application/json")
        request.send(JSON.stringify(payload || {}))
        return true
    }

    Loader {
        id: loader
        width: harness.width
        height: harness.height
        active: false
        sourceComponent: StudioSceneEditor {
            projectId: "org.test.scene-e2e"
            requestAction: harness.requestAction
        }
    }

    Loader {
        id: recoveryLoader
        width: 1024
        height: 740
        active: false
        sourceComponent: StudioSceneEditor {
            projectId: harness.bridgeConfig.recoveryProject
            requestAction: harness.requestAction
        }
    }

    JourneyGraphMap {
        id: graph
        x: 0; y: 0
        width: 900; height: 400
        visible: false
        menus: [
            {id: "a", name: "A", nature: "platforms"},
            {id: "b", name: "B", nature: "games", layout: {x: 400, y: 40}}
        ]
        entryMenuId: "a"
    }
    Loader {
        id: panelLoader
        width: harness.width
        height: harness.height
        active: false
        sourceComponent: ExperienceJourneyPanel {
            requestAction: harness.requestAction
        }
    }

    Component { id: spyComponent; SignalSpy {} }
    Component {
        id: runtimeRenderer
        SceneEsdeView { width: 160; height: 90 }
    }
    SignalSpy { id: layoutSpy; target: graph; signalName: "layoutRequested" }
    SignalSpy { id: linkSpy; target: graph; signalName: "connectRequested" }

    TestCase {
        name: "StudioSceneAuthoring"
        when: windowShown

        function initTestCase() {
            verify(Qt.fontFamilies().indexOf("Liberation Sans") >= 0,
                   "Fonte de teste ausente. Confira o fontconfig do ambiente canônico.")
        }

        function find(name) { return findChild(loader.item, name) }
        function liveLayer(stage, layerId) {
            for (let i = 0; i < stage.children.length; ++i) {
                const child = stage.children[i]
                if (child.objectName === "sceneLayer-" + layerId)
                    return child
            }
            return null
        }
        function liveHandle(layer, name) {
            for (let i = 0; i < layer.children.length; ++i)
                if (layer.children[i].objectName === name)
                    return layer.children[i]
            return null
        }

        function test_01_direct_scene_authoring() {
            bridgeConfig = readConfig()
            const request = new XMLHttpRequest()
            request.open("GET", bridgeConfig.apiUrl + "/contracts", false)
            request.setRequestHeader("X-SteamZero-Token", bridgeConfig.apiToken)
            request.send()
            contracts = JSON.parse(request.responseText)
            loader.active = true
            const editor = loader.item
            tryVerify(function() { return editor.snapshot !== null }, 5000)
            editor.importFile("file://" + bridgeConfig.photoA, "folder")
            tryVerify(function() { return editor.masters.length === 1 }, 5000)
            editor.importFile("file://" + bridgeConfig.photoB, "library")
            tryVerify(function() { return editor.masters.length === 2 }, 5000)
            editor.libraryOrigin = "folder"
            compare(editor.filteredMasters.length, 1)
            editor.libraryOrigin = ""

            editor.edit("drop", {mediaId: editor.masters[0].id, x: 0.3, y: 0.4})
            tryVerify(function() { return editor.layers.length === 1 }, 5000)
            editor.edit("drop", {mediaId: editor.masters[1].id, x: 0.75, y: 0.7, width: 0.2})
            tryVerify(function() { return editor.layers.length === 2 }, 5000)

            const revision = editor.snapshot.revision
            const miniButton = find("sceneMiniToggle")
            mouseClick(miniButton)
            tryVerify(() => !!find("sceneMiniRenderer") && !!editor.miniView, 5000)
            for (const size of [[1024, 560], [1440, 900]]) {
                loader.width = size[0]
                loader.height = size[1]
                waitForRendering(editor)
                const first = find("sceneUndo")
                let edge = 0
                for (const key of ["Undo", "Redo", "AddText", "MiniToggle", "Play",
                                   "Save", "Projects", "Reopen", "Close"]) {
                    const tool = find("scene" + key)
                    verify(tool.visible && tool.text.length > 0)
                    compare(tool.height, first.height)
                    compare(tool.y, first.y)
                    verify(tool.width >= editor.minimumInteractiveTarget)
                    verify(tool.x >= edge)
                    edge = tool.x + tool.width
                }
                verify(edge <= editor.width)
                const mini = find("sceneMiniRenderer")
                verify(mini.mediaMuted && !mini.interactive)
                verify(Math.abs(mini.width / mini.height - editor.previewRatio) < 0.03)
                if (bridgeConfig.evidenceDir)
                    grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-toolbar-" + size[0] + ".png")
            }
            mouseClick(find("scenePlay"))
            const previewDialog = find("sceneMediaPreviewDialog")
            tryVerify(() => previewDialog.opened)
            verify(!find("sceneMiniRenderer"))
            const playback = find("sceneMediaPreviewRenderer")
            compare(playback.viewData.elements.length, 2)
            tryVerify(() => playback.height > previewDialog.height * 0.6)
            compare(previewDialog.standardButton(Dialog.Close).text, "Fechar")
            if (bridgeConfig.evidenceDir)
                grabImage(harness.Window.window.contentItem).save(bridgeConfig.evidenceDir + "/studio-play.png")
            keyClick(Qt.Key_Escape)
            tryVerify(() => !previewDialog.visible && !!find("sceneMiniRenderer"))
            compare(editor.snapshot.revision, revision)
            mouseClick(find("sceneMiniExpand"))
            tryVerify(() => previewDialog.opened)
            keyClick(Qt.Key_Escape)
            tryVerify(() => !previewDialog.visible && !!find("sceneMiniRenderer"))
            keyClick(Qt.Key_F5)
            tryVerify(() => previewDialog.opened)
            keyClick(Qt.Key_Escape)
            tryVerify(() => !previewDialog.visible && !!find("sceneMiniRenderer"))
            const previousView = editor.miniView
            const stage = find("sceneStage")
            const first = editor.layers[0]
            const layerItem = find("sceneLayer-" + first.id)
            verify(layerItem !== null)
            // Move with the mouse: press on the body, drag, release.
            const startX = layerItem.x + layerItem.width / 2, startY = layerItem.y + layerItem.height / 2
            mousePress(stage, startX, startY)
            mouseMove(stage, startX + stage.width * 0.05, startY, 20, Qt.LeftButton)
            mouseMove(stage, startX + stage.width * 0.1, startY, 20, Qt.LeftButton)
            mouseRelease(stage, startX + stage.width * 0.1, startY)
            tryVerify(function() { return Math.abs(editor.layers[0].x - (first.x + 0.1)) < 0.02 }, 5000)

            tryVerify(() => !!editor.miniView && editor.miniView !== previousView, 5000)
            mouseClick(miniButton)
            tryVerify(() => !find("sceneMiniRenderer") && !editor.miniView)

            // Select by click, then resize through the south-east handle.
            mouseClick(find("sceneLayer-" + first.id), 10, 10)
            tryVerify(function() { return editor.selection.length === 1 }, 5000)
            const before = editor.layers[0]
            let handle = null
            tryVerify(function() {
                const live = liveLayer(stage, first.id)
                handle = live ? liveHandle(live, "sceneHandle-se") : null
                return handle !== null
            }, 5000)
            verify(handle !== null)
            const hp = handle.mapToItem(stage, 6, 6)
            mousePress(stage, hp.x, hp.y)
            mouseMove(stage, hp.x + stage.width * 0.1, hp.y + stage.height * 0.02, 20, Qt.LeftButton)
            mouseRelease(stage, hp.x + stage.width * 0.1, hp.y + stage.height * 0.02)
            tryVerify(function() { return editor.layers[0].w > before.w + 0.05 }, 5000)
            fuzzyCompare(editor.layers[0].w / editor.layers[0].h, before.w / before.h, 0.001)

            // Shift-select second layer and align tops.
            mouseClick(find("sceneLayer-" + editor.layers[1].id), 5, 5, Qt.LeftButton, Qt.ShiftModifier)
            tryVerify(function() { return editor.selection.length === 2 }, 5000)
            mouseClick(find("sceneAlign-top"))
            tryVerify(function() { return Math.abs(editor.layers[0].y - editor.layers[1].y) < 1e-9 }, 5000)

            editor.edit("select", {layerId: editor.layers[0].id})
            tryVerify(function() { return editor.selectedLayer !== null }, 5000)
            editor.edit("set-recipe", {layerId: editor.layers[0].id, recipe: {preset: "mono", brightness: 0.2}})
            tryVerify(function() { return editor.layers[0].recipe.preset === "mono" }, 5000)
            const effects = editor.snapshot.layerEffects[editor.layers[0].id]
            verify(effects.some(function(e) { return e.type === "saturation" && e.parameters.amount === -1 }))
            verify(effects.some(function(e) { return e.type === "brightness" }))
            if (editor.recipeEffectsAvailable) {
                tryVerify(function() {
                    const live = liveLayer(stage, editor.layers[0].id)
                    const loader = live ? findChild(live, "sceneLayerEffect") : null
                    return loader !== null && loader.status === Loader.Ready && loader.item.effects.length === 2
                }, 5000)
            } else {
                // Software renderer: the recipe is kept but cannot be drawn; the original
                // photo stays visible with an explicit notice instead of disappearing.
                compare(GraphicsInfo.api, GraphicsInfo.Software)
                tryVerify(function() {
                    const live = liveLayer(stage, editor.layers[0].id)
                    return live !== null && findChild(live, "sceneLayerImage").visible
                        && findChild(live, "sceneLayerRecipeFallback").visible
                }, 5000)
                verify(find("sceneRecipeBackendNotice").visible)
            }
            const composed = JSON.stringify(editor.layers)

            // Window resize: pixels change, normalized composition does not.
            const pxBefore = find("sceneLayer-" + editor.layers[0].id).width
            loader.width = 1024; loader.height = 740
            wait(50)
            verify(find("sceneLayer-" + editor.layers[0].id).width < pxBefore)
            compare(JSON.stringify(editor.layers), composed)

            mouseClick(find("sceneUndo"))
            tryVerify(function() { return editor.layers[0].recipe.preset === "none" }, 5000)
            mouseClick(find("sceneRedo"))
            tryVerify(function() { return editor.layers[0].recipe.preset === "mono" }, 5000)

            mouseClick(find("sceneSave"))
            tryVerify(function() { return editor.notice.indexOf("salvo") >= 0 }, 5000)
            const firstSession = editor.snapshot.sessionId
            editor.open(false)
            // A real reopen: a new session reading the saved file (sorted keys).
            tryVerify(function() { return editor.snapshot.sessionId !== firstSession
                && canonical(editor.layers) === canonical(JSON.parse(composed)) }, 5000)
            compare(editor.snapshot.media.filter(function(m) { return m.status === "available" }).length, 2)
        }

        function test_02_graph_drag_and_link() {
            graph.visible = true
            const a = findChild(graph, "journeyCard-a")
            verify(a !== null)
            const surface = a.parent
            mousePress(surface, a.x + 20, a.y + 20)
            mouseMove(surface, a.x + 60, a.y + 80, 20, Qt.LeftButton)
            mouseMove(surface, 140, 180, 20, Qt.LeftButton)
            mouseRelease(surface, 140, 180)
            tryCompare(layoutSpy, "count", 1)
            compare(layoutSpy.signalArguments[0][0], "a")
            mouseClick(findChild(graph, "journeyCardOutput-a"))
            compare(graph.linkSourceId, "a")
            mouseClick(findChild(graph, "journeyCard-b"), 20, 20)
            tryCompare(linkSpy, "count", 1)
            compare(linkSpy.signalArguments[0][0], "a")
            compare(linkSpy.signalArguments[0][1], "b")
        }

        function test_03_panel_map_nature_and_undoable_delete() {
            graph.visible = false
            loader.active = false
            panelLoader.active = true
            const panel = panelLoader.item
            panel.refresh()
            tryVerify(function() { return panel.bridgeAvailable && panel.catalog.readModels.length > 0 }, 5000)
            panel.createJourney("blank")
            tryVerify(function() { return panel.session !== null && panel.menus.length === 1 }, 5000)
            panel.selectedMenuId = panel.menus[0].id
            tryVerify(function() { return !panel.busy }, 5000)
            panel.addMenu()
            tryVerify(function() { return panel.menus.length === 2 }, 5000)
            const second = panel.menus[1].id
            tryVerify(function() { return !panel.busy }, 5000)
            mouseClick(findChild(panel, "journeyOpenMap"))
            const popup = findChild(panel, "journeyMapPopup")
            tryVerify(function() { return popup.opened }, 5000)
            panel.selectedMenuId = second
            tryVerify(function() { return !panel.busy }, 5000)
            panel.setNature("games")
            tryVerify(function() {
                return panel.menus[1].nature === "games" && panel.journeyDocument.schemaVersion === 3
            }, 5000)
            compare(panel.menus[1].id, second)
            tryVerify(function() { return !panel.busy }, 5000)
            panel.linkInstances(panel.menus[0].id, second)
            tryVerify(function() { return panel.connections.length === 1 }, 5000)
            panel.selectedMenuId = second
            tryVerify(function() { return !panel.busy }, 5000)
            panel.deleteSelectedInstance()
            tryVerify(function() { return panel.menus.length === 1 && panel.connections.length === 0 }, 5000)
            verify(panel.notice.indexOf("1 ligação") >= 0)
            tryVerify(function() { return !panel.busy }, 5000)
            mouseClick(findChild(panel, "journeyMapUndo"))
            tryVerify(function() { return panel.menus.length === 2 && panel.connections.length === 1 }, 5000)
            panel.selectedMenuId = panel.journeyDocument.entryMenuId
            tryVerify(function() { return !panel.busy }, 5000)
            panel.deleteSelectedInstance()
            tryVerify(function() { return panel.noticeIsError && panel.notice.indexOf("entrada") >= 0 }, 5000)
            compare(panel.menus.length, 2)
        }

        // Canonical JSON: a revision re-read from disk has sorted keys.
        function canonical(value) {
            if (Array.isArray(value))
                return "[" + value.map(canonical).join(",") + "]"
            if (value !== null && typeof value === "object")
                return "{" + Object.keys(value).sort().map(function(key) {
                    return JSON.stringify(key) + ":" + canonical(value[key])
                }).join(",") + "}"
            return JSON.stringify(value)
        }

        function reveal(item) {
            const viewport = find("sceneInspectorScroll").contentItem
            // O Flickable já renderizado não troca de quadro enquanto está parado.
            // Esperar um frame novo aqui estoura o prazo no offscreen.
            tryVerify(() => {
                if (!item || !item.visible || !item.enabled || item.width <= 0 || item.height <= 0 || viewport.moving)
                    return false
                for (let node = item.parent; node && node !== viewport; node = node.parent)
                    if (isPolishScheduled(node))
                        return false
                loader.item.revealInspector(item)
                const point = item.mapToItem(viewport, item.width / 2, item.height / 2)
                return point.x >= 0 && point.x < viewport.width
                    && point.y >= 0 && point.y < viewport.height
            }, 3000, "Controle fora da área clicável do inspetor: " + item?.objectName)
            return item
        }

        function typeInto(field, value) {
            reveal(field)
            mouseClick(field)
            tryCompare(field, "activeFocus", true, 1000, "O clique precisa focar " + field.objectName)
            field.selectAll()
            for (let i = 0; i < value.length; ++i)
                keyClick(value[i])
            keyClick(Qt.Key_Return)
        }

        function test_04_inspector_typography_shortcuts_close_guard_and_draft() {
            panelLoader.active = false
            // The whole inspector session runs in the reduced window.
            loader.width = 1024; loader.height = 740
            loader.active = true
            let editor = loader.item
            // A saved project is reopened, never overwritten by a new one.
            tryVerify(function() { return editor.snapshot !== null && editor.layers.length === 2 }, 5000)
            compare(editor.snapshot.saved, true)
            compare(editor.dirty, false)
            compare(editor.statusText, "Salvo")

            // Numeric inspector in reference pixels, keeping the proportion.
            const image = editor.layers[0]
            editor.edit("select", {layerId: image.id})
            tryVerify(function() { return editor.selectedLayer !== null }, 5000)
            typeInto(find("sceneGeometry-x"), "100")
            tryVerify(function() { return Math.abs(editor.layers[0].x - 100 / 1280) < 1e-9 }, 5000)
            const ratio = editor.layers[0].w / editor.layers[0].h
            typeInto(find("sceneGeometry-w"), "400")
            tryVerify(function() { return Math.abs(editor.layers[0].w - 400 / 1280) < 1e-9 }, 5000)
            fuzzyCompare(editor.layers[0].w / editor.layers[0].h, ratio, 1e-6)
            verify(editor.dirty)
            compare(editor.statusText, "Alterações não salvas")

            // A refused value is reported next to the work and the field shows the document again.
            const widthBefore = find("sceneGeometry-w").text
            typeInto(find("sceneGeometry-w"), "0")
            tryVerify(function() { return editor.noticeIsError }, 5000)
            tryCompare(find("sceneGeometry-w"), "text", widthBefore, 5000)

            // Text and typography through the inspector.
            mouseClick(find("sceneAddText"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text", 5000)
            const centerText = find("sceneText-align-center")
            const centerClick = createTemporaryObject(spyComponent, editor, {target: centerText, signalName: "clicked"})
            mouseClick(reveal(centerText))
            tryCompare(centerClick, "count", 1, 1000, "O clique precisa alcançar o alinhamento de texto.")
            tryVerify(function() { return editor.selectedLayer.style.align === "center" }, 5000)
            typeInto(find("sceneTextSize"), "90")
            tryVerify(function() { return Math.abs(editor.selectedLayer.style.fontSize - 90 / 720) < 1e-9 }, 5000)
            // Hex without '#': keyboard mapping of '#' differs across Qt builds.
            typeInto(find("sceneTextColor"), "f2b84b")
            // No inspector field may overflow the reduced window (it hid the color field).
            const names = ["sceneTextSize", "sceneTextColor", "sceneLayerName", "sceneAddScene", "sceneZoom"]
            for (let i = 0; i < names.length; ++i) {
                const item = find(names[i])
                const right = item.mapToItem(editor, item.width, 0).x
                if (right > editor.width) {
                    // Evidence for the canonical image: capture plus the parent chain
                    // (class, x, width, implicitWidth) up to the editor.
                    let chain = ""
                    for (let node = item; node && node !== editor; node = node.parent)
                        chain += " <- " + String(node).split("(")[0] + "[" + (node.objectName || "") + "] x="
                            + Math.round(node.x) + " w=" + Math.round(node.width)
                            + " iw=" + Math.round(node.implicitWidth || 0)
                    console.warn("OVERFLOW " + names[i] + chain)
                    if (bridgeConfig.evidenceDir)
                        grabImage(editor).save(bridgeConfig.evidenceDir + "/overflow-" + names[i] + ".png")
                }
                verify(right <= editor.width, names[i] + " right edge " + right + " > " + editor.width)
            }
            const colorField = find("sceneTextColor")
            tryVerify(function() { return editor.selectedLayer.style.color === "#f2b84b" }, 5000,
                      "color=" + editor.selectedLayer.style.color + " field=" + colorField.text
                      + " focus=" + colorField.activeFocus + " acceptable=" + colorField.acceptableInput
                      + " visible=" + colorField.visible + " notice=" + editor.notice)

            // Keyboard: copy, paste, nudge and delete act on the canvas selection.
            const canvas = find("sceneCanvasFocus")
            canvas.forceActiveFocus()
            const textId = editor.selectedLayer.id
            const textX = editor.selectedLayer.x
            keyClick(Qt.Key_Right, Qt.ShiftModifier)
            tryVerify(function() { return Math.abs(editor.selectedLayer.x - (textX + 10 / 1280)) < 1e-9 }, 5000)
            keySequence("Ctrl+C")
            tryVerify(function() { return editor.snapshot.clipboard === 1 }, 5000)
            keySequence("Ctrl+V")
            tryVerify(function() { return editor.layers.length === 4 && editor.selection[0] !== textId }, 5000)
            canvas.forceActiveFocus()
            keyClick(Qt.Key_Delete)
            tryVerify(function() { return editor.layers.length === 3 && !editor.busy }, 5000)
            const composed = canonical(editor.layers)

            // Closing with pending changes asks first; keeping the draft closes.
            const closed = createTemporaryObject(spyComponent, harness, {target: editor, signalName: "closeRequested"})
            mouseClick(find("sceneClose"))
            const guard = find("sceneCloseGuard")
            tryVerify(function() { return guard.opened }, 5000)
            compare(closed.count, 0)
            mouseClick(findChild(guard.contentItem, "sceneCloseKeepDraft"))
            tryCompare(closed, "count", 1)
            tryVerify(() => !guard.visible, 5000)

            // Reopening offers the draft; the saved revision stays until the author chooses.
            loader.active = false
            loader.active = true
            editor = loader.item
            tryVerify(function() { return editor.snapshot !== null && editor.draftPending && !editor.busy }, 5000)
            compare(editor.layers.length, 2)
            verify(find("sceneDraftBanner").visible)
            const restoreButton = find("sceneRestoreDraft")
            waitForRendering(restoreButton)
            mouseClick(restoreButton)
            tryVerify(function() { return canonical(editor.layers) === composed }, 5000,
                      "restored=" + canonical(editor.layers) + " expected=" + composed + " notice=" + editor.notice)
            verify(editor.dirty)
            verify(!editor.draftPending)
            mouseClick(find("sceneSave"))
            tryVerify(function() { return !editor.dirty && editor.notice.indexOf("salvo") >= 0 }, 5000)
            compare(editor.snapshot.draft.available, false)
        }

        function test_05_effect_nodes_and_timeline_through_the_inspector() {
            harness.Window.window.width = 1024
            harness.Window.window.height = 740
            let editor = loader.item
            const imageIndex = editor.layers.findIndex(function(layer) { return layer.kind === "image" })
            const layerId = editor.layers[imageIndex].id
            editor.edit("select", {layerId: layerId})
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.id === layerId }, 5000)

            const openEffects = find("sceneEffectsOpen")
            const viewport = find("sceneInspectorScroll").contentItem
            tryVerify(() => openEffects.enabled && !viewport.moving && !isPolishScheduled(openEffects.parent))
            viewport.contentY = viewport.originY
            openEffects.forceActiveFocus(Qt.TabFocusReason)
            function focusVisible() {
                const pos = openEffects.mapToItem(viewport, 0, 0)
                return openEffects.activeFocus && pos.y >= 0 && pos.y + openEffects.height <= viewport.height
                    && pos.x >= 0 && pos.x + openEffects.width <= viewport.width
            }
            tryVerify(focusVisible, 3000, "O foco de teclado deve revelar Editar efeitos.")
            const fullHeight = loader.height
            const originalViewportHeight = viewport.height
            loader.height = 560
            tryCompare(editor, "height", 560)
            tryVerify(() => viewport.height < originalViewportHeight)
            tryVerify(focusVisible, 3000, "Reduzir a janela deve preservar o foco visível.")
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-effects-focus.png")
            loader.height = fullHeight
            mouseClick(reveal(openEffects))
            const effects = find("sceneEffectsDialog")
            tryCompare(effects, "opened", true)
            mouseClick(findChild(effects.contentItem, "sceneEffectAdd"))
            tryVerify(function() { return editor.selectedLayer.recipe.effects?.length === 1 }, 5000)
            const effect = editor.selectedLayer.recipe.effects[0].type
            verify(editor.snapshot.layerEffects[layerId].some(function(node) { return node.type === effect }))
            const effectValue = findChild(effects.contentItem, "sceneEffectValue-" + effect)
            const oldContrast = editor.selectedLayer.recipe.effects[0].amount
            mouseClick(effectValue, effectValue.width * 0.75, effectValue.height / 2)
            tryVerify(function() { return editor.selectedLayer.recipe.effects[0].amount !== oldContrast }, 5000)
            const contrast = editor.selectedLayer.recipe.effects[0].amount
            if (bridgeConfig.evidenceDir)
                grabImage(harness.Window.window.contentItem).save(bridgeConfig.evidenceDir + "/studio-effects.png")
            effects.close()

            mouseClick(reveal(find("sceneTimelineOpen")))
            const timeline = find("sceneTimelineDialog")
            tryVerify(function() { return timeline.opened && timeline.preview !== null && !editor.busy }, 5000)
            const add = findChild(timeline.contentItem, "sceneTimelineAdd")
            mouseClick(add)
            tryVerify(function() { return timeline.frames.length === 1 && !editor.busy }, 5000)
            mouseClick(add)
            tryVerify(function() { return timeline.frames.length === 2 && !editor.busy }, 5000)
            compare(timeline.frames[1].timeMs, 250)
            mouseClick(findChild(timeline.contentItem, "sceneTimelineFrame-0"))
            const opacity = findChild(timeline.contentItem, "sceneTimelineOpacity")
            opacity.value = 0
            mouseClick(findChild(timeline.contentItem, "sceneTimelineApply"))
            tryVerify(function() { return timeline.frames[0].opacity === 0 && !editor.busy }, 5000)
            const renderer = findChild(timeline.contentItem, "sceneTimelineRenderer")
            const cursor = findChild(timeline.contentItem, "sceneTimelinePlayhead")
            tryVerify(function() { return renderer.elementAt(imageIndex) !== null }, 5000)
            compare(renderer.unsupportedTimelines.length, 0)
            cursor.value = 125
            tryVerify(function() { return Math.abs(renderer.elementAt(imageIndex).parent.opacity - 0.5) < 0.01 }, 5000)
            if (bridgeConfig.evidenceDir)
                grabImage(harness.Window.window.contentItem).save(bridgeConfig.evidenceDir + "/studio-timeline.png")
            cursor.value = 250
            tryVerify(function() { return renderer.elementAt(imageIndex).parent.opacity === 1 }, 5000)
            renderer.reducedMotion = true
            cursor.value = 0
            tryVerify(function() { return renderer.elementAt(imageIndex).parent.opacity === 1 }, 5000)

            const runtime = createTemporaryObject(runtimeRenderer, harness, {viewData: timeline.preview.view})
            verify(runtime !== null)
            const runtimeLayer = runtime.elementAt(imageIndex).parent
            compare(runtimeLayer.opacity, 0)
            tryCompare(runtimeLayer, "opacity", 1, 5000)
            timeline.close()
            mouseClick(find("sceneSave"))
            tryVerify(function() { return !editor.dirty && !editor.busy }, 5000)
            loader.active = false
            loader.active = true
            editor = loader.item
            tryVerify(function() { return editor.snapshot !== null }, 5000)
            const reopened = editor.layers.find(function(layer) { return layer.id === layerId })
            compare(reopened.recipe.effects[0].type, effect)
            compare(reopened.recipe.effects[0].amount, contrast)
            compare(reopened.timelines.enter[0].opacity, 0)
            compare(reopened.timelines.enter[1].timeMs, 250)
        }

        function test_06_single_master_wheel_through_the_scene() {
            let editor = loader.item
            editor.libraryOrigin = ""
            editor.libraryQuery = ""
            const masters = editor.masters.length
            tryVerify(function() { return find("sceneCreateWheel").enabled }, 5000)
            mouseClick(find("sceneCreateWheel"))
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.kind === "wheel" }, 5000)
            const wheelId = editor.selectedLayer.id
            compare(editor.masters.length, masters)  // no new master for the wheel
            tryVerify(function() { return editor.compiledWheels[wheelId] && editor.compiledWheels[wheelId].count === masters }, 5000)
            for (const name of ["sceneWheelNext", "sceneWheelSnap", "sceneWheelSetStart", "sceneWheelOutlineColor"]) {
                const item = find(name)
                const right = item.mapToItem(editor, item.width, 0).x
                let chain = ""
                for (let node = item; node && node !== editor; node = node.parent)
                    chain += " <- " + String(node).split("(")[0] + " w=" + Math.round(node.width) + " iw=" + Math.round(node.implicitWidth || 0)
                // A section that just became visible is laid out on the next polish.
                tryVerify(function() { return item.mapToItem(editor, item.width, 0).x <= editor.width }, 3000,
                          name + " right edge " + right + " > " + editor.width + chain)
            }
            const before = JSON.stringify(editor.selectedLayer.wheel)
            mouseClick(reveal(find("sceneWheelNext")))
            tryVerify(function() { return find("sceneWheelFocusLabel").text.indexOf("Foco: 2 de") === 0 }, 5000,
                      "label=" + find("sceneWheelFocusLabel").text + " preview=" + JSON.stringify(editor.wheelPreview)
                      + " next=" + JSON.stringify(find("sceneWheelNext").mapToItem(null, 0, 0)) + " visible=" + find("sceneWheelNext").visible)
            compare(JSON.stringify(editor.selectedLayer.wheel), before)  // preview only
            mouseClick(reveal(find("sceneWheelPrevious")))
            tryVerify(function() { return find("sceneWheelFocusLabel").text.indexOf("Foco: 1 de") === 0 }, 5000)
            mouseClick(reveal(find("sceneWheelSide-silhouette")))
            tryVerify(function() { return editor.selectedLayer.wheel.side.mode === "silhouette" }, 5000)
            tryVerify(function() {
                const entries = editor.compiledWheels[wheelId].states[0].entries
                return entries[1].recipe.nodes[0].type === "silhouette"
            }, 5000)
            typeInto(find("sceneWheelOutlineColor"), "13bdf2")
            tryVerify(function() { return editor.selectedLayer.wheel.center.outlineColor === "#13bdf2" }, 5000)
            const outline = editor.compiledWheels[wheelId].states[0].entries[0].recipe.nodes
                .filter(function(node) { return node.type === "outline" })[0]
            compare(outline.parameters.mask, "alpha")
            compare(outline.parameters.color, "#13bdf2")
            mouseClick(find("sceneSave"))
            tryVerify(function() { return !editor.dirty }, 5000)
            const previousSession = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(function() { return editor.snapshot && editor.snapshot.sessionId !== previousSession
                && editor.compiledWheels[wheelId] !== undefined }, 5000)
            editor.edit("select", {layerId: wheelId})
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.kind === "wheel" }, 5000)
            compare(editor.selectedLayer.wheel.side.mode, "silhouette")
            mouseClick(reveal(find("sceneWheelSide-grayscale")))
            tryVerify(function() { return editor.selectedLayer.wheel.side.mode === "grayscale" && editor.dirty }, 5000)
        }

        function test_07_crop_and_mask_through_the_inspector() {
            let editor = loader.item
            const imageIndex = editor.layers.findIndex(function(layer) { return layer.kind === "image" })
            const layerId = editor.layers[imageIndex].id
            editor.edit("select", {layerId: layerId})
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.id === layerId }, 5000)
            const master = editor.masters.filter(function(m) { return m.id === editor.selectedLayer.mediaId })[0]
            typeInto(find("sceneCrop-left"), "20")
            tryVerify(function() { return editor.selectedLayer.recipe.crop && editor.selectedLayer.recipe.crop.left === 0.2 }, 5000)
            mouseClick(reveal(find("sceneMask-rounded")))
            tryVerify(function() { return editor.selectedLayer.recipe.mask && editor.selectedLayer.recipe.mask.shape === "rounded" }, 5000)
            const stage = find("sceneStage")
            let image = null
            tryVerify(function() {
                const live = liveLayer(stage, layerId)
                image = live ? findChild(live, "sceneLayerImage") : null
                return image !== null && image.status === Image.Ready
                    && Math.abs(image.sourceClipRect.width - 0.8 * master.width) < 1
            }, 5000)
            fuzzyCompare(image.implicitWidth, 0.8 * master.width, 1)
            mouseClick(reveal(find("sceneMask-none")))
            tryVerify(function() { return !editor.selectedLayer.recipe.mask }, 5000)
        }

        function test_08_aspect_variant_through_the_inspector() {
            let editor = loader.item
            const textIndex = editor.layers.findIndex(function(layer) { return layer.kind === "text" })
            const layerId = editor.layers[textIndex].id
            const base = editor.layers[textIndex]
            editor.edit("select", {layerId: layerId})
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.id === layerId }, 5000)
            const aspect = find("sceneAspect")
            aspect.currentIndex = 1
            aspect.activated(1)
            tryCompare(editor, "previewAspect", "16:10")
            const stage = find("sceneStage")
            tryVerify(function() { return Math.abs(stage.width / stage.height - 1.6) < 0.01 }, 3000)
            verify(find("sceneVariantState").text.indexOf("Herdando") === 0)
            typeInto(find("sceneGeometry-x"), "64")
            tryVerify(function() {
                const layer = editor.selectedLayer
                return layer.variants && Math.abs(layer.variants["16:10"].x - 64 / 1280) < 1e-9
            }, 5000)
            compare(editor.selectedLayer.x, base.x)  // the 16:9 base is untouched
            verify(find("sceneVariantState").text.indexOf("Variante 16:10") === 0)
            const align = reveal(find("sceneAlign-left"))
            const click = spyComponent.createObject(editor, {target: align, signalName: "clicked"})
            mouseClick(align)
            compare(click.count, 1, "O clique precisa alinhar logo após a edição do campo X.")
            click.destroy()
            tryVerify(() => !editor.busy && Math.abs(editor.selectedLayer.variants["16:10"].x) < 1e-9, 5000, editor.notice)
            compare(editor.selectedLayer.x, base.x)
            mouseClick(find("sceneSave"))
            tryVerify(function() { return !editor.dirty }, 5000)
            const sessionBefore = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(function() { return editor.snapshot !== null && editor.snapshot.sessionId !== sessionBefore && editor.layers.some(function(layer) {
                return layer.id === layerId && layer.variants && layer.variants["16:10"] }) }, 5000)
            editor.edit("select", {layerId: layerId})
            tryVerify(function() { return editor.selectedLayer && editor.selectedLayer.id === layerId }, 5000)
            mouseClick(reveal(find("sceneClearVariant")))
            tryVerify(function() { return !editor.selectedLayer.variants && !editor.busy }, 5000)
            aspect.currentIndex = 0
            aspect.activated(0)
            tryCompare(editor, "previewAspect", "16:9")
        }

        function chooseContent(combo, key) {
            tryVerify(() => combo.enabled && !loader.item.busy, 5000, combo.objectName + " precisa estar pronto")
            const index = combo.values.indexOf(key)
            verify(index >= 0)
            mouseClick(reveal(combo))
            tryVerify(() => combo.popup.opened, 5000)
            keyClick(Qt.Key_Home)
            for (let i = 0; i < index; ++i)
                keyClick(Qt.Key_Down)
            compare(combo.highlightedIndex, index)
            keyClick(Qt.Key_Return)
            tryVerify(() => !combo.popup.opened && !loader.item.busy, 5000)
        }

        function test_09_contextual_text_and_action_round_trip() {
            const editor = loader.item
            const layerIndex = editor.layers.findIndex(layer => layer.kind === "text")
            const layerId = editor.layers[layerIndex].id
            editor.edit("select", {layerId: layerId})
            tryVerify(() => editor.selectedLayer?.id === layerId && !editor.busy, 5000)
            const fallback = editor.selectedLayer.text
            chooseContent(find("sceneTextBinding"), "year")
            tryVerify(() => editor.selectedLayer.content?.field === "year", 5000, editor.notice)
            chooseContent(find("sceneTextAction"), "play")
            tryVerify(() => editor.selectedLayer.content?.action === "play", 5000, editor.notice)
            compare(findChild(find("sceneLayer-" + layerId), "sceneLayerText").text, "1991")

            let preview = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { preview = result })
            tryVerify(() => preview !== null)
            const runtime = createTemporaryObject(runtimeRenderer, harness, {
                viewData: preview.view, runtimeModel: {items: [{year: "2024"}]}
            })
            verify(runtime !== null)
            const text = runtime.elementAt(layerIndex)
            compare(text.text, fallback)
            compare(text.available, false)
            runtime.runtimeModel = {items: [{year: 2024}]}
            tryCompare(text, "text", "2024")
            verify(!runtime.runSceneAction("play"))

            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.dirty && !editor.busy)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot.sessionId !== session && !editor.busy)
            const reopened = editor.layers.find(layer => layer.id === layerId)
            compare(reopened.content.field, "year")
            compare(reopened.content.action, "play")
            compare(reopened.text, fallback)
        }

        function test_10_contextual_image_uses_current_item_and_recovers_to_master() {
            const editor = loader.item
            const layerIndex = editor.layers.findIndex(layer => layer.kind === "image")
            const layerId = editor.layers[layerIndex].id
            editor.edit("select", {layerId: layerId})
            tryVerify(() => editor.selectedLayer?.id === layerId && !editor.busy, 5000)
            chooseContent(find("sceneImageBinding"), "coverUrl")
            tryVerify(() => editor.selectedLayer.content?.field === "coverUrl", 5000, editor.notice)
            const fallback = editor.masterUrl(editor.selectedLayer.mediaId)
            let preview = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { preview = result })
            tryVerify(() => preview !== null)
            const cover = "file://" + harness.bridgeConfig.photoB
            compare(preview.view.elements[layerIndex].origin.layerId, layerId)
            compare(preview.view.elements[layerIndex].contextualImage.field, "coverUrl")
            const runtime = createTemporaryObject(runtimeRenderer, harness, {
                viewData: preview.view, runtimeModel: {items: [{coverUrl: cover}]}
            })
            verify(runtime !== null)
            tryVerify(() => runtime.selectedItem.coverUrl === cover)
            compare(runtime.bindingValue(preview.view.elements[layerIndex].contextualImage, runtime.selectedItem), cover)
            compare(runtime.contextualImageFor(preview.view.elements[layerIndex], runtime.selectedItem), cover)
            tryVerify(() => runtime.elementAt(layerIndex) !== null)
            const image = findChild(runtime.elementAt(layerIndex), "sceneArtwork")
            verify(!!image)
            tryCompare(image, "runtimeSource", cover)
            tryCompare(image, "status", Image.Ready)
            compare(String(image.source), cover)
            runtime.runtimeModel = {items: [{coverUrl: cover + ".missing"}]}
            tryVerify(() => String(image.source) === fallback && image.status === Image.Ready)
            runtime.runtimeModel = {items: [{coverUrl: "https://example.invalid/cover.png"}]}
            compare(String(image.source), fallback)
            runtime.runtimeModel = {items: [{coverUrl: cover}]}
            tryVerify(() => String(image.source) === cover && image.status === Image.Ready)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.dirty && !editor.busy)
        }

        function test_11_audio_layer_plays_with_delay_and_stops_when_closed() {
            const editor = loader.item
            const count = editor.layers.length
            editor.importFile("file://" + harness.bridgeConfig.audio, "folder", {x: 0.75, y: 0.7})
            tryVerify(() => editor.layers.length === count + 1 && editor.selectedLayer?.kind === "audio"
                      && !editor.busy, 5000, editor.notice)
            const layerId = editor.selectedLayer.id
            const delay = find("sceneMediaDelay")
            reveal(delay)
            delay.forceActiveFocus()
            keyClick(Qt.Key_Up)
            tryVerify(() => editor.selectedLayer.playback.delayMs === 100 && !editor.busy, 5000, editor.notice)
            mouseClick(reveal(find("sceneMediaLoop")))
            tryVerify(() => editor.selectedLayer.playback.loop && !editor.busy, 5000, editor.notice)
            const eventPicker = find("sceneMediaEvent")
            compare(eventPicker.currentIndex, 0)
            mouseClick(reveal(eventPicker))
            tryVerify(() => eventPicker.popup.opened)
            keyClick(Qt.Key_End)
            keyClick(Qt.Key_Return)
            tryVerify(() => editor.selectedLayer.playback.event === "highlightEnter" && !editor.busy,
                      5000, editor.notice)
            mouseClick(reveal(find("sceneMediaPreview")))
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const renderer = find("sceneMediaPreviewRenderer")
            const track = renderer.elementAt(count)
            verify(track !== null && track.audioOnly && track.muted)
            compare(track.delayMs, 100)
            wait(200)
            compare(track.playbackState, "waiting")
            const simulate = find("sceneMediaChangeSelection")
            verify(simulate.visible && simulate.enabled)
            mouseClick(simulate)
            tryCompare(track, "selectionTriggered", true)
            tryVerify(() => track.position > 0 || track.playbackState === "unavailable", 5000,
                      "a trilha precisa avançar ou relatar a indisponibilidade da saída")
            if (track.playbackState === "unavailable" && track.hasAudio)
                verify(!track.audioOutputAvailable)
            mouseClick(find("sceneMediaTogglePlayback"))
            tryCompare(track, "playbackState", "idle")
            compare(track.position, 0)
            verify(!simulate.enabled)
            mouseClick(find("sceneMediaTogglePlayback"))
            wait(200)
            compare(track.playbackState, "waiting")
            mouseClick(simulate)
            tryCompare(track, "selectionTriggered", true)
            dialog.close()
            tryVerify(() => !dialog.opened)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            const reopened = editor.layers.find(layer => layer.id === layerId)
            compare(reopened.playback.delayMs, 100)
            compare(reopened.playback.loop, true)
            compare(reopened.playback.event, "highlightEnter")
        }

        function test_12_video_preview_decodes_frames_and_releases_the_track() {
            if (!harness.bridgeConfig.video) skip("ffmpeg indisponível para gravar o clipe de prova")
            const editor = loader.item
            const count = editor.layers.length
            editor.importFile("file://" + harness.bridgeConfig.video, "folder", {x: 0.75, y: 0.5})
            tryVerify(() => editor.layers.length === count + 1 && editor.selectedLayer?.kind === "video"
                      && !editor.busy, 5000, editor.notice)
            const picker = find("sceneVideoBinding")
            mouseClick(reveal(picker))
            tryVerify(() => picker.popup.opened)
            keyClick(Qt.Key_End)
            keyClick(Qt.Key_Return)
            tryVerify(() => editor.selectedLayer.content?.field === "videoUrl" && !editor.busy,
                      5000, editor.notice)
            const duration = find("sceneMediaDuration")
            reveal(duration)
            duration.forceActiveFocus()
            keyClick(Qt.Key_Up)
            tryVerify(() => editor.selectedLayer.playback.durationMs === 1000 && !editor.busy,
                      5000, editor.notice)
            mouseClick(reveal(find("sceneMediaPreview")))
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const renderer = find("sceneMediaPreviewRenderer")
            const track = renderer.elementAt(count)
            verify(track !== null && !track.audioOnly && track.muted)
            compare(track.durationMs, 1000)
            const master = String(track.masterSource)
            tryVerify(() => track.ready || track.playbackState === "unavailable", 6000,
                      "estado do vídeo: " + track.playbackState)
            if (track.ready) {
                tryCompare(track, "durationElapsed", true, 5000)
                compare(track.playbackState, "finished")
                compare(track.armed, false)
                compare(track.position, 0)
            }
            editor.playbackLibrary = {items: [{videoUrl: "https://example.invalid/media.mp4"}]}
            compare(track.clip, master)
            editor.playbackLibrary = {items: [{videoUrl: "file://" + harness.bridgeConfig.video + ".missing"}]}
            tryVerify(() => track.failedSource !== "" || track.playbackState === "unavailable",
                      5000, "estado do fallback: " + track.playbackState)
            if (track.failedSource !== "") {
                tryCompare(track, "clip", master)
                tryCompare(track, "ready", true)
            }
            dialog.close()
            tryVerify(() => !dialog.opened && editor.playbackPreview === null)
        }

        function test_13_media_library_filters_and_inserts_with_the_keyboard() {
            const editor = loader.item
            const count = editor.layers.length
            const audio = editor.masters.find(master => master.mediaType === "audio/wav")
            verify(audio !== undefined)
            const type = find("sceneLibraryType")
            const search = find("sceneLibrarySearch")
            const grid = find("sceneLibraryList")
            const wheel = find("sceneCreateWheel")
            grid.forceActiveFocus()
            tryCompare(grid, "activeFocus", true)
            grid.currentIndex = 0
            keyClick(Qt.Key_Right)
            compare(grid.currentIndex, 1)
            mouseClick(type)
            tryVerify(() => type.popup.opened)
            keyClick(Qt.Key_Home)
            for (let index = 0; index < type.values.indexOf("audio"); index++)
                keyClick(Qt.Key_Down)
            keyClick(Qt.Key_Return)
            tryCompare(editor, "libraryType", "audio")
            tryCompare(grid, "count", 1)
            verify(!wheel.enabled)

            mouseClick(find("sceneLibraryOrigin-library"))
            tryCompare(grid, "count", 0)
            verify(find("sceneLibraryHint").text.includes("Nenhuma mídia"))
            verify(!grid.activeFocusOnTab)
            mouseClick(find("sceneLibraryOrigin-folder"))
            tryCompare(grid, "count", 1)
            verify(find("sceneLibraryOrigin-folder").checked)

            mouseClick(search)
            keyClick(Qt.Key_Z)
            tryCompare(grid, "count", 0)
            keyClick(Qt.Key_Backspace)
            keyClick(Qt.Key_T, Qt.ShiftModifier)
            tryCompare(grid, "count", 1)
            grid.forceActiveFocus()
            tryCompare(grid, "activeFocus", true)
            tryCompare(grid, "currentIndex", 0)
            verify(type.mapToItem(grid, type.width, 0).x <= grid.width + 1)
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-media-library.png")
            keyClick(Qt.Key_Return)
            tryVerify(() => !editor.busy && editor.layers.length === count + 1
                      && editor.selectedLayer.mediaId === audio.id, 5000, editor.notice)
            keyClick(Qt.Key_Z, Qt.ControlModifier)
            tryVerify(() => !editor.busy && editor.layers.length === count, 5000, editor.notice)
        }

        function test_21_missing_original_is_restored_without_rebinding_layers() {
            loader.visible = false
            recoveryLoader.active = true
            const editor = recoveryLoader.item
            const master = harness.bridgeConfig.recoveryMaster
            tryVerify(() => !!editor.snapshot && !editor.busy)
            compare(editor.mediaStatus[master], "missing")
            compare(editor.layers.length, 2)
            const document = JSON.stringify(editor.documentData)
            const filter = findChild(editor, "sceneLibraryUnavailable")
            mouseClick(filter)
            verify(filter.checked)
            const grid = findChild(editor, "sceneLibraryList")
            tryCompare(grid, "count", 1)
            grid.forceActiveFocus()
            tryCompare(grid, "currentIndex", 0)
            const recovery = findChild(editor, "sceneMediaRecovery")
            const picker = findChild(editor, "sceneMediaRecoveryFile")
            const choose = findChild(editor, "sceneChooseMediaRecoveryFile")

            function selectFile(path) {
                tryVerify(() => recovery.opened)
                compare(recovery.master.id, master)
                if (bridgeConfig.evidenceDir && path === bridgeConfig.recoveryWrong)
                    grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-restore-original.png")
                mouseClick(choose)
                tryVerify(() => picker.visible)
                // Supply the result of the system picker without driving its platform UI.
                picker.selectedFile = "file://" + path
                picker.accepted()
                picker.close()
                tryVerify(() => !picker.visible && !recovery.opened && !editor.busy)
                compare(harness.requestedRecoveryPath, path)
            }

            keyClick(Qt.Key_Return)
            selectFile(bridgeConfig.recoveryWrong)
            tryVerify(() => editor.noticeIsError && editor.notice.includes("identidade"), 3000,
                      "recusa esperada: " + editor.notice)
            compare(editor.mediaStatus[master], "missing")
            compare(JSON.stringify(editor.documentData), document)

            const stage = findChild(editor, "sceneStage")
            mouseClick(liveLayer(stage, editor.layers[0].id))
            const restore = findChild(editor, "sceneRestoreSelectedMedia")
            tryVerify(() => restore.visible && restore.enabled)
            mouseClick(restore)
            selectFile(bridgeConfig.recoverySource)
            tryVerify(() => editor.mediaStatus[master] === "available")
            verify(!editor.noticeIsError && !editor.dirty)
            compare(JSON.stringify(editor.documentData), document)
            compare(editor.layers.map(layer => layer.mediaId), [master, master])
            tryVerify(() => editor.layers.every(layer =>
                findChild(liveLayer(stage, layer.id), "sceneLayerImage")?.status === Image.Ready))
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-original-restored.png")
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            compare(editor.mediaStatus[master], "available")
            compare(JSON.stringify(editor.documentData), document)
        }

        function test_14_anchor_matches_canvas_and_runtime_across_aspects() {
            const editor = loader.item
            const count = editor.layers.length
            mouseClick(find("sceneAddText"))
            tryVerify(() => !editor.busy && editor.layers.length === count + 1)
            const id = editor.selectedLayer.id
            editor.edit("set-geometry", {layerId: id, x: 0.65, y: 0.72, w: 0.26, h: 0.17})
            tryVerify(() => !editor.busy && editor.selectedLayer.x === 0.65)
            const anchor = find("sceneLayerAnchor")
            mouseClick(reveal(anchor))
            tryVerify(() => anchor.popup.opened)
            const choices = anchor.popup.contentItem
            const bottomRight = anchor.values.indexOf("bottom-right")
            choices.positionViewAtIndex(bottomRight, ListView.Contain)
            tryVerify(() => !!choices.itemAtIndex(bottomRight))
            mouseClick(choices.itemAtIndex(bottomRight))
            tryVerify(() => !editor.busy && editor.selectedLayer.anchor === "bottom-right")
            anchor.forceActiveFocus()
            tryCompare(anchor, "activeFocus", true)
            keyClick(Qt.Key_Up)
            tryVerify(() => !editor.busy && editor.selectedLayer.anchor === "bottom")
            keyClick(Qt.Key_Down)
            tryVerify(() => !editor.busy && editor.selectedLayer.anchor === "bottom-right")
            const stage = find("sceneStage")
            const aspects = find("sceneAspect")
            mouseClick(aspects)
            tryVerify(() => aspects.popup.opened)
            mouseClick(aspects.popup.contentItem.itemAtIndex(2))
            tryCompare(editor, "previewAspect", "21:9")
            const layer = liveLayer(stage, id)
            const canvasX = layer.x / stage.width
            fuzzyCompare(canvasX, 1 - 0.35 * 16 / 21, 0.001)
            fuzzyCompare(layer.width / stage.width, 0.26 * 16 / 21, 0.001)
            fuzzyCompare(layer.y / stage.height, 0.72, 0.001)

            const frames = [
                {timeMs: 0, offsetX: -0.1, offsetY: 0, opacity: 1, scale: 1, easing: "linear"},
                {timeMs: 100, offsetX: 0, offsetY: 0, opacity: 1, scale: 1, easing: "linear"}
            ]
            editor.edit("set-timeline", {layerId: id, event: "enter", frames: frames})
            tryVerify(() => !editor.busy && !!editor.selectedLayer.timelines?.enter)
            let compiled = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { compiled = result.view })
            tryVerify(() => compiled !== null)
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-anchored-composition.png")
            const runtime = createTemporaryObject(runtimeRenderer, harness, {
                width: 210, height: 90, viewData: compiled, motionPreviewTime: 0
            })
            tryVerify(() => !!runtime.elementAt(count))
            const node = runtime.elementAt(count).parent
            fuzzyCompare(node.x / runtime.width, canvasX - 0.1, 0.001)
            runtime.motionPreviewTime = 100
            tryVerify(() => Math.abs(node.x / runtime.width - canvasX) < 0.001)
            runtime.width = 180 // an exact 2:1 runtime, between the Studio's presets
            tryVerify(() => Math.abs(node.x / runtime.width - (1 - 0.35 * 8 / 9)) < 0.001)
            runtime.destroy()

            editor.edit("set-geometry", {layerId: id, x: 0.1, aspect: "21:9"})
            tryVerify(() => !editor.busy && !!editor.selectedLayer.variants?.["21:9"])
            fuzzyCompare(liveLayer(stage, id).x / stage.width, 0.1, 0.001)
            mouseClick(reveal(find("sceneClearVariant")))
            tryVerify(() => !editor.busy && !editor.selectedLayer.variants)
            fuzzyCompare(liveLayer(stage, id).x / stage.width, 1 - 0.35 * 16 / 21, 0.001)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            compare(editor.layers.find(item => item.id === id).anchor, "bottom-right")
        }

        function test_15_even_spacing_in_the_selected_aspect_is_undoable() {
            const editor = loader.item
            const ids = []
            const positions = [0.1, 0.25, 0.8]
            const widths = [0.1, 0.2, 0.1]
            compare(editor.previewAspect, "21:9")
            for (let i = 0; i < positions.length; ++i) {
                const count = editor.layers.length
                mouseClick(find("sceneAddText"))
                tryVerify(() => !editor.busy && editor.layers.length === count + 1)
                const id = editor.selectedLayer.id
                ids.push(id)
                editor.edit("set-geometry", {layerId: id, x: positions[i], w: widths[i]})
                tryVerify(() => !editor.busy && editor.selectedLayer.x === positions[i]
                          && editor.selectedLayer.w === widths[i])
            }
            for (const id of ids) {
                if (editor.selection.includes(id)) continue
                editor.edit("select", {layerId: id, extend: true})
                tryVerify(() => !editor.busy && editor.selection.includes(id))
            }
            compare(editor.selection.length, 3)
            const document = JSON.stringify(editor.documentData)
            const horizontal = find("sceneDistribute-x")
            verify(horizontal.visible && horizontal.enabled)
            mouseClick(reveal(horizontal))
            tryVerify(() => !editor.busy && !!editor.layers.find(layer => layer.id === ids[1]).variants)
            const middle = editor.layers.find(layer => layer.id === ids[1])
            fuzzyCompare(middle.variants["21:9"].x, 0.4, 0.001)
            compare(middle.x, 0.25)
            mouseClick(find("sceneUndo"))
            tryVerify(() => !editor.busy && JSON.stringify(editor.documentData) === document)
        }

        function test_16_groups_survive_reopening_and_move_members_together() {
            const editor = loader.item
            const photos = editor.imageMasters
            verify(photos.length >= 2)
            editor.edit("add-scene", {name: "Composição em grupos"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Composição em grupos")
            editor.edit("drop", {mediaId: photos[0].id, x: 0.25, y: 0.23, width: 0.22})
            tryVerify(() => !editor.busy && editor.layers.length === 1)
            const left = editor.selectedLayer.id
            editor.edit("add-text", {text: "Camada independente", x: 0.39, y: 0.65})
            tryVerify(() => !editor.busy && editor.layers.length === 2)
            const label = editor.selectedLayer.id
            editor.edit("drop", {mediaId: photos[1].id, x: 0.65, y: 0.23, width: 0.22})
            tryVerify(() => !editor.busy && editor.layers.length === 3)
            const right = editor.selectedLayer.id
            const stage = find("sceneStage")
            const leftLayer = liveLayer(stage, left)
            mouseClick(leftLayer, leftLayer.width / 2, leftLayer.height / 2, Qt.LeftButton, Qt.ShiftModifier)
            tryVerify(() => !editor.busy && editor.selection.length === 2)
            const originalOrder = editor.layers.map(layer => layer.id)
            mouseClick(reveal(find("sceneGroupSelection")))
            tryVerify(() => !editor.busy && editor.groups.length === 1 && editor.selectedGroup !== null)
            const groupId = editor.selectedGroup.id
            compare(editor.layers.map(layer => layer.id), originalOrder)
            compare(editor.selectedGroup.layerIds, [left, right])
            typeInto(find("sceneGroupName"), "Capas")
            tryVerify(() => !editor.busy && editor.selectedGroup.name === "Capas")

            const list = find("sceneLayerList")
            const disclosure = "sceneGroupDisclosure-" + groupId
            const layerRow = "sceneLayerRow-" + left
            const groupRow = "sceneGroupRow-" + groupId
            tryVerify(() => !!findChild(list, disclosure))
            mouseClick(reveal(findChild(list, disclosure)))
            tryVerify(() => editor.layerTreeRows.length === 2)
            mouseClick(reveal(findChild(list, disclosure)))
            tryVerify(() => editor.layerTreeRows.length === 4 && !!findChild(list, layerRow))
            mouseClick(reveal(findChild(list, layerRow)))
            tryVerify(() => !editor.busy && editor.selectedLayer?.id === left)
            mouseClick(reveal(findChild(list, groupRow)))
            tryVerify(() => !editor.busy && editor.selectedGroup?.id === groupId)
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-layer-group.png")

            const before = JSON.stringify(editor.currentScene)
            const leftItem = liveLayer(stage, left)
            const rightItem = liveLayer(stage, right)
            const startingLeft = leftItem.x / stage.width
            const startingRight = rightItem.x / stage.width
            const independent = editor.geometryOf(editor.layers.find(layer => layer.id === label))
            const p = rightItem.mapToItem(stage, rightItem.width / 2, rightItem.height / 2)
            mousePress(stage, p.x, p.y)
            mouseMove(stage, p.x + 24, p.y + 8, 70, Qt.LeftButton)
            verify(leftItem.x / stage.width > startingLeft + 0.01)
            mouseRelease(stage, p.x + 24, p.y + 8)
            tryVerify(() => !editor.busy && !!editor.layers.find(layer => layer.id === left).variants?.["21:9"])
            const movedLeft = editor.geometryOf(editor.layers.find(layer => layer.id === left))
            const movedRight = editor.geometryOf(editor.layers.find(layer => layer.id === right))
            fuzzyCompare(movedLeft.x - startingLeft, 24 / stage.width, 0.003)
            fuzzyCompare(movedRight.x - startingRight, movedLeft.x - startingLeft, 0.001)
            compare(editor.geometryOf(editor.layers.find(layer => layer.id === label)), independent)
            mouseClick(find("sceneUndo"))
            tryVerify(() => !editor.busy && JSON.stringify(editor.currentScene) === before)
            mouseClick(find("sceneRedo"))
            tryVerify(() => !editor.busy && JSON.stringify(editor.currentScene) !== before)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            const sceneId = editor.currentScene.id
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.groups[0].name, "Capas")
            compare(editor.groups[0].id, groupId)
            compare(editor.layers.map(layer => layer.id), originalOrder)
            editor.edit("select-group", {groupId: groupId})
            tryVerify(() => !editor.busy && editor.selectedGroup?.id === groupId)
            mouseClick(reveal(find("sceneUngroup")))
            tryVerify(() => !editor.busy && editor.groups.length === 0)
            compare(editor.layers.map(layer => layer.id), originalOrder)
        }

        function test_17_nested_tree_drag_and_reorder_persist() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Árvore de composição"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Árvore de composição")
            const ids = []
            for (let i = 0; i < 5; ++i) {
                editor.edit("add-text", {text: "Item " + (i + 1), x: 0.06 + 0.19 * i, y: 0.45})
                tryVerify(() => !editor.busy && editor.layers.length === i + 1)
                const id = editor.selectedLayer.id
                ids.push(id)
                editor.edit("set-geometry", {layerId: id, w: 0.15})
                tryVerify(() => !editor.busy && editor.selectedLayer.w === 0.15)
            }
            editor.edit("group-layers", {layerIds: ids.slice(0, 2), name: "Interface"})
            tryVerify(() => !editor.busy && editor.groups.length === 1)
            const outer = editor.selectedGroup.id
            editor.edit("group-layers", {layerIds: ids.slice(2, 4), name: "Rótulos"})
            tryVerify(() => !editor.busy && editor.groups.length === 2)
            const inner = editor.selectedGroup.id

            const list = find("sceneLayerList")
            function dragGroupTo(targetKind, targetId, fraction, placement) {
                reveal(list)
                const handle = findChild(list, "sceneTreeDrag-group-" + inner)
                const rowName = targetKind === "group" ? "sceneGroupRow-" : "sceneLayerRow-"
                const destination = findChild(list, rowName + targetId)
                verify(!!handle && !!destination)
                const start = handle.mapToItem(list, handle.width / 2, handle.height / 2)
                const end = destination.mapToItem(list, destination.width / 2, destination.height * fraction)
                mousePress(list, start.x, start.y)
                mouseMove(list, end.x, end.y, 70, Qt.LeftButton)
                tryVerify(() => editor.treeDrop?.placement === placement
                          && editor.treeDrop.target.id === targetId)
                mouseRelease(list, end.x, end.y)
            }
            dragGroupTo("group", outer, 0.5, "inside")
            tryVerify(() => !editor.busy && editor.groups.find(group => group.id === inner).parentId === outer)
            compare(editor.layers.map(layer => layer.id), ids)
            compare(editor.hierarchy.rows.find(node => node.id === inner).depth, 1)
            compare(editor.hierarchy.rows.find(node => node.id === ids[2]).depth, 2)

            mouseClick(reveal(find("sceneTreeOut")))
            tryVerify(() => !editor.busy && !editor.groups.find(group => group.id === inner).parentId)
            const reordered = [ids[0], ids[1], ids[4], ids[2], ids[3]]
            dragGroupTo("layer", ids[4], 0.2, "before")
            tryVerify(() => !editor.busy && editor.layers.map(layer => layer.id).join() === reordered.join())
            mouseClick(reveal(find("sceneTreeDown")))
            tryVerify(() => !editor.busy && editor.layers.map(layer => layer.id).join() === ids.join())
            mouseClick(reveal(find("sceneTreeUp")))
            tryVerify(() => !editor.busy && editor.layers.map(layer => layer.id).join() === reordered.join())
            mouseClick(reveal(find("sceneTreeMoveTo")))
            const move = find("sceneTreeMoveDialog")
            tryVerify(() => move.opened)
            compare(find("sceneTreeMoveChoice").currentText, "Interface")
            mouseClick(findChild(move, "sceneTreeMoveConfirm"))
            tryVerify(() => !editor.busy && editor.selectedGroup.parentId === outer)
            compare(editor.layers.map(layer => layer.id), reordered)

            const sceneId = editor.currentScene.id
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.groups.find(group => group.id === inner).parentId, outer)
            compare(editor.layers.map(layer => layer.id), reordered)
            editor.edit("select-group", {groupId: outer})
            tryVerify(() => !editor.busy && editor.selectedGroup?.id === outer)
            compare(editor.selection.length, 4)
            if (bridgeConfig.evidenceDir) {
                reveal(find("sceneLayerList"))
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-nested-layer-tree.png")
            }
        }

        function test_18_resize_and_rotate_nested_groups_in_the_selected_aspect() {
            const editor = loader.item
            const stage = find("sceneStage")
            const outer = editor.selectedGroup.id
            const inner = editor.groups.find(group => group.parentId === outer).id
            compare(editor.previewAspect, "21:9")
            const group = find("sceneGroupBounds")
            const start = editor.groupBounds
            const original = JSON.stringify(editor.currentScene)
            const handle = findChild(group, "sceneGroupHandle-se")
            verify(!!handle && handle.visible)
            const point = handle.mapToItem(stage, handle.width / 2, handle.height / 2)
            mousePress(stage, point.x, point.y)
            mouseMove(stage, point.x + 24, point.y + 16, 70, Qt.LeftButton)
            tryVerify(() => !!editor.groupResizePreview && group.width / stage.width > start.w)
            mouseRelease(stage, point.x + 24, point.y + 16)
            tryVerify(() => !editor.busy && editor.groupBounds.w > start.w)
            fuzzyCompare(editor.groupBounds.w / editor.groupBounds.h, start.w / start.h, 0.001)
            mouseClick(find("sceneUndo"))
            tryVerify(() => !editor.busy && JSON.stringify(editor.currentScene) === original)

            typeInto(find("sceneGroupGeometry-w"), "800")
            tryVerify(() => !editor.busy && Math.abs(editor.groupBounds.w - 800 / 1280) < 0.001)
            const scaled = JSON.stringify(editor.currentScene)
            editor.edit("select-group", {groupId: inner})
            tryVerify(() => !editor.busy && editor.selectedGroup.id === inner)
            const startInner = editor.groupBounds
            mouseClick(reveal(find("sceneRotateGroup")))
            tryVerify(() => !editor.busy && JSON.stringify(editor.currentScene) !== scaled)
            fuzzyCompare(editor.groupBounds.w, startInner.h / editor.previewRatio, 0.001)
            fuzzyCompare(editor.groupBounds.h, startInner.w * editor.previewRatio, 0.001)
            const leaf = editor.hierarchy.members[inner][0]
            const i = editor.layers.findIndex(layer => layer.id === leaf)
            let preview = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { preview = result.view })
            tryVerify(() => !!preview)
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-group-transform.png")
            const runtime = createTemporaryObject(runtimeRenderer, harness, {
                width: stage.width, height: stage.height, viewData: preview, motionPreviewTime: 0
            })
            tryVerify(() => !!runtime.elementAt(i))
            const node = liveLayer(stage, leaf)
            const painted = SceneTransform.mappedBounds(node, stage)
            const rendered = runtime.geometryFor(runtime.elements[i])
            fuzzyCompare(rendered.x, painted.x, 0.1)
            fuzzyCompare(rendered.y, painted.y, 0.1)
            fuzzyCompare(rendered.width, painted.width, 0.1)
            fuzzyCompare(rendered.height, painted.height, 0.1)
            runtime.destroy()

            const sceneId = editor.currentScene.id
            const document = JSON.stringify(editor.currentScene)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.dirty && !editor.busy)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(JSON.stringify(editor.currentScene), document)
        }

        function test_19_align_and_space_a_subgroup_with_other_layers() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Alinhamento de blocos"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Alinhamento de blocos")
            compare(editor.previewAspect, "21:9")
            const ids = []
            for (const [text, x, y] of [["Esquerda", 0.08, 0.2], ["Título", 0.31, 0.34],
                    ["Subtítulo", 0.39, 0.43], ["Rodapé", 0.5, 0.73], ["Direita", 0.83, 0.60]]) {
                editor.edit("add-text", {text: text, x: x, y: y})
                tryVerify(() => !editor.busy && editor.layers.length === ids.length + 1)
                const id = editor.selectedLayer.id
                ids.push(id)
                editor.edit("set-geometry", {layerId: id, w: 0.08, h: 0.08})
                tryVerify(() => !editor.busy && editor.selectedLayer.w === 0.08)
            }
            editor.edit("group-layers", {layerIds: ids.slice(1, 4), name: "Cabeçalho"})
            tryVerify(() => !editor.busy && editor.groups.length === 1)
            editor.edit("group-layers", {layerIds: ids.slice(1, 3), name: "Identificação"})
            tryVerify(() => !editor.busy && editor.groups.length === 2)
            const subgroup = editor.selectedGroup.id
            editor.edit("rotate-group", {groupId: subgroup, aspect: "21:9", degrees: 25})
            tryVerify(() => !editor.busy && !!editor.layers[1].variants?.["21:9"]?.transform)
            const originalBounds = editor.groupBounds
            const document = canonical(editor.currentScene)
            mouseClick(reveal(find("sceneAlign-hcenter")))
            tryVerify(() => !editor.busy && Math.abs(editor.groupBounds.x + editor.groupBounds.w / 2 - 0.5) < 0.001)
            fuzzyCompare(editor.groupBounds.w, originalBounds.w, 0.001)
            mouseClick(find("sceneUndo"))
            tryVerify(() => !editor.busy && canonical(editor.currentScene) === document)

            const left = reveal(find("sceneLayerRow-" + ids[0]))
            mouseClick(left, left.width / 2, left.height / 2, Qt.LeftButton, Qt.ShiftModifier)
            tryVerify(() => !editor.busy && editor.compositionCount === 2)
            reveal(find("sceneLayerRow-" + ids[4])).forceActiveFocus()
            keyClick(Qt.Key_Space, Qt.ShiftModifier)
            tryVerify(() => !editor.busy && editor.compositionCount === 3)
            compare(editor.compositionGroupIds, [subgroup])
            const toggle = reveal(find("sceneKeepCompositionGroups"))
            mouseClick(toggle)
            compare(editor.compositionCount, 4)
            mouseClick(toggle)
            compare(editor.compositionCount, 3)

            const stage = find("sceneStage")
            function rect(i) { return SceneTransform.mappedBounds(liveLayer(stage, ids[i]), stage) }
            const beforeGroup = [rect(1), rect(2)]
            mouseClick(reveal(find("sceneDistribute-x")))
            tryVerify(() => !editor.busy && canonical(editor.currentScene) !== document)
            const gapLeft = Math.min(rect(1).x, rect(2).x) - (rect(0).x + rect(0).width)
            const gapRight = rect(4).x - Math.max(rect(1).x + rect(1).width, rect(2).x + rect(2).width)
            fuzzyCompare(gapLeft, gapRight, 0.1)
            fuzzyCompare(rect(2).x - rect(1).x, beforeGroup[1].x - beforeGroup[0].x, 0.1)
            compare(editor.layers[3].x, 0.5)
            verify(!editor.layers[3].variants)

            if (bridgeConfig.evidenceDir) {
                reveal(find("sceneAlign-top"))
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-group-alignment.png")
            }
            const sceneId = editor.currentScene.id
            const distributed = canonical(editor.currentScene)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(canonical(editor.currentScene), distributed)
        }

        function test_20_projects_switch_with_a_recoverable_opacity_edit() {
            const editor = loader.item
            const initial = editor.projectId
            const other = harness.bridgeConfig.recoveryProject
            const sceneId = editor.currentScene.id
            const layerId = editor.layers[0].id
            editor.edit("select", {layerId: layerId})
            tryVerify(() => !editor.busy && editor.selectedLayer?.id === layerId)
            typeInto(find("sceneLayerOpacity"), "55")
            tryVerify(() => !editor.busy && editor.selectedLayer?.opacity === 0.55)
            const stage = find("sceneStage")
            compare(findChild(liveLayer(stage, layerId), "sceneLayerText").opacity, 0.55)
            let preview = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { preview = result.view })
            tryVerify(() => !!preview)
            const runtime = createTemporaryObject(runtimeRenderer, harness, {
                width: stage.width, height: stage.height, viewData: preview, motionPreviewTime: 0
            })
            tryVerify(() => !!runtime.elementAt(0))
            compare(runtime.elements[0].appearance.opacity, 0.55)
            compare(runtime.elementAt(0).parent.opacity, 0.55)
            runtime.destroy()

            function pick(identity) {
                mouseClick(find("sceneProjects"))
                const dialog = find("sceneProjectPicker")
                tryVerify(() => !editor.busy && dialog.opened)
                const list = dialog.contentItem
                const index = list.model.indexOf(identity)
                verify(index >= 0, "projeto ausente da lista: " + identity)
                list.positionViewAtIndex(index, ListView.Contain)
                let choice = null
                tryVerify(() => !!(choice = list.itemAtIndex(index)), 5000,
                          "projeto sem controle visível: " + identity)
                mouseClick(choice)
            }
            pick(other)
            tryVerify(() => find("sceneCloseGuard").opened)
            mouseClick(find("sceneCloseKeepDraft"))
            tryVerify(() => !editor.busy && editor.projectId === other)
            pick(initial)
            tryVerify(() => !editor.busy && editor.projectId === initial && editor.draftPending)
            editor.edit("restore-draft", {})
            tryVerify(() => !editor.busy && !editor.draftPending)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.layers[0].opacity, 0.55)
        }

        function test_22_library_carousel_uses_distinct_covers_and_keeps_fallback() {
            recoveryLoader.active = false
            loader.visible = true
            const editor = loader.item
            editor.edit("add-scene", {name: "Carrossel da biblioteca"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Carrossel da biblioteca")
            const master = editor.masters.find(item => item.mediaType.startsWith("image/"))
            const fallback = editor.masterUrl(master.id)
            for (let slot = -1; slot <= 1; slot++) {
                editor.edit("drop", {mediaId: master.id, x: 0.5 + slot * 0.26, y: 0.5, width: 0.20})
                tryVerify(() => !editor.busy && editor.layers.length === slot + 2)
                const id = editor.selectedLayer.id
                editor.edit("set-content", {layerId: id, content: {field: "coverUrl"}})
                tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "coverUrl")
                const position = find("sceneCoverOffset")
                const index = position.positions.indexOf(slot)
                verify(index >= 0)
                position.activated(index)
                tryVerify(() => !editor.busy && editor.selectedLayer?.content?.coverOffset === slot)
            }
            mouseClick(reveal(find("scenePreviewLibrary")))
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const view = find("sceneMediaPreviewRenderer")
            tryCompare(view, "drawnCount", 3)
            tryVerify(() => view.runtimeItems.length === 3, 5000,
                      JSON.stringify({runtime: view.runtimeModel, items: view.runtimeItems}))
            function cover(index) {
                const artwork = findChild(view.elementAt(index), "sceneArtwork")
                return artwork.source.toString()
            }
            const first = bridgeConfig.libraryCoverA
            const second = bridgeConfig.libraryCoverB
            tryVerify(() => cover(0) === fallback && cover(1) === first && cover(2) === second, 5000)
            mouseClick(view.elementAt(2))
            tryVerify(() => cover(0) === first && cover(1) === second && cover(2) === fallback, 5000)
            mouseClick(find("sceneLibraryNext"))
            tryVerify(() => cover(1) === fallback && cover(2) === first, 5000)
            mouseClick(find("sceneLibraryNext"))
            tryVerify(() => cover(1) === first, 5000)
            if (bridgeConfig.evidenceDir)
                grabImage(view).save(bridgeConfig.evidenceDir + "/studio-library-covers.png")
            dialog.close()
            tryVerify(() => !dialog.visible)
            const sceneId = editor.currentScene.id
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.layers.map(layer => layer.content.coverOffset), [-1, 0, 1])
        }

        function test_23_library_video_follows_selection_and_releases_the_frame() {
            const editor = loader.item
            const sceneId = editor.currentScene.id
            const initialLayers = editor.layers.length
            const beforeMedia = editor.masters.length
            mouseClick(find("sceneAddLibraryVideo"))
            tryVerify(() => !editor.busy && editor.layers.length === initialLayers + 1)
            const layer = editor.selectedLayer
            compare(layer.content.field, "videoUrl")
            verify(!layer.mediaId)
            compare(editor.masters.length, beforeMedia)
            const button = find("sceneVideoPreviewLibrary")
            const viewport = find("sceneInspectorScroll").contentItem
            tryVerify(() => {
                if (!button.visible || !button.enabled || button.height < editor.minimumInteractiveTarget)
                    return false
                editor.revealInspector(button)
                const point = button.mapToItem(viewport, button.width / 2, button.height / 2)
                return point.y >= 0 && point.y < viewport.height
            }, 3000, "Prévia de vídeo dentro da área clicável do inspetor")
            waitForRendering(button)
            const clicked = createTemporaryObject(spyComponent, harness, {target: button, signalName: "clicked"})
            mouseClick(button)
            tryCompare(clicked, "count", 1, 1000, "O clique precisa abrir a prévia de vídeo")
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const view = find("sceneMediaPreviewRenderer")
            tryVerify(() => !!view.elementAt(initialLayers))
            const video = view.elementAt(initialLayers)
            verify(video.hideUntilReady && video.muted)
            compare(video.masterSource, "")
            if (video.softwareVideoUnavailable) {
                compare(video.playbackState, "unavailable")
                verify(!video.ready && !video.armed)
            }
            const hasClips = !!bridgeConfig.libraryVideoA && !!bridgeConfig.libraryVideoB
            if (hasClips) {
                tryCompare(video, "clip", bridgeConfig.libraryVideoA)
                tryVerify(() => video.ready || video.playbackState === "unavailable", 7000, video.playbackState)
            }
            mouseClick(find("sceneLibraryNext"))
            tryCompare(view, "activeItemIndex", 1)
            if (hasClips) {
                tryCompare(video, "clip", bridgeConfig.libraryVideoB)
                tryVerify(() => video.ready || video.playbackState === "unavailable", 7000, video.playbackState)
            }
            mouseClick(find("sceneLibraryNext"))
            tryCompare(view, "activeItemIndex", 2)
            tryCompare(video, "clip", "")
            compare(video.playbackState, "unavailable")
            verify(!video.ready && !video.armed)
            const cover = findChild(view.elementAt(1), "sceneArtwork")
            tryCompare(cover, "status", Image.Ready)
            dialog.close()
            tryVerify(() => !dialog.visible && editor.playbackPreview === null)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.layers[initialLayers].content.field, "videoUrl")
            verify(!editor.layers[initialLayers].mediaId)
        }

        function test_24_external_font_and_collection_survive_save_reopen_and_render() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Coleção de teste"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Coleção de teste")
            const sceneId = editor.currentScene.id
            editor.importFile("file://" + bridgeConfig.font, "folder")
            tryVerify(() => !editor.busy && editor.fontMasters.length === 1)
            const font = editor.fontMasters[0]
            compare(font.mediaType, "font/ttf")
            editor.edit("add-text", {text: "Escolha um jogo", x: 0.1, y: 0.35})
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text")
            const id = editor.selectedLayer.id
            editor.edit("set-content", {layerId: id, content: {field: "title", titleOffset: 0}})
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.titleOffset === 0)
            const fontPicker = reveal(find("sceneTextFont"))
            waitForRendering(fontPicker)
            mouseClick(fontPicker)
            tryVerify(() => fontPicker.popup.opened)
            const choice = fontPicker.ids.indexOf(font.id)
            const options = fontPicker.popup.contentItem
            tryVerify(() => !!options.itemAtIndex(choice))
            mouseClick(options.itemAtIndex(choice))
            tryVerify(() => !editor.busy && editor.selectedLayer?.style?.fontId === font.id)
            const canvas = find("sceneLayerText")
            tryVerify(() => canvas.externalFontReady)
            compare(canvas.font.family, "Liberation Sans")
            compare(canvas.font.weight, Font.Bold)

            mouseClick(find("sceneCollectionSettings"))
            const collection = find("sceneCollectionDialog")
            tryVerify(() => collection.opened)
            find("sceneCollectionName").text = "Franquia"
            collection.accept()
            tryVerify(() => !editor.busy && editor.currentScene.collection === "Franquia")
            mouseClick(find("scenePreviewCollection"))
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const view = find("sceneMediaPreviewRenderer")
            tryVerify(() => view.elementAt(0)?.externalFontReady)
            compare(view.elementAt(0).font.family, canvas.font.family)
            compare(view.elementAt(0).font.styleName, canvas.font.styleName)
            dialog.close()
            tryVerify(() => !dialog.visible)
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const session = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== session && !editor.busy)
            editor.edit("open-scene", {sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.currentScene.collection, "Franquia")
            compare(editor.layers[0].content.titleOffset, 0)
            compare(editor.layers[0].style.fontId, font.id)
        }

        function test_25_index_jumps_by_letter_and_closes_without_closing_scene() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Índice"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Índice")
            editor.edit("add-text", {text: "Jogo em foco", x: 0.05, y: 0.2})
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text")
            const title = editor.selectedLayer.id
            editor.edit("set-content", {layerId: title, content: {field: "title", titleOffset: 0}})
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.titleOffset === 0)
            editor.edit("add-text", {text: "Letra", x: 0.4, y: 0.4})
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text")
            const marker = editor.selectedLayer.id
            editor.edit("set-content", {layerId: marker, content: {field: "indexLetter"}})
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "indexLetter")
            editor.edit("set-flag", {layerId: marker, flag: "indexOverlay", value: true})
            tryVerify(() => !editor.busy && editor.selectedLayer?.indexOverlay)
            editor.openPlaybackPreview(true)
            const dialog = find("sceneMediaPreviewDialog")
            tryVerify(() => dialog.opened)
            const view = find("sceneMediaPreviewRenderer")
            editor.playbackLibrary = {items: [
                {id: "a", title: "Árvore"}, {id: "b", title: "Ayrton"},
                {id: "c", title: "Contra"}, {id: "d", title: "Doom"}
            ]}
            tryVerify(() => view.hasLetterIndex && view.runtimeItems.length === 4)
            tryCompare(view, "indexOpacity", 0)
            mouseClick(find("sceneNextLetter"))
            tryCompare(view, "activeItemIndex", 2)
            tryCompare(view, "indexLetter", "C")
            tryCompare(view.elementAt(1), "text", "C")
            tryVerify(() => view.indexOpacity > 0)
            mouseClick(find("scenePreviousLetter"))
            tryCompare(view, "activeItemIndex", 0)
            tryCompare(view, "indexLetter", "A")
            verify(view.dismissLetterIndex())
            tryCompare(view, "indexOpacity", 0)
            verify(dialog.opened)
            dialog.close()
            tryVerify(() => !dialog.visible)
        }

        function test_26_asset_category_drag_and_dynamic_placement() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Assets"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Assets")
            const photos = editor.imageMasters.filter(master => editor.mediaIssue(master.id) === "")
            verify(photos.length >= 2)
            const master = photos[0]
            editor.edit("set-media-category", {mediaId: master.id, category: "cover"})
            tryVerify(() => !editor.busy && editor.categoryOf(editor.masters.find(row => row.id === master.id)) === "cover")
            editor.libraryQuery = ""
            editor.libraryOrigin = ""
            editor.libraryType = ""
            const category = find("sceneLibraryCategory")
            mouseClick(category)
            tryVerify(() => category.popup.opened)
            const choices = category.popup.contentItem
            const coverIndex = category.categories.indexOf("cover")
            verify(coverIndex >= 0)
            choices.positionViewAtIndex(coverIndex, ListView.Contain)
            tryVerify(() => !!choices.itemAtIndex(coverIndex))
            mouseClick(choices.itemAtIndex(coverIndex))
            tryCompare(editor, "libraryCategory", "cover")
            const grid = find("sceneLibraryList")
            const index = editor.filteredMasters.findIndex(row => row.id === master.id)
            verify(index >= 0)
            grid.positionViewAtIndex(index, GridView.Contain)
            const tile = find("sceneLibraryAsset-" + master.id)
            const stage = find("sceneStage")
            const dialog = find("sceneMediaPlacement")
            function dragTo(x, y) {
                const start = tile.mapToItem(editor, tile.width / 2, tile.width / 2)
                const end = stage.mapToItem(editor, stage.width * x, stage.height * y)
                mousePress(editor, start.x, start.y)
                mouseMove(editor, start.x + 24, start.y, 40, Qt.LeftButton)
                mouseMove(editor, end.x, end.y, 80, Qt.LeftButton)
                mouseRelease(editor, end.x, end.y)
                tryVerify(() => dialog.opened, 3000, "Soltar o asset deve abrir a escolha da camada")
            }
            dragTo(0.38, 0.46)
            compare(editor.layers.length, 0)
            mouseClick(find("scenePlaceFixedMedia"))
            tryVerify(() => !editor.busy && editor.layers.length === 1)
            const fixed = editor.selectedLayer
            verify(!fixed.content)
            fuzzyCompare(fixed.x + fixed.w / 2, 0.38, 0.05)
            dragTo(0.63, 0.53)
            const source = find("scenePlaceMediaField")
            compare(source.fields[source.currentIndex], "coverUrl")
            mouseClick(find("scenePlaceDynamicMedia"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "coverUrl")
            compare(editor.selectedLayer.mediaId, fixed.mediaId)
            const dynamicId = editor.selectedLayer.id
            mouseClick(reveal(find("sceneEditMediaBinding")))
            tryVerify(() => dialog.opened)
            const mode = find("scenePlaceMediaMode")
            mouseClick(mode)
            tryVerify(() => mode.popup.opened)
            const modes = mode.popup.contentItem
            tryVerify(() => !!modes.itemAtIndex(2))
            mouseClick(modes.itemAtIndex(2))
            compare(mode.currentIndex, 2)
            if (bridgeConfig.evidenceDir)
                grabImage(editor).save(bridgeConfig.evidenceDir + "/studio-asset-placement.png")
            mouseClick(find("scenePlaceDynamicMedia"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.hourStart === 18)
            const dynamic = editor.selectedLayer
            editor.openPlaybackPreview(true)
            const preview = find("sceneMediaPreviewDialog")
            tryVerify(() => preview.opened)
            const renderer = find("sceneMediaPreviewRenderer")
            const renderedId = editor.currentScene.id + "-" + dynamicId
            let artwork = null
            tryVerify(() => {
                const index = renderer.elements.findIndex(e => e.id === renderedId)
                const rendered = index >= 0 ? renderer.elementAt(index) : null
                artwork = rendered ? findChild(rendered, "sceneArtwork") : null
                return artwork !== null
            })
            renderer.localHour = 23
            tryVerify(() => artwork.status === Image.Ready
                && String(artwork.source) === editor.masterUrl(dynamic.content.alternateMediaId))
            renderer.localHour = 12
            tryVerify(() => artwork.status === Image.Ready
                && String(artwork.source) === editor.masterUrl(master.id))
            preview.close()
            tryVerify(() => !preview.visible)
            mouseClick(reveal(find("sceneEditMediaBinding")))
            tryVerify(() => dialog.opened)
            mouseClick(mode)
            tryVerify(() => mode.popup.opened)
            tryVerify(() => !!modes.itemAtIndex(1))
            mouseClick(modes.itemAtIndex(1))
            tryVerify(() => mode.currentIndex === 1 && !mode.popup.visible)
            const platform = find("scenePlaceMediaPlatform")
            tryVerify(() => platform.visible && platform.width > 0 && platform.height > 0)
            waitForRendering(platform)
            mouseClick(platform)
            tryVerify(() => platform.popup.opened)
            const platformOptions = platform.popup.contentItem
            const nes = platform.indexOfValue("nes-famicom")
            verify(nes >= 0)
            platformOptions.positionViewAtIndex(nes, ListView.Contain)
            tryVerify(() => !!platformOptions.itemAtIndex(nes))
            mouseClick(platformOptions.itemAtIndex(nes))
            tryCompare(platform, "currentValue", "nes-famicom")
            mouseClick(find("scenePlaceDynamicMedia"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.platformId === "nes-famicom")
            const alternateId = editor.selectedLayer.content.alternateMediaId
            editor.openPlaybackPreview(true)
            tryVerify(() => preview.opened)
            editor.playbackLibrary = {items: [{id: "game", platformId: "nes-famicom"}, {id: "other", platformId: "snes"}]}
            const platformRenderer = find("sceneMediaPreviewRenderer")
            tryVerify(() => {
                const index = platformRenderer.elements.findIndex(e => e.id === renderedId)
                const rendered = index >= 0 ? platformRenderer.elementAt(index) : null
                artwork = rendered ? findChild(rendered, "sceneArtwork") : null
                return artwork?.status === Image.Ready && String(artwork.source) === editor.masterUrl(alternateId)
            })
            verify(platformRenderer.selectRuntimeItem(1))
            tryVerify(() => artwork.status === Image.Ready
                && String(artwork.source) === editor.masterUrl(master.id))
            preview.close()
        }

        function test_27_rotate_flip_and_animate_the_logo() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Logo em movimento"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Logo em movimento")
            const master = editor.masters.find(item => item.mediaType === "image/png")
            editor.edit("drop", {mediaId: master.id, x: 0.42, y: 0.45, width: 0.24})
            tryVerify(() => !editor.busy && !!editor.selectedLayer)
            const id = editor.selectedLayer.id
            const stage = find("sceneStage")
            const handle = find("sceneRotateHandle")
            tryVerify(() => handle.visible && handle.width > 0 && handle.centerX > 0)
            const start = handle.mapToItem(stage, handle.width / 2, handle.height / 2)
            const radius = Math.abs(handle.centerY - start.y)
            mousePress(stage, start.x, start.y)
            mouseMove(stage, handle.centerX + radius, handle.centerY, 60, Qt.LeftButton)
            tryVerify(() => Math.abs(editor.rotationPreview) > 45)
            mouseRelease(stage, handle.centerX + radius, handle.centerY)
            tryVerify(() => !editor.busy && Math.abs(editor.transformOf(editor.selectedLayer)[1]) > 0.95,
                5000, "A rotação deve persistir na proporção ativa " + editor.previewAspect)
            const beforeFlip = editor.transformOf(editor.selectedLayer)
            mouseClick(reveal(find("sceneFlipHorizontal")))
            tryVerify(() => !editor.busy && editor.transformOf(editor.selectedLayer)[1] === -beforeFlip[1])
            mouseClick(reveal(find("sceneFlipVertical")))
            tryVerify(() => !editor.busy && editor.transformOf(editor.selectedLayer)[2] === -beforeFlip[2])

            const action = reveal(find("sceneVisualAction"))
            mouseClick(action)
            tryVerify(() => action.popup.opened)
            const actions = action.popup.contentItem
            const controllerAction = action.values.indexOf("open-controllers")
            actions.positionViewAtIndex(controllerAction, ListView.Contain)
            tryVerify(() => !!actions.itemAtIndex(controllerAction))
            mouseClick(actions.itemAtIndex(controllerAction))
            tryVerify(() => !editor.busy && editor.selectedLayer.content?.action === "open-controllers")

            mouseClick(reveal(find("sceneTimelineOpen")))
            const timeline = find("sceneTimelineDialog")
            tryVerify(() => timeline.opened && timeline.preview && !editor.busy)
            const add = findChild(timeline.contentItem, "sceneTimelineAdd")
            const cursor = findChild(timeline.contentItem, "sceneTimelinePlayhead")
            const override = findChild(timeline.contentItem, "sceneTimelineUseBlur")
            const blur = findChild(timeline.contentItem, "sceneTimelineBlur")
            const applyFrame = findChild(timeline.contentItem, "sceneTimelineApply")
            mouseClick(add)
            tryVerify(() => timeline.frames.length === 1 && !editor.busy && override.visible)
            mouseClick(override)
            blur.value = 48
            mouseClick(applyFrame)
            tryVerify(() => timeline.frames[0]?.blur === 48 && !editor.busy)
            cursor.value = 1000
            mouseClick(add)
            tryVerify(() => timeline.frames[1]?.timeMs === 1000 && !editor.busy)
            cursor.value = 2000
            mouseClick(add)
            tryVerify(() => timeline.frames[2]?.timeMs === 2000 && !editor.busy)
            blur.value = 0
            mouseClick(applyFrame)
            tryVerify(() => timeline.frames[2]?.blur === 0 && !editor.busy)
            mouseClick(findChild(timeline.contentItem, "sceneTimelineRepeat"))
            tryVerify(() => timeline.repeats && timeline.preview?.view?.elements?.[0]?.motionLoops?.includes("enter"))

            const renderer = findChild(timeline.contentItem, "sceneTimelineRenderer")
            tryVerify(() => !!renderer.elementAt(0))
            const image = renderer.elementAt(0)
            cursor.value = 1000
            tryCompare(image, "timelineBlur", 48)
            cursor.value = 1500
            tryCompare(image, "timelineBlur", 24)
            cursor.value = 2000
            tryCompare(image, "timelineBlur", 0)
            timeline.close()
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.dirty && !editor.busy)
            const sessionId = editor.snapshot.sessionId
            const sceneId = editor.currentScene.id
            editor.open(false)
            tryVerify(() => editor.snapshot?.sessionId !== sessionId && !editor.busy)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            const saved = editor.layers.find(layer => layer.id === id)
            compare(saved.timelineLoops[0], "enter")
            compare(saved.timelines.enter.map(frame => frame.blur), [48, 48, 0])
            compare(saved.content.action, "open-controllers")

            let persisted = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { persisted = result })
            tryVerify(() => persisted && !persisted.draft)
            const runtime = createTemporaryObject(runtimeRenderer, harness, {viewData: persisted.view,
                width: 640, height: 360, z: 500,
                interactive: true, sceneActions: {"open-controllers": true}})
            const actionSpy = createTemporaryObject(creativeActionSpy, harness, {target: runtime})
            const runtimeImage = runtime.elementAt(0)
            tryVerify(() => !!runtimeImage && runtimeImage.timelineBlur === 48)
            const center = runtimeImage.mapToItem(runtime, runtimeImage.width / 2, runtimeImage.height / 2)
            mouseClick(runtime, center.x, center.y)
            tryCompare(actionSpy, "count", 1)
            compare(actionSpy.signalArguments[0][0], "open-controllers")
            tryVerify(() => runtimeImage.timelineBlur < 30, 2300)
            tryVerify(() => runtimeImage.timelineBlur === 48, 2300)
            runtime.reducedMotion = true
            tryCompare(runtimeImage, "timelineBlur", 0)
        }

        function test_28_custom_save_presentation_and_default_preview() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Minha visão de saves"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Minha visão de saves")
            editor.edit("add-text", {text: "Sem checkpoint", x: 0.1, y: 0.25})
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text")
            editor.edit("set-content", {layerId: editor.selectedLayer.id, content: {field: "saveNote"}})
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "saveNote")
            mouseClick(reveal(find("scenePreviewCheckpoints")))
            const dialog = find("sceneCheckpointPreviewDialog")
            tryVerify(() => dialog.opened && !!dialog.compiledView)
            const shelf = findChild(dialog.contentItem, "sceneCheckpointPreviewShelf") || dialog.contentItem
            let scene = null
            tryVerify(() => {
                scene = findChild(shelf, "saveAuthoredScene")
                return scene?.elementAt(0)?.text === "Entrada da fortaleza"
            })
            const toggle = findChild(shelf, "saveTogglePresentation")
            mouseClick(toggle)
            tryVerify(() => !shelf.useAuthoredScene && findChild(shelf, "saveCheckpointList").visible)
            compare(shelf.selectedEntry.slot, 3)
            mouseClick(findChild(shelf, "saveNewCheckpoint"))
            tryVerify(() => shelf.message.includes("Gravar"))
            compare(shelf.entries.length, 2)
            dialog.close()
        }

        function test_29_add_and_preview_a_loading_bar() {
            const editor = loader.item
            editor.edit("add-scene", {name: "Preparar o jogo"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Preparar o jogo")
            mouseClick(reveal(find("sceneAddProgressBar")))
            tryVerify(() => !editor.busy && editor.selectedLayer?.progressBar === true)
            let preview = null
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "preview-motion", payload: {}}, result => { preview = result.view })
            tryVerify(() => preview?.elements?.[0]?.kind === "progress")
            const scene = createTemporaryObject(runtimeRenderer, harness, {viewData: preview,
                runtimeModel: {status: {stageMessage: "Aguardando o emulador"}}})
            tryVerify(() => scene.elementAt(0)?.indeterminate === true)
            scene.runtimeModel = {status: {progress: 0.4}}
            tryCompare(scene.elementAt(0), "value", 0.4)
        }

        function test_30_minecraft_avatar_and_selector_are_authorable() {
            if (!loader.active) {
                bridgeConfig = readConfig()
                const request = new XMLHttpRequest()
                request.open("GET", bridgeConfig.apiUrl + "/contracts", false)
                request.setRequestHeader("X-SteamZero-Token", bridgeConfig.apiToken)
                request.send()
                contracts = JSON.parse(request.responseText)
                loader.active = true
            }
            const editor = loader.item
            tryVerify(() => !!editor.snapshot && !editor.busy)
            const masterCount = editor.masters.length
            editor.edit("add-scene", {name: "Jogadores do Minecraft"})
            tryVerify(() => !editor.busy && editor.currentScene.name === "Jogadores do Minecraft")
            const sceneId = editor.currentScene.id
            mouseClick(find("sceneAddMinecraftAvatar"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "minecraftP1Avatar")
            const avatarLayer = editor.selectedLayer.id
            const avatar = findChild(find("sceneLayer-" + avatarLayer), "sceneLayerImage")
            tryCompare(avatar, "status", Image.Ready)
            compare(editor.masters.length, masterCount)
            editor.edit("set-geometry", {layerId: avatarLayer, x: 0.4, y: 0.3})
            tryVerify(() => !editor.busy && Math.abs(editor.selectedLayer.x - 0.4) < 0.001)
            const imageBinding = find("sceneImageBinding")
            imageBinding.activated(imageBinding.values.indexOf("minecraftP4Avatar"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.field === "minecraftP4Avatar")
            const consent = find("sceneMinecraftPreviewAvatar")
            tryCompare(consent, "checked", false)
            const document = JSON.stringify(editor.documentData)
            const slotImage = () => findChild(find("sceneLayer-" + avatarLayer), "sceneLayerImage")
            tryCompare(slotImage(), "status", Image.Null)

            editor.openPlaybackPreview()
            const preview = find("sceneMediaPreviewDialog")
            const renderer = find("sceneMediaPreviewRenderer")
            tryCompare(preview, "opened", true)
            compare(renderer.bindingValue({source: "minecraftPlayers", field: "minecraftP4Name"}, null),
                    "Rafa (prévia)")
            verify(!renderer.elementAt(0))
            preview.close()
            tryCompare(preview, "opened", false)
            mouseClick(reveal(consent))
            tryCompare(consent, "checked", true)
            tryCompare(slotImage(), "status", Image.Ready)
            compare(JSON.stringify(editor.documentData), document)
            compare(editor.minecraftPreviewPlayers[1].avatar, "")
            editor.openPlaybackPreview()
            tryCompare(preview, "opened", true)
            tryVerify(() => renderer.elementAt(0))
            tryCompare(findChild(renderer.elementAt(0), "sceneArtwork"), "status", Image.Ready)
            preview.close()
            tryCompare(preview, "opened", false)

            mouseClick(find("sceneAddText"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.kind === "text")
            const actions = find("sceneTextAction")
            verify(actions.values.includes("open-minecraft") && actions.values.includes("open-minecraft-participants"))
            actions.activated(actions.values.indexOf("open-minecraft-participants"))
            tryVerify(() => !editor.busy && editor.selectedLayer?.content?.action === "open-minecraft-participants")
            mouseClick(find("sceneSave"))
            tryVerify(() => !editor.busy && !editor.dirty)
            const previous = editor.snapshot.sessionId
            editor.open(false)
            tryVerify(() => !editor.busy && editor.snapshot?.sessionId !== previous)
            editor.edit("open-scene", {sceneId: sceneId})
            tryVerify(() => !editor.busy && editor.currentScene.id === sceneId)
            compare(editor.layers[0].content.field, "minecraftP4Avatar")
            compare(editor.layers[1].content.action, "open-minecraft-participants")
            compare(editor.layers[0].x, 0.4)
        }
    }
    Component { id: creativeActionSpy; SignalSpy { signalName: "sceneActionRequested" } }
}
