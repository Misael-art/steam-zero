// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Autoria direta de cena: trazer fotos, soltar, mover, redimensionar pelas
// alças, alinhar com guias, camadas, receitas e histórico. Todo gesto termina
// num pedido transacional studio.scene.* — o serviço valida e devolve o
// documento. Geometria normalizada no palco 16:9 preserva a composição quando
// a janela muda de tamanho. Nenhum QML de pacote é executado aqui.
//
// Unidades do inspetor: pixels de referência de um palco 1280 × 720. O
// documento continua normalizado; a referência só torna os valores legíveis.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window
import "sceneTransform.js" as SceneTransform
import "launcher" as LauncherUi

Item {
    id: editor
    objectName: "studioSceneEditor"

    property var linkedScene: null
    property var followedSceneLink: null
    onLinkedSceneChanged: Qt.callLater(editor.followLinkedScene)
    onBusyChanged: if (!busy) Qt.callLater(editor.followLinkedScene)

    function followLinkedScene() {
        if (!snapshot || busy || !linkedScene || followedSceneLink === linkedScene)
            return
        followedSceneLink = linkedScene
        chooseProject(linkedScene.projectId, linkedScene.sceneId)
    }

    property var requestAction: function(_id, _payload, _cb, _ecb) { return false }
    property color surfaceColor: "#0d1924"
    property color raisedColor: "#122131"
    property color borderColor: "#2a3a49"
    property color textColor: "#f2f6fb"
    property color mutedColor: "#9eabba"
    property color accentColor: "#13bdf2"
    property color errorColor: "#ff6b73"
    property color warningColor: "#f2b84b"
    property real minimumInteractiveTarget: 40
    property real visualScale: 1.0
    property bool reducedMotion: false
    property string projectId: "org.steamzero.scene-draft"
    property string initialProjectId: ""
    property var savedProjects: []
    property var snapshot: null
    property var guides: []
    property string notice: ""
    property bool noticeIsError: false
    property string draftWarning: ""
    property string libraryQuery: ""
    property string libraryOrigin: ""
    property string libraryType: ""
    property string libraryCategory: ""
    property bool libraryUnavailableOnly: false
    property bool gridVisible: false
    property bool snapEnabled: true
    // 0 = ajustar à janela; outros valores = escala sobre a referência 1280 × 720.
    property real zoom: 0
    property bool keepAspect: true
    property bool busy: false
    property var collapsedGroups: []
    property var treeDragSource: null
    property var treeDrop: null
    property point treePointer: Qt.point(-1, -1)
    property var draggedLayerIds: []
    property point dragOffset: Qt.point(0, 0)
    property var groupResizePreview: null
    property real rotationPreview: 0
    readonly property bool canTransformLayer: selection.length === 1 && !!selectedLayer
        && selectedLayer.kind !== "audio" && !selectedLayer.locked
    readonly property var transformFrame: selectedGroup ? groupBounds
        : canTransformLayer ? geometryOf(selectedLayer) : null
    property bool keepGroupAspect: true
    property bool keepCompositionGroups: true
    // Foco de prévia por wheel (não persistido): navegar não altera o documento.
    property var wheelPreview: ({})
    readonly property var compiledWheels: snapshot && snapshot.compiledWheels ? snapshot.compiledWheels : ({})

    function wheelPreviewIndex(layerId) {
        const value = wheelPreview[layerId]
        if (value !== undefined)
            return value
        const compiled = compiledWheels[layerId]
        return compiled ? compiled.selected : 0
    }

    function stepWheel(layerId, delta) {
        const next = Object.assign({}, wheelPreview)
        next[layerId] = wheelPreviewIndex(layerId) + delta
        wheelPreview = next
    }

    function setWheel(changes, message) {
        if (selectedLayer && selectedLayer.kind === "wheel")
            edit("set-wheel", {layerId: selectedLayer.id, changes: changes}, message)
    }
    signal closeRequested()
    // Emitido quando uma edição é recusada: os campos voltam ao documento.
    signal resync()

    // Os controles herdam a paleta do tema da Central, não a do estilo do host.
    palette.window: editor.surfaceColor
    palette.windowText: editor.textColor
    palette.text: editor.textColor
    palette.base: editor.raisedColor
    palette.alternateBase: editor.surfaceColor
    palette.button: editor.raisedColor
    palette.buttonText: editor.textColor
    palette.highlight: editor.accentColor
    palette.highlightedText: "#04141c"
    palette.placeholderText: editor.mutedColor
    palette.mid: editor.borderColor
    palette.dark: editor.borderColor
    palette.light: editor.raisedColor
    palette.disabled.buttonText: editor.mutedColor
    palette.disabled.text: editor.mutedColor

    Rectangle {
        anchors.fill: parent
        color: Qt.darker(editor.surfaceColor, 1.25)
        z: -1
    }

    // Campo que volta a refletir o documento a cada snapshot: digitar quebra o
    // vínculo `text:`, e uma edição recusada ou uma nova seleção não podem
    // deixar um valor que não está no documento.
    component SyncedField: TextField {
        id: syncedField
        property string modelText: ""
        text: modelText
        onModelTextChanged: text = modelText
        onActiveFocusChanged: if (activeFocus) editor.revealInspector(syncedField)
        Connections {
            target: editor
            // Um snapshot assíncrono não apaga o que o autor está digitando.
            function onSnapshotChanged() { if (!syncedField.activeFocus) syncedField.text = syncedField.modelText }
            function onResync() { syncedField.text = syncedField.modelText }
        }
    }
    component SyncedArea: TextArea {
        id: syncedArea
        property string modelText: ""
        text: modelText
        onModelTextChanged: text = modelText
        Connections {
            target: editor
            function onSnapshotChanged() { if (!syncedArea.activeFocus) syncedArea.text = syncedArea.modelText }
            function onResync() { syncedArea.text = syncedArea.modelText }
        }
    }

    // O renderer de software do Qt Quick não executa MultiEffect: nele a
    // receita não é desenhada. Mostra-se a foto original com aviso, como o
    // SceneRecipeImage do motor, em vez de esconder a camada ou simular o efeito.
    readonly property bool recipeEffectsAvailable: GraphicsInfo.api !== GraphicsInfo.Software
    readonly property string recipeBackendNotice: qsTr("Tratamento salvo, mas não desenhado neste renderer (software). A foto aparece sem o tratamento.")

    // Painéis: biblioteca e inspetor com largura própria; o canvas fica com o resto.
    readonly property real libraryPanelWidth: Math.max(190, Math.min(230, width * 0.17))
    readonly property real inspectorPanelWidth: Math.max(220, Math.min(290, width * 0.22))
    readonly property real canvasPanelWidth: Math.max(320, width - 24 - 20 - libraryPanelWidth - inspectorPanelWidth)

    readonly property int referenceWidth: 1280
    // Proporção da prévia: 16:9 é a geometria base; 16:10 (Deck) e 21:9
    // (ultrawide) editam variantes. Sem variante manual, vale a âncora ou a base.
    property string previewAspect: "16:9"
    readonly property var aspectRatios: ({"16:9": 16 / 9, "16:10": 16 / 10, "21:9": 21 / 9})
    readonly property real previewRatio: aspectRatios[previewAspect]
    readonly property bool variantMode: previewAspect !== "16:9"
    readonly property int referenceHeight: Math.round(referenceWidth / previewRatio)

    function geometryOf(layer) {
        if (!layer)
            return ({x: 0, y: 0, w: 0, h: 0})
        const variant = variantMode && layer.variants ? layer.variants[previewAspect] : undefined
        const anchored = snapshot?.anchoredGeometry?.[layer.id]?.[previewAspect]
        const source = variant || anchored || layer
        return {x: source.x, y: source.y, w: source.w, h: source.h}
    }
    function transformOf(layer) {
        const variant = variantMode ? layer?.variants?.[previewAspect] : null
        return (variant || layer)?.transform || SceneTransform.identity
    }

    function hasVariant(layer) {
        return !!layer && variantMode && !!layer.variants && !!layer.variants[previewAspect]
    }
    function fontScaleOf(layer) {
        return layer?.anchor && !hasVariant(layer) ? geometryOf(layer).h / layer.h : 1
    }
    function anchorLabel(key) {
        switch (key) {
        case "top-left": return qsTr("Canto superior esquerdo")
        case "top": return qsTr("Borda superior")
        case "top-right": return qsTr("Canto superior direito")
        case "left": return qsTr("Borda esquerda")
        case "center": return qsTr("Centro")
        case "right": return qsTr("Borda direita")
        case "bottom-left": return qsTr("Canto inferior esquerdo")
        case "bottom": return qsTr("Borda inferior")
        case "bottom-right": return qsTr("Canto inferior direito")
        default: return qsTr("Proporcional ao palco")
        }
    }
    readonly property var documentData: snapshot ? snapshot.document : null
    readonly property var currentScene: {
        if (!documentData)
            return null
        for (let i = 0; i < documentData.scenes.length; ++i)
            if (documentData.scenes[i].id === snapshot.sceneId)
                return documentData.scenes[i]
        return null
    }
    readonly property var layers: currentScene ? currentScene.layers : []
    readonly property var selection: snapshot ? snapshot.selection : []
    readonly property var groups: currentScene?.groups || []
    readonly property var groupsById: {
        const byId = Object.create(null)
        for (const group of groups)
            byId[group.id] = group
        return byId
    }
    readonly property var layersById: {
        const byId = Object.create(null)
        for (const layer of layers)
            byId[layer.id] = layer
        return byId
    }
    readonly property var hierarchy: snapshot?.layerTree || ({
        rows: layers.slice().reverse().map(layer => ({kind: "layer", id: layer.id, depth: 0, parentId: null})),
        members: ({}), selectedGroupId: null, canGroupSelection: false
    })
    readonly property var compositionGroupIds: hierarchy.compositionGroupIds || []
    readonly property int compositionCount: keepCompositionGroups
        ? (hierarchy.compositionCount ?? selection.length) : selection.length
    readonly property bool selectionLocked: layers.some(layer => layer.locked && selection.includes(layer.id))
    readonly property var selectedGroup: groupsById[hierarchy.selectedGroupId] || null
    readonly property var groupBounds: snapshot?.groupBounds?.[previewAspect] || null
    readonly property bool canTransformGroup: !!groupBounds && !busy && !selectionLocked
    readonly property bool canGroupSelection: hierarchy.canGroupSelection
    readonly property var selectedTreeNode: selectedGroup
        ? hierarchy.rows.find(node => node.kind === "group" && node.id === selectedGroup.id)
        : selectedLayer ? hierarchy.rows.find(node => node.kind === "layer" && node.id === selectedLayer.id) : null
    readonly property var selectedSiblings: selectedTreeNode
        ? hierarchy.rows.filter(node => node.parentId === selectedTreeNode.parentId) : []
    readonly property int selectedSiblingIndex: selectedSiblings.findIndex(node =>
        node.id === selectedTreeNode?.id && node.kind === selectedTreeNode?.kind)
    readonly property var treeGroupTargets: selectedTreeNode ? hierarchy.rows.filter(node =>
        node.kind === "group" && node.id !== selectedTreeNode.parentId
        && canPlaceTreeNode(selectedTreeNode, node, "inside")) : []
    readonly property var layerTreeRows: {
        const rows = []
        let hiddenDepth = -1
        for (const node of hierarchy.rows) {
            if (hiddenDepth >= 0 && node.depth > hiddenDepth)
                continue
            const group = node.kind === "group" ? groupsById[node.id] : null
            rows.push({node: node, group: group, layer: node.kind === "layer" ? layersById[node.id] : null})
            hiddenDepth = group && collapsedGroups.includes(group.id) ? node.depth : -1
        }
        return rows
    }
    readonly property var authoringControls: snapshot && snapshot.authoringControls
        ? snapshot.authoringControls : {effects: {}, motion: {events: [], easings: [], maxKeyframes: 0, maxTimeMs: 0}}
    readonly property var contentControls: authoringControls.content || {fields: [], imageFields: [], actions: [], example: {}}
    property var minecraftPreviewAvatarSlots: [1]
    readonly property int selectedMinecraftAvatarSlot: (contentControls.minecraftAvatarFields || [])
        .indexOf(selectedLayer?.content?.field) + 1
    readonly property var minecraftPreviewPlayers: [1, 2, 3, 4].map(player => ({
        name: contentControls.example?.["minecraftP" + player + "Name"] || "",
        avatar: minecraftPreviewAvatarSlots.includes(player)
            ? contentControls.example?.minecraftP1Avatar || "" : ""
    }))
    readonly property var selectedLayer: {
        if (selection.length !== 1)
            return null
        for (let i = 0; i < layers.length; ++i)
            if (layers[i].id === selection[0])
                return layers[i]
        return null
    }
    readonly property bool dirty: !!snapshot && snapshot.dirty === true
    readonly property bool draftPending: !!snapshot && !!snapshot.draft && snapshot.draft.pending === true
    readonly property var masters: documentData ? documentData.masters : []
    readonly property var mediaStatus: {
        const out = {}
        const report = snapshot && snapshot.media ? snapshot.media : []
        for (let i = 0; i < report.length; ++i)
            out[report[i].mediaId] = report[i].status
        return out
    }
    readonly property bool hasUnavailableMedia: masters.some(master => editor.mediaIssue(master.id) !== "")
    onHasUnavailableMediaChanged: if (!hasUnavailableMedia) libraryUnavailableOnly = false
    readonly property var filteredMasters: {
        const query = editor.libraryQuery.trim().toLowerCase()
        const order = editor.assetCategories.map(row => row.id)
        return masters.filter(item =>
            (editor.libraryOrigin === "" || item.origin === editor.libraryOrigin)
            && (editor.libraryType === "" || item.mediaType.startsWith(editor.libraryType + "/"))
            && (editor.libraryCategory === "" || editor.categoryOf(item) === editor.libraryCategory)
            && (!editor.libraryUnavailableOnly || editor.mediaIssue(item.id) !== "")
            && String(item.name).toLowerCase().includes(query)).sort((a, b) =>
                order.indexOf(editor.categoryOf(a)) - order.indexOf(editor.categoryOf(b))
                || a.name.localeCompare(b.name))
    }
    readonly property var assetCategories: authoringControls.assetCategories || []
    readonly property var filteredLogos: filteredMasters.filter(item => item.mediaType.startsWith("image/"))
    readonly property var imageMasters: masters.filter(item => item.mediaType.startsWith("image/"))
    readonly property var fontMasters: masters.filter(item => item.mediaType.startsWith("font/"))
    readonly property bool selectedPlayback: !!selectedLayer && !!selectedLayer.playback
    component SceneTool: Button {
        id: tool
        required property string symbol
        property string hint: text
        readonly property bool selected: checked || highlighted
        readonly property bool primary: symbol === "media-playback-start"
        readonly property real target: Math.max(40, editor.minimumInteractiveTarget)
        Layout.preferredWidth: target
        Layout.minimumWidth: target
        Layout.preferredHeight: target
        Layout.minimumHeight: target
        Accessible.name: text
        ToolTip.visible: hovered || visualFocus
        ToolTip.delay: 350
        ToolTip.text: hint
        hoverEnabled: true
        background: Rectangle {
            radius: 8
            color: tool.primary ? editor.accentColor
                : tool.down || tool.hovered ? editor.borderColor : editor.raisedColor
            border.color: tool.visualFocus ? editor.textColor : tool.selected ? editor.accentColor : "transparent"
            border.width: 2
            opacity: tool.enabled ? 1 : 0.45
        }
        contentItem: Item {
            ModernIcon {
                anchors.centerIn: parent
                width: Math.min(tool.target - 12, Math.round(22 * editor.visualScale))
                height: width
                iconName: tool.symbol
                iconColor: !tool.enabled ? editor.mutedColor
                    : tool.primary ? editor.surfaceColor : tool.selected ? editor.accentColor : editor.textColor
                Accessible.ignored: true
            }
        }
    }

    // A miniprévia é somente leitura. Não bloqueia a edição nem altera o histórico.
    property var miniView: null
    property string miniError: ""
    property int miniGeneration: 0
    function scheduleMini() {
        ++miniGeneration
        miniView = null
        miniError = ""
        miniDelay.stop()
        if (miniToggle && miniToggle.checked && snapshot && visible)
            miniDelay.restart()
    }
    onSnapshotChanged: scheduleMini()
    onVisibleChanged: if (miniToggle) scheduleMini()
    Timer {
        id: miniDelay
        interval: 240
        onTriggered: {
            const generation = editor.miniGeneration
            const fail = () => {
                if (generation === editor.miniGeneration)
                    editor.miniError = qsTr("Tentar novamente")
            }
            const sent = editor.requestAction("studio.scene.transact", {
                sessionId: editor.snapshot.sessionId, operation: "preview-motion", payload: {}
            }, result => {
                if (generation !== editor.miniGeneration) return
                if (result?.view) editor.miniView = result.view
                else fail()
            }, fail)
            if (sent === false) fail()
        }
    }

    property var playbackPreview: null
    property var playbackLibrary: null
    property var playbackControllers: []
    property bool showIndexOnCanvas: false
    readonly property string statusText: {
        if (!snapshot)
            return qsTr("Abrindo…")
        if (dirty)
            return qsTr("Alterações não salvas")
        return snapshot.saved ? qsTr("Salvo") : qsTr("Projeto novo")
    }

    // Pedidos são assíncronos e o serviço pode processá-los em outra ordem.
    // Cada snapshot traz a revisão da sessão na ordem de processamento; apply()
    // descarta um snapshot mais antigo que o exibido.
    property int pendingRequests: 0

    function call(action, payload, onSuccess) {
        editor.pendingRequests += 1
        editor.busy = true
        const dispatched = requestAction(action, payload, function(result) {
            editor.pendingRequests = Math.max(0, editor.pendingRequests - 1)
            editor.busy = editor.pendingRequests > 0
            editor.noticeIsError = false
            if (onSuccess)
                onSuccess(result || ({}))
        }, function(error) {
            editor.pendingRequests = Math.max(0, editor.pendingRequests - 1)
            editor.busy = editor.pendingRequests > 0
            editor.notice = typeof error === "string" ? error
                : (error && error.detail ? String(error.detail) : qsTr("A edição foi recusada"))
            editor.noticeIsError = true
            editor.resync()
        })
        if (dispatched === false) {
            editor.pendingRequests = Math.max(0, editor.pendingRequests - 1)
            editor.busy = editor.pendingRequests > 0
            editor.notice = qsTr("As ações de cena não estão disponíveis nesta sessão.")
            editor.noticeIsError = true
        }
    }

    function apply(result) {
        if (result.snapshot)
            result = result.snapshot
        if (editor.snapshot && result.sessionId !== editor.snapshot.sessionId)
            return
        if (editor.snapshot && Number(result.revision) < Number(editor.snapshot.revision))
            return
        if (result.sceneId !== editor.snapshot?.sceneId)
            editor.collapsedGroups = []
        editor.snapshot = result
        editor.guides = result.guides || []
        if (result.draftWrite === "failed")
            editor.draftWarning = qsTr("O rascunho automático não pôde ser gravado. Salve o projeto para preservar as alterações.")
        else if (result.draftWrite === "saved" || result.draftWrite === "none")
            editor.draftWarning = ""
    }

    // Abre o projeto salvo quando existe; senão cria um novo. Nunca sobrescreve.
    function start() {
        notice = ""
        initialProjectId = projectId
        call("studio.scene.list", {}, function(result) {
            editor.savedProjects = result.projects || []
            editor.open(!editor.savedProjects.includes(editor.projectId))
        })
    }

    function open(newProject, targetProject, targetScene) {
        const identity = targetProject || projectId
        call(newProject ? "studio.scene.create" : "studio.scene.load",
             newProject ? {projectId: identity, name: qsTr("Experiência")} : {projectId: identity},
             function(result) {
                 // Abrir adota a nova sessão; respostas atrasadas da anterior
                 // passam a ser ignoradas por apply().
                 editor.snapshot = null
                 editor.projectId = identity
                 editor.wheelPreview = ({})
                 editor.apply(result)
                 if (targetScene && targetScene !== result.sceneId)
                     editor.edit("open-scene", {sceneId: targetScene})
                 Qt.callLater(editor.followLinkedScene)
             })
    }

    function chooseProject(target, targetScene) {
        if (busy) return
        if (snapshot && target === projectId) {
            if (targetScene && snapshot?.sceneId !== targetScene)
                editor.edit("open-scene", {sceneId: targetScene})
            return
        }
        if (dirty) {
            closeGuard.nextProject = target
            closeGuard.nextScene = targetScene || ""
            closeGuard.open()
        } else {
            editor.open(!targetScene && !editor.savedProjects.includes(target), target, targetScene)
        }
    }

    function edit(operation, payload, message) {
        if (!snapshot)
            return
        call("studio.scene.transact", {sessionId: snapshot.sessionId, operation: operation,
                                       payload: payload || ({})}, function(result) {
            editor.apply(result)
            if (message)
                editor.notice = message
        })
    }

    function importFile(url, origin, dropAt) {
        if (!snapshot)
            return
        const path = decodeURIComponent(String(url).replace(/^file:\/\//, ""))
        call("studio.scene.import-media", {sessionId: snapshot.sessionId, path: path, origin: origin},
             function(result) {
                 editor.apply(result)
                 const imported = editor.masters.find(master => master.id === result.mediaId)
                 if (imported?.mediaType.startsWith("font/")) {
                     editor.notice = qsTr("Fonte disponível no inspetor das camadas de texto.")
                     return
                 }
                 editor.notice = qsTr("Mídia disponível na biblioteca do projeto.")
                 if (dropAt && result.mediaId)
                     editor.edit("drop", {mediaId: result.mediaId, x: dropAt.x, y: dropAt.y})
             })
    }

    function categoryOf(master) {
        return master.category || editor.snapshot?.assetCategoriesById?.[master.id]
            || master.mediaType.split("/")[0]
    }

    function categoryLabel(category) {
        switch (category) {
        case "icon": return qsTr("Ícones")
        case "logo": return qsTr("Logos")
        case "fanart": return qsTr("Fundos")
        case "flyer": return qsTr("Flyers")
        case "cover": return qsTr("Capas")
        case "cover3d": return qsTr("Capas 3D")
        case "cover-scan": return qsTr("Capas completas e verso")
        case "spin": return qsTr("Spins e lombadas")
        case "cartridge": return qsTr("Cartuchos e discos")
        case "wheel": return qsTr("Wheels")
        case "marquee": return qsTr("Letreiros")
        case "screenshot": return qsTr("Capturas de tela")
        case "title": return qsTr("Telas de título")
        case "manual": return qsTr("Manuais em imagem")
        case "map": return qsTr("Mapas")
        case "mix": return qsTr("Arte composta")
        case "audio": return qsTr("Áudio")
        case "video": return qsTr("Vídeos")
        case "font": return qsTr("Fontes")
        default: return qsTr("Outras imagens")
        }
    }

    function offerMediaDrop(mediaId, point, layer) {
        const master = masters.find(item => item.id === mediaId)
        if (!master || !snapshot || busy || mediaPlacement.opened || mediaIssue(mediaId) !== "")
            return false
        const kind = master.mediaType.split("/")[0]
        if (kind === "font") return false
        if (kind === "audio") {
            editor.edit("drop", {mediaId, x: point.x, y: point.y})
            return true
        }
        mediaPlacement.source = master
        mediaPlacement.point = point
        mediaPlacement.initialSession = snapshot.sessionId
        mediaPlacement.initialScene = currentScene.id
        mediaPlacement.layerId = layer?.id || ""
        const content = layer?.content || {}
        placementMode.currentIndex = content.platformId ? 1 : content.hourStart !== undefined ? 2 : 0
        placementPlatform.currentIndex = Math.max(0, placementPlatform.indexOfValue(content.platformId))
        placementStart.value = content.hourStart ?? 18
        placementEnd.value = content.hourEnd ?? 6
        placementAlternate.currentIndex = content.alternateMediaId
            ? placementAlternate.ids.indexOf(content.alternateMediaId) : 0
        const suggested = assetCategories.find(row => row.id === categoryOf(master))?.field
        placementField.currentIndex = Math.max(0, placementField.fields.indexOf(content.field || suggested))
        mediaPlacement.open()
        return true
    }

    function mediaIssue(mediaId) {
        const status = editor.mediaStatus[mediaId]
        return status === "missing" || status === "changed" ? status : ""
    }

    function openMediaRecovery(mediaId) {
        if (!snapshot || busy || mediaIssue(mediaId) === "") return
        const master = masters.find(row => row.id === mediaId)
        if (!master) return
        mediaRecovery.sessionId = snapshot.sessionId
        mediaRecovery.master = master
        mediaRecovery.open()
    }

    function restoreMedia(sessionId, mediaId, url) {
        if (snapshot?.sessionId !== sessionId || !String(url).startsWith("file://")) return
        const path = decodeURIComponent(String(url).replace(/^file:\/\/(?:localhost)?/, ""))
        call("studio.scene.restore-media", {sessionId: sessionId, mediaId: mediaId, path: path},
             function(result) {
                 if (editor.snapshot?.sessionId !== sessionId) return
                 editor.apply(result)
                 if (editor.mediaStatus[mediaId] === "available")
                     editor.notice = qsTr("Original restaurado. As camadas vinculadas já podem usá-lo.")
             })
    }

    function save(afterSave) {
        if (!snapshot)
            return
        call("studio.scene.save", {sessionId: snapshot.sessionId}, function(result) {
            editor.apply(result)
            editor.notice = qsTr("Projeto salvo.")
            if (afterSave)
                afterSave()
        })
    }

    function requestClose() {
        if (dirty) {
            closeGuard.nextProject = ""
            closeGuard.open()
        } else {
            closeRequested()
        }
    }

    // Mantém visível no inspetor o controle com foco (Tab) ou pedido.
    function revealInspector(item) {
        const flick = inspectorScroll.contentItem
        if (!item || !flick || !flick.contentItem)
            return
        let ancestor = item.parent
        while (ancestor && ancestor !== flick.contentItem)
            ancestor = ancestor.parent
        if (!ancestor)
            return
        const top = item.mapToItem(flick, 0, 0).y
        const bottom = item.mapToItem(flick, 0, item.height).y
        const padding = Math.min(8, Math.max(0, (flick.height - item.height) / 2))
        const offset = top < padding ? top - padding
            : Math.max(0, bottom - flick.height + padding)
        const first = flick.originY - flick.topMargin
        const last = Math.max(first, flick.originY + flick.contentHeight + flick.bottomMargin - flick.height)
        if (offset !== 0)
            flick.contentY = Math.max(first, Math.min(last, flick.contentY + offset))
    }

    function px(value, vertical) {
        return Math.round(Number(value) * (vertical ? referenceHeight : referenceWidth))
    }

    function setGeometryField(field, text) {
        const layer = selectedLayer
        const value = Number(text)
        if (!layer || !isFinite(value))
            return
        const geometry = geometryOf(layer)
        const payload = {layerId: layer.id, aspect: previewAspect}
        if (field === "x")
            payload.x = value / referenceWidth
        else if (field === "y")
            payload.y = value / referenceHeight
        else if (field === "w") {
            payload.w = value / referenceWidth
            if (keepAspect)
                payload.h = payload.w * geometry.h / geometry.w
        } else {
            payload.h = value / referenceHeight
            if (keepAspect)
                payload.w = payload.h * geometry.w / geometry.h
        }
        edit("set-geometry", payload)
    }

    function setGroupField(field, text) {
        if (!canTransformGroup || !text.trim()) return
        const value = Number(text) / (field === "y" || field === "h" ? referenceHeight : referenceWidth)
        if (!Number.isFinite(value)) return
        const geometry = {}
        geometry[field] = value
        if (keepGroupAspect && field === "w") geometry.h = value * groupBounds.h / groupBounds.w
        if (keepGroupAspect && field === "h") geometry.w = value * groupBounds.w / groupBounds.h
        edit("set-group-geometry", {groupId: selectedGroup.id, aspect: previewAspect, geometry: geometry})
    }

    function resizedGroup(frame, handle, dx, dy, proportional) {
        const min = authoringControls.groupGeometry.minSize
        const max = authoringControls.groupGeometry.maxSize
        const west = handle.includes("w"), east = handle.includes("e")
        const north = handle.includes("n"), south = handle.includes("s")
        let width = frame.w + (west ? -dx : east ? dx : 0)
        let height = frame.h + (north ? -dy : south ? dy : 0)
        if (proportional) {
            const pw = frame.w * referenceWidth, ph = frame.h * referenceHeight
            const factor = handle.length === 2
                ? (width * referenceWidth * pw + height * referenceHeight * ph) / (pw * pw + ph * ph)
                : (west || east ? width / frame.w : height / frame.h)
            const lower = Math.max(min / frame.w, min / frame.h)
            const upper = Math.min(max / frame.w, max / frame.h)
            const scale = Math.max(lower, Math.min(upper, factor))
            width = frame.w * scale
            height = frame.h * scale
        }
        width = Math.max(min, Math.min(max, width))
        height = Math.max(min, Math.min(max, height))
        return {
            x: frame.x + (west ? frame.w - width : east ? 0 : (frame.w - width) / 2),
            y: frame.y + (north ? frame.h - height : south ? 0 : (frame.h - height) / 2),
            w: width, h: height
        }
    }

    function nudge(dx, dy) {
        if (selection.length === 0)
            return
        moveLayers(selection, dx / referenceWidth, dy / referenceHeight, false)
    }

    function transformSelected(operation, degrees) {
        const group = !!selectedGroup
        if (busy || (group ? !canTransformGroup : !canTransformLayer))
            return
        edit("transform-selection", {
            id: group ? selectedGroup.id : selectedLayer.id, kind: group ? "group" : "layer",
            aspect: previewAspect, transform: operation, degrees: degrees || 0
        })
    }

    function moveLayers(ids, dx, dy, snap) {
        edit("move", {layerIds: ids, dx: dx, dy: dy, aspect: previewAspect, snap: snap && !variantMode})
    }

    function selectOnCanvas(layerId, extend) {
        const group = canvasGroup(layerId)
        if (group)
            edit("select-group", {groupId: group.id, extend: extend})
        else
            edit("select", {layerId: layerId, extend: extend})
    }

    function canvasGroup(layerId) {
        let group = groups.find(item => item.layerIds.includes(layerId))
        while (group?.parentId)
            group = groupsById[group.parentId]
        return group
    }

    function canPlaceTreeNode(source, target, placement) {
        if (source.kind === target.kind && source.id === target.id)
            return false
        if (source.kind === "group") {
            let parent = placement === "inside" ? target.id : target.parentId
            while (parent) {
                if (parent === source.id) return false
                parent = groupsById[parent]?.parentId
            }
        }
        return true
    }

    function moveTreeNode(source, placement, target) {
        if (!source || busy) return
        if (placement === "inside")
            collapsedGroups = collapsedGroups.filter(groupId => groupId !== target.id)
        edit("move-tree-node", {kind: source.kind, nodeId: source.id, placement: placement,
            targetKind: target?.kind || "", targetId: target?.id || ""})
    }

    function stepTreeNode(direction) {
        const target = selectedSiblings[selectedSiblingIndex + direction]
        if (target)
            moveTreeNode(selectedTreeNode, direction < 0 ? "before" : "after", target)
    }

    function previewMotion() {
        if (!snapshot)
            return
        call("studio.scene.transact", {sessionId: snapshot.sessionId,
             operation: "preview-motion", payload: {}}, function(result) {
            if (timeline.visible) timeline.preview = result
            if (checkpointPreview.visible) checkpointPreview.compiledView = result.view
        })
    }

    function contentLabel(key) {
        const controller = /^controllerP([1-8])(Name|Icon)$/.exec(key)
        if (controller)
            return (controller[2] === "Icon" ? qsTr("Ícone do controle · P%1")
                : qsTr("Nome do controle · P%1")).arg(controller[1])
        const minecraft = /^minecraftP([1-4])(Name|Avatar)$/.exec(key)
        if (minecraft)
            return (minecraft[2] === "Avatar" ? qsTr("Minecraft · Avatar do jogador %1")
                : qsTr("Minecraft · Nome do jogador %1")).arg(minecraft[1])
        switch (key) {
        case "title": return qsTr("Título selecionado")
        case "indexLetter": return qsTr("Letra do índice")
        case "selectionPosition": return qsTr("Posição na lista")
        case "platformName": return qsTr("Plataforma selecionada")
        case "year": return qsTr("Ano do jogo")
        case "genre": return qsTr("Gênero do jogo")
        case "developer": return qsTr("Desenvolvedora")
        case "publisher": return qsTr("Publicadora")
        case "releaseDate": return qsTr("Data de lançamento")
        case "players": return qsTr("Número de jogadores")
        case "coverUrl": return qsTr("Capa do jogo")
        case "fanartUrl": return qsTr("Arte de fundo")
        case "iconUrl": return qsTr("Ícone do jogo")
        case "logoUrl": return qsTr("Logo do jogo")
        case "marqueeUrl": return qsTr("Letreiro do jogo")
        case "screenshotUrl": return qsTr("Captura de tela do jogo")
        case "videoUrl": return qsTr("Vídeo do jogo")
        case "cover3dUrl": return qsTr("Capa 3D do jogo")
        case "coverScanUrl": return qsTr("Capa completa do jogo")
        case "wheelUrl": return qsTr("Wheel do jogo")
        case "spinUrl": return qsTr("Spin ou lombada do jogo")
        case "flyerUrl": return qsTr("Flyer do jogo")
        case "cartridgeUrl": return qsTr("Cartucho ou disco do jogo")
        case "titleScreenUrl": return qsTr("Tela de título do jogo")
        case "manualImageUrl": return qsTr("Página de manual do jogo")
        case "mapImageUrl": return qsTr("Mapa do jogo")
        case "mixImageUrl": return qsTr("Arte composta do jogo")
        case "select": return qsTr("Selecionar na Jornada")
        case "play": return qsTr("Jogar pela Jornada")
        case "back": return qsTr("Voltar na Jornada")
        case "retry": return qsTr("Tentar novamente")
        case "open-saves": return qsTr("Abrir partidas salvas")
        case "open-controllers": return qsTr("Abrir painel de controles")
        case "open-minecraft": return qsTr("Minecraft · Escolher perfil")
        case "open-minecraft-participants": return qsTr("Minecraft · Abrir seletor de jogadores")
        case "stageGameTitle": return qsTr("Etapa · Nome do jogo")
        case "stageMessage": return qsTr("Etapa · Estado do carregamento")
        case "saveGame": return qsTr("Saves · Nome do jogo")
        case "saveSlot": return qsTr("Saves · Checkpoint selecionado")
        case "saveDate": return qsTr("Saves · Data e hora")
        case "savePlaytime": return qsTr("Saves · Tempo de jogo")
        case "saveMarker": return qsTr("Saves · Marcação")
        case "saveNote": return qsTr("Saves · Nota")
        case "saveThumbnail": return qsTr("Saves · Captura")
        case "checkpoint-new": return qsTr("Gravar checkpoint")
        case "checkpoint-resume": return qsTr("Retomar checkpoint")
        case "checkpoint-previous": return qsTr("Checkpoint anterior")
        case "checkpoint-next": return qsTr("Próximo checkpoint")
        case "checkpoint-favorite": return qsTr("Alternar favorito")
        case "session-pause": return qsTr("Sessão · Pausar ou retomar")
        case "session-save": return qsTr("Sessão · Gravar save")
        case "session-load": return qsTr("Sessão · Carregar save")
        case "session-disc": return qsTr("Sessão · Trocar disco")
        case "session-hd-pack": return qsTr("Sessão · HD Pack")
        case "session-exit": return qsTr("Sessão · Sair do jogo")
        case "session-screenshot": return qsTr("Sessão · Capturar imagem")
        case "session-mute": return qsTr("Sessão · Silenciar")
        case "session-fast-forward": return qsTr("Sessão · Avançar rápido")
        case "session-rewind": return qsTr("Sessão · Rebobinar")
        case "session-transmission": return qsTr("Sessão · Compartilhar tela")
        case "session-record-video": return qsTr("Sessão · Gravar vídeo")
        case "session-close": return qsTr("Sessão · Voltar ao jogo")
        default: return key
        }
    }

    function setLayerContent(key, value) {
        if (!selectedLayer || busy) return
        const content = Object.assign({}, selectedLayer.content || {})
        if (value !== null && value !== "") content[key] = value
        else delete content[key]
        if (key === "field" && value !== "coverUrl") delete content.coverOffset
        if (key === "field" && value !== "title") delete content.titleOffset
        if (key === "field" && content.alternateMediaId) {
            delete content.alternateMediaId
            delete content.platformId
            delete content.hourStart
            delete content.hourEnd
        }
        edit("set-content", {layerId: selectedLayer.id, content: content})
    }

    function exampleText(layer) {
        const content = layer.content || {}
        if (Number.isInteger(content.titleOffset) && layer.text)
            return layer.text
        const value = contentControls.example[content.field]
        return value === undefined ? (layer.text || contentLabel(content.action || "")) : String(value)
    }

    function masterUrl(mediaId) {
        return snapshot && snapshot.masterRoot && mediaStatus[mediaId] === "available"
            ? "file://" + encodeURI(snapshot.masterRoot) + "/" + mediaId : ""
    }

    function mediaLabel(mediaType) {
        if (mediaType.startsWith("font/")) return qsTr("Fonte")
        if (mediaType.startsWith("audio/")) return qsTr("Áudio")
        if (mediaType.startsWith("video/")) return qsTr("Vídeo")
        return qsTr("Imagem")
    }

    function setPlayback(values) {
        if (selectedPlayback && !busy)
            edit("set-playback", {layerId: selectedLayer.id, playback: values})
    }

    function openPlaybackPreview(withLibrary, platformId, page, route, jump) {
        if (!snapshot || busy) return
        const session = snapshot.sessionId
        const refresh = playbackPreviewDialog.visible
        const operation = withLibrary ? "preview-library" : "preview-motion"
        const payload = withLibrary && platformId !== undefined ? {platformId, page} : {}
        const reference = route || (refresh ? playbackPreviewDialog.reference : null)
        if (reference)
            payload.reference = reference
        call("studio.scene.transact", {sessionId: session, operation: operation, payload: payload},
             function(result) {
                 if (!editor.snapshot || editor.snapshot.sessionId !== session
                         || (refresh && !playbackPreviewDialog.visible)) return
                 if (route) {
                     playbackPreviewDialog.history = playbackPreviewDialog.history.concat([{
                         view: editor.playbackPreview, library: editor.playbackLibrary,
                         reference: playbackPreviewDialog.reference,
                         selection: playbackPreviewDialog.previewSelection
                     }])
                     playbackPreviewDialog.reference = route
                 }
                 playbackPreviewDialog.previewSelection = jump
                     ? jump.index - (result.library.page * result.library.pageSize) : 0
                 if (!refresh || route)
                     editor.playbackPreview = result.view
                 editor.playbackLibrary = result.library || null
                 editor.playbackControllers = result.controllers || []
                 if (refresh) {
                     Qt.callLater(() => {
                         playbackRenderer.resetFocus()
                         if (jump) playbackRenderer.presentLetterIndex(jump.letter)
                     })
                 } else {
                     playbackPreviewDialog.links = result.library?.links || ({})
                     playbackPreviewDialog.open()
                 }
             })
    }

    function previewDestination(row) {
        const target = row?.previewRoute
        const links = playbackPreviewDialog.links
        return target?.kind === "platform" ? links.platform : links.collections?.[target?.name]
    }

    function openPreviewSelection() {
        const row = playbackRenderer.selectedItem
        const reference = previewDestination(row)
        if (!reference?.sceneId || playbackPreviewDialog.history.length >= 24) return
        openPlaybackPreview(true, row.platformId || "", 0, reference)
    }

    function restorePreviewMenu() {
        if (busy || !playbackPreviewDialog.history.length) return
        const history = playbackPreviewDialog.history
        const previous = history[history.length - 1]
        playbackPreviewDialog.history = history.slice(0, -1)
        playbackPreviewDialog.reference = previous.reference
        playbackPreviewDialog.previewSelection = previous.selection
        editor.playbackLibrary = previous.library
        editor.playbackPreview = previous.view
        Qt.callLater(playbackRenderer.resetFocus)
    }

    function cropRect(layer) {
        if (!layer || layer.kind !== "image" || !layer.recipe || !layer.recipe.crop)
            return Qt.rect(0, 0, 0, 0)
        let master = null
        for (let i = 0; i < masters.length; ++i)
            if (masters[i].id === layer.mediaId) master = masters[i]
        if (!master)
            return Qt.rect(0, 0, 0, 0)
        const c = layer.recipe.crop
        return Qt.rect(c.left * master.width, c.top * master.height,
                       (1 - c.left - c.right) * master.width, (1 - c.top - c.bottom) * master.height)
    }

    function masterName(mediaId) {
        for (let i = 0; i < masters.length; ++i)
            if (masters[i].id === mediaId)
                return masters[i].name
        return ""
    }

    function sceneThumbnail(scene) {
        for (let i = 0; i < scene.layers.length; ++i)
            if (scene.layers[i].kind === "image")
                return masterUrl(scene.layers[i].mediaId)
        return ""
    }

    Component.onCompleted: start()

    // Atalhos: os campos de texto aceitam primeiro as teclas de edição deles.
    Shortcut { sequences: [StandardKey.Undo]; enabled: editor.visible && !!editor.snapshot && editor.snapshot.history.canUndo; onActivated: editor.edit("undo") }
    Shortcut { sequences: [StandardKey.Redo, "Ctrl+Y"]; enabled: editor.visible && !!editor.snapshot && editor.snapshot.history.canRedo; onActivated: editor.edit("redo") }
    Shortcut { sequences: [StandardKey.Save]; enabled: editor.visible && !!editor.snapshot; onActivated: editor.save() }
    Shortcut { sequences: [StandardKey.Copy]; enabled: editor.visible && editor.selection.length > 0; onActivated: editor.edit("copy", {layerIds: editor.selection}, qsTr("%n camada(s) copiada(s).", "", editor.selection.length)) }
    Shortcut { sequences: [StandardKey.Paste]; enabled: editor.visible && !!editor.snapshot && editor.snapshot.clipboard > 0; onActivated: editor.edit("paste", {}, qsTr("Camadas coladas.")) }
    Shortcut { sequence: "Ctrl+D"; enabled: editor.visible && editor.selection.length > 0; onActivated: editor.edit("duplicate", {layerIds: editor.selection}, qsTr("Camadas duplicadas.")) }
    Shortcut { sequences: [StandardKey.Delete, "Backspace"]; enabled: editor.visible && editor.selection.length > 0 && canvasFocus.activeFocus; onActivated: editor.edit("remove-layers", {layerIds: editor.selection}, qsTr("Camadas removidas. Desfazer está disponível.")) }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.max(0, Math.min(460, editor.width - 32))
        visible: !editor.snapshot
        spacing: 16
        Label {
            text: editor.busy ? qsTr("Abrindo o projeto…") : qsTr("Não foi possível abrir o projeto")
            font.bold: true
            font.pixelSize: Math.round(20 * editor.visualScale)
            color: editor.textColor
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Label {
            text: editor.notice
            visible: text !== ""
            color: editor.errorColor
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }
        Button {
            objectName: "sceneReconnect"
            text: qsTr("Tentar novamente")
            enabled: !editor.busy
            highlighted: true
            Accessible.name: text
            Layout.minimumHeight: Math.max(48, editor.minimumInteractiveTarget)
            Layout.fillWidth: true
            onClicked: editor.start()
        }
        Button {
            text: qsTr("Escolher outro projeto")
            visible: editor.savedProjects.length > 0 && !editor.busy
            Accessible.name: text
            Layout.minimumHeight: Math.max(48, editor.minimumInteractiveTarget)
            Layout.fillWidth: true
            onClicked: projectPicker.open()
        }
        Button {
            objectName: "sceneReturn"
            text: qsTr("Voltar")
            Accessible.name: text
            Layout.minimumHeight: Math.max(48, editor.minimumInteractiveTarget)
            Layout.fillWidth: true
            onClicked: editor.requestClose()
        }
    }

    ColumnLayout {
        visible: !!editor.snapshot
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        // Cabeçalho: cena em edição, estado do documento e ações de projeto.
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ColumnLayout {
                Layout.minimumWidth: 0
                spacing: 0
                Layout.fillWidth: true
                Label {
                    text: qsTr("CENA EM EDIÇÃO")
                    color: editor.mutedColor
                    font.pixelSize: Math.round(11 * editor.visualScale)
                    font.letterSpacing: 1.2
                    font.bold: true
                }
                SyncedField {
                    id: sceneTitle
                    objectName: "sceneTitleField"
                    Layout.fillWidth: true
                    modelText: editor.currentScene ? editor.currentScene.name : ""
                    font.pixelSize: Math.round(24 * editor.visualScale)
                    font.bold: true
                    color: editor.textColor
                    background: Rectangle {
                        color: sceneTitle.activeFocus ? editor.raisedColor : "transparent"
                        border.color: sceneTitle.activeFocus ? editor.accentColor : "transparent"
                        radius: 6
                    }
                    Accessible.name: qsTr("Nome da cena")
                    onEditingFinished: if (editor.currentScene && text.trim() !== "" && text !== editor.currentScene.name)
                        editor.edit("rename-scene", {sceneId: editor.currentScene.id, name: text})
                }
            }
            Rectangle {
                objectName: "sceneDocumentStatus"
                radius: height / 2
                implicitHeight: 28
                implicitWidth: statusLabel.implicitWidth + 24
                color: editor.dirty ? Qt.rgba(0.95, 0.72, 0.29, 0.18) : Qt.rgba(0.07, 0.74, 0.95, 0.14)
                border.color: editor.dirty ? editor.warningColor : editor.borderColor
                Label {
                    id: statusLabel
                    anchors.centerIn: parent
                    text: editor.statusText
                    color: editor.dirty ? editor.warningColor : editor.textColor
                    font.pixelSize: Math.round(12 * editor.visualScale)
                }
                Accessible.role: Accessible.StaticText
                Accessible.name: statusLabel.text
            }
            SceneTool {
                symbol: "edit-undo"
                objectName: "sceneUndo"; text: qsTr("Desfazer")
                enabled: !!editor.snapshot && editor.snapshot.history.canUndo
                hint: qsTr("Desfazer (Ctrl+Z)")
                onClicked: editor.edit("undo")
            }
            SceneTool {
                symbol: "edit-redo"
                objectName: "sceneRedo"; text: qsTr("Refazer")
                enabled: !!editor.snapshot && editor.snapshot.history.canRedo
                hint: qsTr("Refazer (Ctrl+Shift+Z)")
                onClicked: editor.edit("redo")
            }
            SceneTool {
                symbol: "insert-text"
                objectName: "sceneAddText"; text: qsTr("Adicionar texto")
                enabled: !!editor.snapshot
                onClicked: editor.edit("add-text", {text: qsTr("Título"), x: 0.1, y: 0.1})
            }
            Rectangle {
                Layout.preferredWidth: 1
                Layout.preferredHeight: 26
                color: editor.borderColor
            }
            SceneTool {
                id: miniToggle
                objectName: "sceneMiniToggle"
                symbol: "view-mini"
                text: qsTr("Miniprévia")
                checkable: true
                onToggled: editor.scheduleMini()
            }
            SceneTool {
                id: playButton
                objectName: "scenePlay"
                symbol: "media-playback-start"
                text: qsTr("Reproduzir cena")
                hint: qsTr("Reproduzir cena (F5)")
                highlighted: true
                enabled: !!editor.snapshot && !editor.busy && !playbackPreviewDialog.visible
                onClicked: editor.openPlaybackPreview(false)
                Shortcut {
                    sequence: "F5"
                    enabled: editor.visible && playButton.enabled
                    onActivated: editor.openPlaybackPreview(false)
                }
            }
            Rectangle {
                Layout.preferredWidth: 1
                Layout.preferredHeight: 26
                color: editor.borderColor
            }
            SceneTool {
                symbol: "document-save"
                objectName: "sceneSave"; text: qsTr("Salvar")
                enabled: !!editor.snapshot
                highlighted: editor.dirty
                hint: qsTr("Salvar (Ctrl+S)")
                onClicked: editor.save()
            }
            SceneTool {
                symbol: "folder-open"
                objectName: "sceneProjects"; text: qsTr("Projetos")
                enabled: !editor.busy
                onClicked: editor.call("studio.scene.list", {}, function(result) {
                    editor.savedProjects = result.projects || []
                    projectPicker.open()
                })
            }
            SceneTool {
                symbol: "document-revert"
                objectName: "sceneReopen"; text: qsTr("Reabrir")
                enabled: !!editor.snapshot && editor.snapshot.saved
                hint: editor.dirty ? qsTr("Reabre a última versão salva; as alterações atuais ficam no rascunho.")
                                           : qsTr("Reabre a última versão salva")
                onClicked: editor.open(false)
            }
            SceneTool {
                symbol: "window-close"
                objectName: "sceneClose"; text: qsTr("Fechar")
                onClicked: editor.requestClose()
            }
        }

        // Recuperação: um rascunho mais novo que o salvo nunca é sobrescrito sem escolha.
        Rectangle {
            objectName: "sceneDraftBanner"
            visible: editor.draftPending
            Layout.fillWidth: true
            implicitHeight: draftRow.implicitHeight + 16
            radius: 8
            color: Qt.rgba(0.95, 0.72, 0.29, 0.14)
            border.color: editor.warningColor
            RowLayout {
                id: draftRow
                anchors.fill: parent
                anchors.margins: 8
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: editor.textColor
                    text: qsTr("Há um rascunho deste projeto com alterações que não foram salvas. Recupere-o ou descarte-o; até lá, ele fica preservado.")
                }
                Button {
                    objectName: "sceneRestoreDraft"
                    text: qsTr("Recuperar rascunho")
                    highlighted: true
                    implicitHeight: editor.minimumInteractiveTarget
                    onClicked: editor.edit("restore-draft", {}, qsTr("Rascunho recuperado. Desfazer volta à versão salva."))
                }
                Button {
                    objectName: "sceneDiscardDraft"
                    text: qsTr("Descartar")
                    implicitHeight: editor.minimumInteractiveTarget
                    onClicked: editor.edit("discard-draft", {}, qsTr("Rascunho descartado."))
                }
            }
        }

        Label {
            objectName: "sceneNotice"
            text: editor.notice
            visible: editor.notice !== ""
            color: editor.noticeIsError ? editor.errorColor : editor.accentColor
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }
        Label {
            objectName: "sceneDraftWarning"
            text: editor.draftWarning
            visible: editor.draftWarning !== ""
            color: editor.warningColor
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 10

            // A biblioteca localiza os originais antes de inserir uma camada.
            Rectangle {
                Layout.preferredWidth: editor.libraryPanelWidth
                Layout.maximumWidth: editor.libraryPanelWidth
                Layout.minimumWidth: editor.libraryPanelWidth
                clip: true
                Layout.fillHeight: true
                radius: 10
                color: editor.surfaceColor
                border.color: editor.borderColor
                DropArea {
                    anchors.fill: parent
                    onEntered: function(drag) { drag.accepted = drag.hasUrls }
                    onDropped: function(drop) {
                        if (!drop.hasUrls)
                            return
                        drop.urls.forEach(function(url) { editor.importFile(url, "folder") })
                        drop.accept()
                    }
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: qsTr("Biblioteca")
                            color: editor.textColor
                            font.bold: true
                            font.pixelSize: Math.round(17 * editor.visualScale)
                        }
                        Label {
                            objectName: "sceneLibraryCount"
                            text: qsTr("%1 de %2").arg(editor.filteredMasters.length).arg(editor.masters.length)
                            color: editor.mutedColor
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Button {
                            Layout.fillWidth: true
                            implicitHeight: editor.minimumInteractiveTarget
                            objectName: "sceneAddMedia"
                            text: qsTr("+ Mídia")
                            enabled: !!editor.snapshot
                            ToolTip.visible: hovered; ToolTip.text: qsTr("Trazer imagens, áudio ou vídeo de uma pasta")
                            onClicked: photoDialog.open()
                        }
                        Button {
                            Layout.fillWidth: true
                            implicitHeight: editor.minimumInteractiveTarget
                            text: qsTr("Biblioteca")
                            enabled: !!editor.snapshot
                            ToolTip.visible: hovered; ToolTip.text: qsTr("Escolher da biblioteca canônica")
                            onClicked: libraryDialog.open()
                        }
                    }
                    Button {
                        objectName: "sceneAddLibraryVideo"
                        Layout.fillWidth: true
                        text: qsTr("+ Vídeo da biblioteca")
                        enabled: !!editor.snapshot && !editor.busy
                        onClicked: editor.edit("add-library-video", {})
                    }
                    Button {
                        objectName: "sceneAddMinecraftAvatar"
                        Layout.fillWidth: true
                        text: qsTr("+ Avatar do Minecraft")
                        enabled: !!editor.snapshot && !editor.busy
                        onClicked: editor.edit("add-minecraft-avatar", {})
                    }
                    TextField {
                        objectName: "sceneLibrarySearch"
                        placeholderText: qsTr("Buscar mídia")
                        Accessible.name: placeholderText
                        Layout.fillWidth: true
                        text: editor.libraryQuery
                        onTextEdited: editor.libraryQuery = text
                    }
                    ComboBox {
                        objectName: "sceneLibraryCategory"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.minimumHeight: editor.minimumInteractiveTarget
                        readonly property var categories: [""].concat(editor.assetCategories.map(row => row.id))
                        model: categories.map(category => category ? editor.categoryLabel(category) : qsTr("Todas as categorias"))
                        currentIndex: Math.max(0, categories.indexOf(editor.libraryCategory))
                        Accessible.name: qsTr("Categoria de asset")
                        onActivated: index => editor.libraryCategory = categories[index]
                    }
                    ComboBox {
                        objectName: "sceneLibraryType"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.minimumHeight: editor.minimumInteractiveTarget
                        readonly property var values: ["", "image", "audio", "video", "font"]
                        model: [qsTr("Todos os tipos"), qsTr("Imagens"), qsTr("Áudio"), qsTr("Vídeos"), qsTr("Fontes")]
                        currentIndex: values.indexOf(editor.libraryType)
                        Accessible.name: qsTr("Filtrar por tipo de mídia")
                        onActivated: index => editor.libraryType = values[index]
                    }
                    Flow {
                        Layout.minimumWidth: 0
                        Layout.fillWidth: true
                        spacing: 4
                        Repeater {
                            model: [["", qsTr("Todas")], ["library", qsTr("Biblioteca")], ["folder", qsTr("Da pasta")]]
                            delegate: Button {
                                required property var modelData
                                objectName: "sceneLibraryOrigin-" + (modelData[0] || "all")
                                text: modelData[1]
                                autoExclusive: true
                                checkable: true
                                checked: editor.libraryOrigin === modelData[0]
                                highlighted: checked
                                onClicked: editor.libraryOrigin = modelData[0]
                            }
                        }
                    }
                    CheckBox {
                        objectName: "sceneLibraryUnavailable"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        visible: editor.hasUnavailableMedia
                        text: qsTr("Só indisponíveis")
                        checked: editor.libraryUnavailableOnly
                        onToggled: editor.libraryUnavailableOnly = checked
                    }
                    GridView {
                        id: libraryGrid
                        objectName: "sceneLibraryList"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        cellWidth: width / 2
                        cellHeight: cellWidth + 26
                        model: editor.filteredMasters
                        activeFocusOnTab: count > 0
                        Accessible.role: Accessible.List
                        Accessible.name: qsTr("Mídias encontradas")
                        Keys.onReturnPressed: activateMedia(currentIndex)
                        Keys.onEnterPressed: activateMedia(currentIndex)
                        Keys.onSpacePressed: activateMedia(currentIndex)
                        function activateMedia(index) {
                            const master = editor.filteredMasters[index]
                            if (!master) return
                            if (editor.mediaIssue(master.id) !== "")
                                editor.openMediaRecovery(master.id)
                            else if (master.mediaType.startsWith("font/")) {
                                if (editor.selectedLayer?.kind === "text" && !editor.selectedLayer.locked && !editor.busy)
                                    editor.edit("set-text", {layerId: editor.selectedLayer.id, style: {fontId: master.id}})
                                else {
                                    editor.noticeIsError = false
                                    editor.notice = qsTr("Selecione uma camada de texto editável para aplicar a fonte.")
                                }
                            }
                            else
                                editor.offerMediaDrop(master.id, Qt.point(0.5, 0.5))
                        }

                        ScrollBar.vertical: ScrollBar {}
                        delegate: Item {
                            id: cell
                            required property var modelData
                            required property int index
                            readonly property string issue: editor.mediaIssue(modelData.id)
                            readonly property bool fontMaster: modelData.mediaType.startsWith("font/")
                            width: libraryGrid.cellWidth
                            height: libraryGrid.cellHeight
                            Rectangle {
                                id: tile
                                property string mediaId: cell.modelData.id
                                width: cell.width - 6
                                height: cell.height - 6
                                radius: 8
                                color: editor.raisedColor
                                readonly property bool keyboardFocus: libraryGrid.activeFocus && cell.GridView.isCurrentItem
                                border.width: keyboardFocus ? 2 : 1
                                border.color: keyboardFocus ? editor.accentColor
                                    : editor.mediaStatus[cell.modelData.id] === "available" ? editor.borderColor : editor.errorColor
                                Drag.active: tileDrag.drag.active
                                Drag.keys: ["steamzero-master"]
                                Drag.mimeData: ({"text/plain": cell.modelData.id})
                                Drag.hotSpot.x: width / 2
                                Drag.hotSpot.y: width / 2
                                objectName: "sceneLibraryAsset-" + cell.modelData.id
                                Accessible.role: Accessible.Button
                                Accessible.focused: keyboardFocus
                                Accessible.name: cell.issue !== "" ? qsTr("Restaurar o original de %1").arg(cell.modelData.name)
                                    : cell.fontMaster ? qsTr("Aplicar fonte %1 à camada de texto").arg(cell.modelData.name)
                                    : qsTr("%1 %2. Inserir no centro").arg(editor.mediaLabel(cell.modelData.mediaType)).arg(cell.modelData.name)
                                Accessible.onPressAction: libraryGrid.activateMedia(cell.index)
                                Image {
                                    x: 6; y: 6
                                    width: parent.width - 12
                                    height: width * 0.7
                                    visible: cell.issue === "" && cell.modelData.mediaType.startsWith("image/")
                                    source: visible ? editor.masterUrl(cell.modelData.id) : ""
                                    fillMode: Image.PreserveAspectCrop
                                    asynchronous: true
                                    sourceSize.width: 192
                                    clip: true
                                }
                                Label {
                                    anchors.centerIn: parent
                                    width: parent.width - 8
                                    horizontalAlignment: Text.AlignHCenter
                                    wrapMode: Text.WordWrap
                                    visible: cell.issue !== "" || !cell.modelData.mediaType.startsWith("image/")
                                    text: cell.issue === "changed" ? qsTr("Original alterado")
                                        : cell.issue === "missing" ? qsTr("Original ausente")
                                        : editor.mediaLabel(cell.modelData.mediaType)
                                    color: cell.issue === "" ? editor.accentColor : editor.errorColor
                                    font.bold: true
                                }
                                Text {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.margins: 6
                                    elide: Text.ElideRight
                                    color: editor.textColor
                                    font.pixelSize: Math.round(12 * editor.visualScale)
                                    text: editor.categoryLabel(editor.categoryOf(cell.modelData)) + " · " + cell.modelData.name
                                }
                                MouseArea {
                                    id: tileDrag
                                    anchors.fill: parent
                                    acceptedButtons: Qt.LeftButton
                                    drag.target: cell.issue === "" && !cell.fontMaster ? tile : null
                                    cursorShape: cell.issue === "" && !cell.fontMaster ? Qt.OpenHandCursor : Qt.PointingHandCursor
                                    onClicked: {
                                        libraryGrid.currentIndex = cell.index
                                        libraryGrid.activateMedia(cell.index)
                                    }
                                    onReleased: {
                                        tile.Drag.drop()
                                        tile.x = 0
                                        tile.y = 0
                                    }
                                }
                                ToolButton {
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    width: 36
                                    height: 36
                                    text: "…"
                                    visible: cell.modelData.mediaType.startsWith("image/")
                                    enabled: !editor.busy
                                    Accessible.name: qsTr("Alterar categoria de %1").arg(cell.modelData.name)
                                    ToolTip.visible: hovered
                                    ToolTip.text: qsTr("Alterar categoria")
                                    onClicked: {
                                        categoryDialog.source = cell.modelData
                                        categoryPicker.currentIndex = categoryPicker.categories.indexOf(editor.categoryOf(cell.modelData))
                                        categoryDialog.open()
                                    }
                                }
                            }
                        }
                    }
                    Button {
                        objectName: "sceneCreateWheel"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: qsTr("Criar wheel com estes logos")
                        enabled: !!editor.snapshot && !editor.libraryUnavailableOnly && editor.filteredLogos.length >= 2
                            && editor.filteredLogos.length <= 12
                        ToolTip.visible: hovered
                        ToolTip.text: qsTr("Uma wheel usa cada logo uma vez; laterais e centro são receitas sobre o mesmo original (2 a 12 logos).")
                        onClicked: editor.edit("add-wheel", {mediaIds: editor.filteredLogos.map(function(m) { return m.id })},
                                               qsTr("Wheel criada com %1 logos.").arg(editor.filteredLogos.length))
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        color: editor.mutedColor
                        font.pixelSize: Math.round(12 * editor.visualScale)
                        text: editor.libraryUnavailableOnly && editor.filteredMasters.length > 0
                            ? qsTr("Selecione uma mídia indisponível para restaurar o original.")
                            : editor.masters.length === 0
                            ? qsTr("Traga mídia da biblioteca ou arraste arquivos para cá.")
                            : editor.filteredMasters.length === 0
                            ? qsTr("Nenhuma mídia corresponde aos filtros.")
                            : qsTr("Arraste uma mídia para a cena ou selecione para inserir no centro.")
                        objectName: "sceneLibraryHint"
                    }
                }
            }

            // Área de criação: palco 16:9 encaixado; posições são normalizadas.
            // Largura máxima explícita: a implícita dos rótulos e barras varia com
            // a fonte e empurrava o inspetor para fora da janela de 1024 px.
            ColumnLayout {
                Layout.fillWidth: true
                Layout.preferredWidth: editor.canvasPanelWidth
                Layout.maximumWidth: editor.canvasPanelWidth
                // Explícito: o mínimo calculado pelo conteúdo (barras, rótulos) vencia o máximo.
                Layout.minimumWidth: Math.min(320, editor.canvasPanelWidth)
                Layout.fillHeight: true
                spacing: 8

                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumWidth: 320
                    Layout.minimumHeight: 220
                    radius: 10
                    color: "#16232d"
                    border.color: editor.borderColor

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 1
                        spacing: 0
                        RowLayout {
                            Layout.fillWidth: true
                            Layout.margins: 8
                            spacing: 6
                            Label { visible: editor.canvasPanelWidth >= 580; text: qsTr("%1 × %2").arg(editor.referenceWidth).arg(editor.referenceHeight); color: editor.mutedColor }
                            Item { Layout.fillWidth: true }
                            SceneTool {
                                symbol: "view-dashboard"
                                objectName: "sceneGridToggle"
                                text: qsTr("Grade")
                                checkable: true
                                checked: editor.gridVisible
                                onToggled: editor.gridVisible = checked
                            }
                            SceneTool {
                                symbol: "snap"
                                objectName: "sceneSnapToggle"
                                text: qsTr("Encaixe")
                                checkable: true
                                checked: editor.snapEnabled
                                hint: qsTr("Encaixar nas bordas, no centro e nas outras camadas")
                                onToggled: editor.snapEnabled = checked
                            }
                            ComboBox {
                                objectName: "sceneAspect"
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                model: [qsTr("16:9 · Full HD"), qsTr("16:10 · Deck"), qsTr("21:9 · ultrawide")]
                                readonly property var values: ["16:9", "16:10", "21:9"]
                                currentIndex: Math.max(0, values.indexOf(editor.previewAspect))
                                onActivated: function(index) { editor.previewAspect = values[index] }
                                Accessible.name: qsTr("Proporção da prévia")
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("16:9 edita a geometria base; 16:10 e 21:9 editam variantes da camada")
                            }
                            ComboBox {
                                objectName: "sceneZoom"
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                model: [qsTr("Ajustar à janela"), "50%", "100%", "150%", "200%"]
                                readonly property var values: [0, 0.5, 1, 1.5, 2]
                                currentIndex: Math.max(0, values.indexOf(editor.zoom))
                                onActivated: function(index) { editor.zoom = values[index] }
                                Accessible.name: qsTr("Zoom do palco")
                            }
                        }

                        Flickable {
                            id: area
                            objectName: "sceneEditArea"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            clip: true
                            interactive: false
                            readonly property real fitWidth: Math.max(1, Math.min(width - 32, (height - 32) * editor.previewRatio))
                            readonly property real stageWidth: editor.zoom > 0 ? editor.referenceWidth * editor.zoom : fitWidth
                            readonly property real stageHeight: stageWidth / editor.previewRatio
                            contentWidth: Math.max(width, stageWidth + 32)
                            contentHeight: Math.max(height, stageHeight + 32)
                            ScrollBar.horizontal: ScrollBar { policy: area.contentWidth > area.width ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                            ScrollBar.vertical: ScrollBar { policy: area.contentHeight > area.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                            WheelHandler {
                                acceptedModifiers: Qt.NoModifier
                                onWheel: function(event) {
                                    area.contentY = Math.max(0, Math.min(area.contentHeight - area.height, area.contentY - event.angleDelta.y))
                                    area.contentX = Math.max(0, Math.min(area.contentWidth - area.width, area.contentX - event.angleDelta.x))
                                }
                            }

                            FocusScope {
                                id: canvasFocus
                                objectName: "sceneCanvasFocus"
                                width: area.contentWidth
                                height: area.contentHeight
                                activeFocusOnTab: true
                                Accessible.name: qsTr("Palco da cena. Setas movem a seleção; Shift+setas movem 10 px.")
                                Keys.onPressed: function(event) {
                                    const step = (event.modifiers & Qt.ShiftModifier) ? 10 : 1
                                    if (event.key === Qt.Key_Left) editor.nudge(-step, 0)
                                    else if (event.key === Qt.Key_Right) editor.nudge(step, 0)
                                    else if (event.key === Qt.Key_Up) editor.nudge(0, -step)
                                    else if (event.key === Qt.Key_Down) editor.nudge(0, step)
                                    else if (event.key === Qt.Key_Escape) editor.edit("select", {layerId: null})
                                    else return
                                    event.accepted = true
                                }

                                Rectangle {
                                    anchors.fill: stage
                                    anchors.margins: -2
                                    color: "transparent"
                                    border.width: canvasFocus.activeFocus ? 2 : 0
                                    border.color: editor.accentColor
                                    radius: 3
                                }

                                Rectangle {
                                    id: stage
                                    objectName: "sceneStage"
                                    width: area.stageWidth
                                    height: area.stageHeight
                                    x: (canvasFocus.width - width) / 2
                                    y: (canvasFocus.height - height) / 2
                                    color: "#0b1620"
                                    border.color: editor.borderColor

                                    function toStage(px, py) { return Qt.point(px / width, py / height) }

                                    MouseArea {
                                        anchors.fill: parent
                                        onClicked: {
                                            canvasFocus.forceActiveFocus()
                                            editor.edit("select", {layerId: null})
                                        }
                                    }

                                    // Fotos da biblioteca e arquivos do gerenciador de arquivos.
                                    DropArea {
                                        anchors.fill: parent
                                        onEntered: function(drag) {
                                            drag.accepted = drag.keys.indexOf("steamzero-master") >= 0 || drag.hasUrls
                                        }
                                        onDropped: function(drop) {
                                            const p = stage.toStage(drop.x, drop.y)
                                            if (drop.source && drop.source.mediaId) {
                                                if (!editor.offerMediaDrop(drop.source.mediaId, p)) {
                                                    drop.accepted = false
                                                    return
                                                }
                                            } else if (drop.hasUrls) {
                                                drop.urls.forEach(function(url, i) {
                                                    editor.importFile(url, "folder", Qt.point(p.x + i * 0.02, p.y + i * 0.02))
                                                })
                                            }
                                            drop.accept()
                                        }
                                    }

                                    Repeater {
                                        model: editor.gridVisible ? 15 : 0
                                        delegate: Rectangle {
                                            required property int index
                                            x: (index + 1) * stage.width / 16
                                            width: 1; height: stage.height
                                            color: editor.mutedColor; opacity: 0.18
                                        }
                                    }
                                    Repeater {
                                        model: editor.gridVisible ? 8 : 0
                                        delegate: Rectangle {
                                            required property int index
                                            y: (index + 1) * stage.height / 9
                                            height: 1; width: stage.width
                                            color: editor.mutedColor; opacity: 0.18
                                        }
                                    }

                                    Repeater {
                                        model: editor.layers
                                        delegate: Item {
                                            id: layerItem
                                            required property var modelData
                                            required property int index
                                            objectName: "sceneLayer-" + modelData.id
                                            readonly property bool selected: editor.selection.indexOf(modelData.id) >= 0
                                            readonly property var style: modelData.style || ({})
                                            readonly property real layerOpacity: modelData.opacity ?? 1
                                            readonly property var geometry: editor.geometryOf(modelData)
                                            readonly property bool dragging: editor.draggedLayerIds.includes(modelData.id)
                                            readonly property var basis: editor.transformOf(modelData)
                                            readonly property bool transformed: basis.some((value, index) =>
                                                value !== SceneTransform.identity[index])
                                            property var localResizePreview: null
                                            readonly property var resizing: selected && editor.groupResizePreview
                                                ? SceneTransform.resizedMember(geometry, basis, editor.groupBounds,
                                                    editor.groupResizePreview) : null
                                            readonly property var turning: selected && editor.rotationPreview && editor.transformFrame
                                                ? SceneTransform.rotatedMember(geometry, basis, editor.transformFrame,
                                                    editor.rotationPreview, stage.width / stage.height) : null
                                            x: (turning || resizing || localResizePreview || geometry).x * stage.width + (dragging ? editor.dragOffset.x : 0)
                                            y: (turning || resizing || localResizePreview || geometry).y * stage.height + (dragging ? editor.dragOffset.y : 0)
                                            width: (localResizePreview || geometry).w * stage.width
                                            height: (localResizePreview || geometry).h * stage.height
                                            transform: Matrix4x4 {
                                                matrix: SceneTransform.centered(layerItem.turning?.basis || layerItem.resizing?.basis || layerItem.basis,
                                                    layerItem.width, layerItem.height)
                                            }
                                            visible: modelData.visible && (!modelData.indexOverlay
                                                || editor.showIndexOnCanvas || selected)
                                            z: index

                                            // Recorte de `cover` só na foto: as alças ficam fora do clip
                                            // e continuam recebendo o ponteiro.
                                            Item {
                                                id: photoContent
                                                anchors.fill: parent
                                                clip: layerItem.modelData.kind === "image"
                                                opacity: photoMask.status === Loader.Ready ? 1 : layerItem.layerOpacity
                                                // Com máscara, o SceneMaskEffect desenha este conteúdo.
                                                visible: photoMask.status !== Loader.Ready
                                                Image {
                                                    id: layerImage
                                                    objectName: "sceneLayerImage"
                                                    // Mesmo recorte exato do renderer comum (SceneEsdeView):
                                                    // `cover` cobre o slot e o ponto focal desloca a sobra.
                                                    readonly property bool coverMode: layerItem.modelData.recipe.fit !== "contain"
                                                    readonly property real coverScale: implicitWidth > 0 && implicitHeight > 0
                                                        ? Math.max(layerItem.width / implicitWidth, layerItem.height / implicitHeight) : 1
                                                    width: coverMode && implicitWidth > 0 ? implicitWidth * coverScale : layerItem.width
                                                    height: coverMode && implicitHeight > 0 ? implicitHeight * coverScale : layerItem.height
                                                    x: coverMode ? (layerItem.width - width) * layerItem.modelData.recipe.focalX : 0
                                                    y: coverMode ? (layerItem.height - height) * layerItem.modelData.recipe.focalY : 0
                                                    visible: layerItem.modelData.kind === "image"
                                                        && (layerEffect.status !== Loader.Ready || layerEffect.item === null)
                                                    source: {
                                                        if (layerItem.modelData.kind !== "image")
                                                            return ""
                                                        const field = layerItem.modelData.content?.field
                                                        const player = (editor.contentControls.minecraftAvatarFields || [])
                                                            .indexOf(field)
                                                        if (player >= 0)
                                                            return editor.minecraftPreviewPlayers[player]?.avatar || ""
                                                        return editor.masterUrl(layerItem.modelData.mediaId)
                                                    }
                                                    // Recorte não destrutivo em coordenadas do master.
                                                    sourceClipRect: editor.cropRect(layerItem.modelData)
                                                    fillMode: coverMode ? Image.Stretch : Image.PreserveAspectFit
                                                    layer.enabled: layerEffect.status === Loader.Ready
                                                }
                                                Loader {
                                                    id: layerEffect
                                                    objectName: "sceneLayerEffect"
                                                    x: layerImage.x; y: layerImage.y
                                                    width: layerImage.width; height: layerImage.height
                                                    readonly property var effects: editor.snapshot && editor.snapshot.layerEffects
                                                        ? editor.snapshot.layerEffects[layerItem.modelData.id] || [] : []
                                                    active: editor.recipeEffectsAvailable
                                                        && layerItem.modelData.kind === "image" && effects.length > 0
                                                    source: active ? "MediaMultiEffectRenderer.qml" : ""
                                                    onLoaded: {
                                                        item.sourceItem = layerImage
                                                        item.effects = Qt.binding(function() { return layerEffect.effects })
                                                    }
                                                }
                                            }
                                            Loader {
                                                id: photoMask
                                                objectName: "sceneLayerMask"
                                                anchors.fill: parent
                                                opacity: layerItem.layerOpacity
                                                readonly property var mask: layerItem.modelData.kind === "image" && layerItem.modelData.recipe
                                                    ? layerItem.modelData.recipe.mask : undefined
                                                active: !!mask && mask.shape !== "none" && editor.recipeEffectsAvailable
                                                source: active ? "SceneMaskEffect.qml" : ""
                                                onLoaded: {
                                                    item.source = photoContent
                                                    item.shape = Qt.binding(function() { return photoMask.mask ? photoMask.mask.shape : "none" })
                                                    item.radius = Qt.binding(function() { return photoMask.mask ? photoMask.mask.radius : 0 })
                                                }
                                            }
                                            Rectangle {
                                                objectName: "sceneLayerRecipeFallback"
                                                visible: layerItem.modelData.kind === "image" && !editor.recipeEffectsAvailable
                                                    && layerEffect.effects.length > 0
                                                anchors.left: parent.left
                                                anchors.top: parent.top
                                                anchors.margins: 4
                                                radius: 4
                                                color: "#cc0b1620"
                                                border.color: editor.warningColor
                                                implicitWidth: fallbackLabel.implicitWidth + 10
                                                implicitHeight: fallbackLabel.implicitHeight + 4
                                                Label {
                                                    id: fallbackLabel
                                                    anchors.centerIn: parent
                                                    text: qsTr("Tratamento não desenhado")
                                                    color: editor.warningColor
                                                    font.pixelSize: 11
                                                }
                                            }
                                            Rectangle {
                                                anchors.fill: parent
                                                visible: layerItem.modelData.kind === "image"
                                                    && editor.mediaStatus[layerItem.modelData.mediaId] !== "available"
                                                color: "#33ff6b73"
                                                border.color: editor.errorColor
                                                Text {
                                                    anchors.centerIn: parent
                                                    width: parent.width - 8
                                                    horizontalAlignment: Text.AlignHCenter
                                                    wrapMode: Text.WordWrap
                                                    color: editor.textColor
                                                    text: qsTr("Foto indisponível — reconecte ou remova")
                                                }
                                            }
                                            Rectangle {
                                                anchors.fill: parent
                                                visible: !!layerItem.modelData.playback
                                                    && (!!layerItem.modelData.mediaId || layerItem.selected)
                                                opacity: layerItem.layerOpacity
                                                color: layerItem.modelData.mediaId ? editor.raisedColor : "transparent"
                                                border.color: !layerItem.modelData.mediaId
                                                    || editor.mediaStatus[layerItem.modelData.mediaId] === "available"
                                                    ? editor.accentColor : editor.errorColor
                                                Label {
                                                    anchors.centerIn: parent
                                                    width: Math.max(0, parent.width - 12)
                                                    elide: Text.ElideRight
                                                    horizontalAlignment: Text.AlignHCenter
                                                    textFormat: Text.PlainText
                                                    text: !layerItem.modelData.mediaId ? qsTr("Vídeo da biblioteca")
                                                        : (layerItem.modelData.kind === "audio" ? qsTr("Áudio · %1") : qsTr("Vídeo · %1"))
                                                            .arg(layerItem.modelData.name)
                                                    color: editor.textColor
                                                }
                                            }
                                            SceneWheelView {
                                                objectName: "sceneLayerWheel"
                                                anchors.fill: parent
                                                opacity: layerItem.layerOpacity
                                                visible: layerItem.modelData.kind === "wheel"
                                                wheel: layerItem.modelData.kind === "wheel"
                                                    ? (editor.compiledWheels[layerItem.modelData.id] || ({})) : ({})
                                                selected: editor.wheelPreviewIndex(layerItem.modelData.id)
                                                reducedMotion: editor.reducedMotion
                                            }
                                            ProgressBar {
                                                anchors.fill: parent
                                                visible: layerItem.modelData.progressBar === true
                                                value: 0.55
                                                palette.highlight: layerItem.style.color || editor.accentColor
                                            }
                                            Text {
                                                objectName: "sceneLayerText"
                                                anchors.fill: parent
                                                opacity: layerItem.layerOpacity
                                                visible: layerItem.modelData.kind === "text" && !layerItem.modelData.progressBar
                                                textFormat: Text.PlainText
                                                text: editor.exampleText(layerItem.modelData)
                                                color: layerItem.style.color || editor.textColor
                                                font.pixelSize: Math.max(4, (layerItem.style.fontSize || 0.06)
                                                    * stage.height * editor.fontScaleOf(layerItem.modelData))
                                                readonly property bool externalFontReady: canvasFont.ready
                                                SceneFont {
                                                    id: canvasFont
                                                    masterSource: layerItem.style.fontId ? editor.masterUrl(layerItem.style.fontId) : ""
                                                    fallbackBold: layerItem.style.weight !== "regular"
                                                    fallbackFamily: layerItem.style.family === "serif" ? "serif"
                                                        : layerItem.style.family === "mono" ? "monospace" : "sans-serif"
                                                }
                                                font.family: canvasFont.resolvedFamily
                                                font.styleName: canvasFont.resolvedStyle
                                                font.weight: canvasFont.resolvedWeight
                                                horizontalAlignment: layerItem.style.align === "center" ? Text.AlignHCenter
                                                    : (layerItem.style.align === "right" ? Text.AlignRight : Text.AlignLeft)
                                                verticalAlignment: Text.AlignVCenter
                                                wrapMode: Text.WordWrap
                                                elide: Text.ElideRight
                                                clip: true
                                                leftPadding: layerItem.modelData.content?.action ? 8 : 0
                                                rightPadding: leftPadding
                                                Rectangle {
                                                    anchors.fill: parent
                                                    z: -1
                                                    visible: !!layerItem.modelData.content?.action
                                                    color: editor.raisedColor
                                                    border.color: editor.accentColor
                                                    radius: 4
                                                }
                                            }
                                            Rectangle {
                                                anchors.fill: parent
                                                color: "transparent"
                                                border.width: layerItem.selected ? 2 : 0
                                                border.color: editor.accentColor
                                            }
                                            Rectangle {
                                                visible: layerItem.selected && editor.selection.length === 1
                                                anchors.top: parent.bottom
                                                anchors.topMargin: 8
                                                anchors.horizontalCenter: parent.horizontalCenter
                                                radius: 4
                                                color: "#cc0b1620"
                                                implicitWidth: sizeLabel.implicitWidth + 10
                                                implicitHeight: sizeLabel.implicitHeight + 4
                                                Label {
                                                    id: sizeLabel
                                                    anchors.centerIn: parent
                                                    color: editor.textColor
                                                    font.pixelSize: 11
                                                    text: qsTr("%1 × %2")
                                                        .arg(Math.round(layerItem.width / stage.width * editor.referenceWidth))
                                                        .arg(Math.round(layerItem.height / stage.height * editor.referenceHeight))
                                                }
                                            }
                                            MouseArea {
                                                id: body
                                                anchors.fill: parent
                                                enabled: !layerItem.modelData.locked
                                                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                                property point pressAt
                                                property bool moved: false
                                                property bool canMove: true
                                                onPressed: function(mouse) {
                                                    canvasFocus.forceActiveFocus()
                                                    pressAt = mapToItem(stage, mouse.x, mouse.y)
                                                    moved = false
                                                    const id = layerItem.modelData.id
                                                    const group = editor.canvasGroup(id)
                                                    editor.draggedLayerIds = layerItem.selected ? editor.selection
                                                        : group ? editor.hierarchy.members[group.id] : [id]
                                                    canMove = !editor.layers.some(layer =>
                                                        layer.locked && editor.draggedLayerIds.includes(layer.id))
                                                }
                                                onPositionChanged: function(mouse) {
                                                    if (!pressed) return
                                                    const now = mapToItem(stage, mouse.x, mouse.y)
                                                    moved = true
                                                    if (canMove)
                                                        editor.dragOffset = Qt.point(now.x - pressAt.x, now.y - pressAt.y)
                                                }
                                                onReleased: function(mouse) {
                                                    const ids = editor.draggedLayerIds
                                                    const now = mapToItem(stage, mouse.x, mouse.y)
                                                    editor.draggedLayerIds = []
                                                    editor.dragOffset = Qt.point(0, 0)
                                                    if (!moved) {
                                                        editor.selectOnCanvas(layerItem.modelData.id,
                                                            (mouse.modifiers & Qt.ShiftModifier) !== 0)
                                                        return
                                                    }
                                                    editor.moveLayers(ids, (now.x - pressAt.x) / stage.width,
                                                        (now.y - pressAt.y) / stage.height, editor.snapEnabled)
                                                }
                                                onCanceled: {
                                                    editor.draggedLayerIds = []
                                                    editor.dragOffset = Qt.point(0, 0)
                                                }
                                            }
                                            Repeater {
                                                model: layerItem.selected && editor.selection.length === 1
                                                    && !editor.selectedGroup && !layerItem.modelData.locked
                                                    ? ["nw", "n", "ne", "e", "se", "s", "sw", "w"] : []
                                                delegate: Rectangle {
                                                    id: handle
                                                    required property string modelData
                                                    objectName: "sceneHandle-" + modelData
                                                    width: 12; height: 12; radius: 2
                                                    color: editor.accentColor
                                                    border.color: "#04141c"
                                                    x: (modelData.indexOf("w") >= 0 ? 0 : (modelData.indexOf("e") >= 0 ? layerItem.width : layerItem.width / 2)) - 6
                                                    y: (modelData.indexOf("n") >= 0 ? 0 : (modelData.indexOf("s") >= 0 ? layerItem.height : layerItem.height / 2)) - 6
                                                    Accessible.name: qsTr("Alça %1").arg(modelData)
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        anchors.margins: -6
                                                        cursorShape: handle.modelData === "n" || handle.modelData === "s" ? Qt.SizeVerCursor
                                                            : (handle.modelData === "e" || handle.modelData === "w" ? Qt.SizeHorCursor
                                                            : (handle.modelData === "nw" || handle.modelData === "se" ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor))
                                                        // Retorno durante o gesto: a camada acompanha a alça.
                                                        onPositionChanged: function(mouse) {
                                                            if (!pressed) return
                                                            let p = mapToItem(stage, mouse.x, mouse.y)
                                                            const m = layerItem.geometry
                                                            let left = m.x * stage.width, top = m.y * stage.height
                                                            let right = left + m.w * stage.width, bottom = top + m.h * stage.height
                                                            const cx = (left + right) / 2, cy = (top + bottom) / 2
                                                            if (layerItem.transformed) {
                                                                const local = SceneTransform.inverseVector(layerItem.basis, p.x - cx, p.y - cy)
                                                                p = Qt.point(cx + local.x, cy + local.y)
                                                            }
                                                            if (handle.modelData.indexOf("w") >= 0) left = Math.min(p.x, right - 4)
                                                            if (handle.modelData.indexOf("e") >= 0) right = Math.max(p.x, left + 4)
                                                            if (handle.modelData.indexOf("n") >= 0) top = Math.min(p.y, bottom - 4)
                                                            if (handle.modelData.indexOf("s") >= 0) bottom = Math.max(p.y, top + 4)
                                                            if (handle.modelData.length === 2 && (mouse.modifiers & Qt.ShiftModifier) === 0) {
                                                                const ratio = m.w * stage.width / (m.h * stage.height)
                                                                const h = (right - left) / ratio
                                                                if (handle.modelData.indexOf("n") >= 0) top = bottom - h
                                                                else bottom = top + h
                                                            }
                                                            const w = right - left, h = bottom - top
                                                            const shift = SceneTransform.mappedVector(layerItem.basis,
                                                                (left + right) / 2 - cx, (top + bottom) / 2 - cy)
                                                            layerItem.localResizePreview = {
                                                                x: (cx + shift.x - w / 2) / stage.width,
                                                                y: (cy + shift.y - h / 2) / stage.height,
                                                                w: w / stage.width, h: h / stage.height
                                                            }
                                                        }
                                                        onReleased: function(mouse) {
                                                            const p = mapToItem(stage, mouse.x, mouse.y)
                                                            const preview = layerItem.localResizePreview
                                                            layerItem.localResizePreview = null
                                                            if (!preview) return
                                                            if (editor.variantMode || layerItem.transformed) {
                                                                editor.edit("set-geometry", {layerId: layerItem.modelData.id, aspect: editor.previewAspect,
                                                                    x: preview.x, y: preview.y, w: preview.w, h: preview.h})
                                                                return
                                                            }
                                                            editor.edit("resize", {
                                                                layerId: layerItem.modelData.id, handle: handle.modelData,
                                                                x: p.x / stage.width, y: p.y / stage.height,
                                                                keepAspect: handle.modelData.length === 2
                                                                    ? (mouse.modifiers & Qt.ShiftModifier) === 0 : false
                                                            })
                                                        }
                                                        onCanceled: layerItem.localResizePreview = null
                                                    }
                                                }
                                            }
                                        }
                                    }

                                    Rectangle {
                                        id: groupOutline
                                        objectName: "sceneGroupBounds"
                                        readonly property var rect: editor.groupResizePreview || editor.groupBounds
                                        readonly property bool dragging: editor.draggedLayerIds.length === editor.selection.length
                                            && editor.draggedLayerIds.every(id => editor.selection.includes(id))
                                        visible: !!editor.selectedGroup && !!rect
                                        x: (rect?.x || 0) * stage.width + (dragging ? editor.dragOffset.x : 0)
                                        y: (rect?.y || 0) * stage.height + (dragging ? editor.dragOffset.y : 0)
                                        width: (rect?.w || 0) * stage.width
                                        height: (rect?.h || 0) * stage.height
                                        color: "transparent"
                                        border.width: 1
                                        border.color: editor.accentColor
                                        z: 1001
                                        Repeater {
                                            model: groupOutline.visible && editor.canTransformGroup
                                                ? ["nw", "n", "ne", "w", "e", "sw", "s", "se"] : []
                                            delegate: Rectangle {
                                                id: groupHandle
                                                required property string modelData
                                                objectName: "sceneGroupHandle-" + modelData
                                                width: 12; height: 12; radius: 2
                                                color: editor.accentColor
                                                border.color: editor.surfaceColor
                                                x: (modelData.includes("w") ? 0 : modelData.includes("e")
                                                    ? groupOutline.width : groupOutline.width / 2) - width / 2
                                                y: (modelData.includes("n") ? 0 : modelData.includes("s")
                                                    ? groupOutline.height : groupOutline.height / 2) - height / 2
                                                Accessible.name: qsTr("Alça %1 do grupo").arg(modelData)
                                                MouseArea {
                                                    anchors.fill: parent
                                                    anchors.margins: -6
                                                    preventStealing: true
                                                    cursorShape: groupHandle.modelData.length === 1
                                                        ? (groupHandle.modelData === "e" || groupHandle.modelData === "w"
                                                            ? Qt.SizeHorCursor : Qt.SizeVerCursor)
                                                        : (groupHandle.modelData === "ne" || groupHandle.modelData === "sw"
                                                            ? Qt.SizeBDiagCursor : Qt.SizeFDiagCursor)
                                                    property point pressAt
                                                    onPressed: mouse => {
                                                        canvasFocus.forceActiveFocus()
                                                        pressAt = mapToItem(stage, mouse.x, mouse.y)
                                                    }
                                                    onPositionChanged: mouse => {
                                                        if (!pressed) return
                                                        const point = mapToItem(stage, mouse.x, mouse.y)
                                                        editor.groupResizePreview = editor.resizedGroup(editor.groupBounds,
                                                            groupHandle.modelData, (point.x - pressAt.x) / stage.width,
                                                            (point.y - pressAt.y) / stage.height,
                                                            editor.keepGroupAspect !== !!(mouse.modifiers & Qt.ShiftModifier))
                                                    }
                                                    onReleased: {
                                                        const geometry = editor.groupResizePreview
                                                        editor.groupResizePreview = null
                                                        if (geometry && editor.selectedGroup)
                                                            editor.edit("set-group-geometry", {groupId: editor.selectedGroup.id,
                                                                aspect: editor.previewAspect, geometry: geometry})
                                                    }
                                                    onCanceled: editor.groupResizePreview = null
                                                }
                                            }
                                        }
                                    }

                                    Rectangle {
                                        id: rotationHandle
                                        objectName: "sceneRotateHandle"
                                        readonly property var frame: editor.transformFrame
                                        readonly property real centerX: frame ? (frame.x + frame.w / 2) * stage.width : 0
                                        readonly property real centerY: frame ? (frame.y + frame.h / 2) * stage.height : 0
                                        visible: !!frame && (editor.selectedGroup ? editor.canTransformGroup : editor.canTransformLayer)
                                        x: Math.max(0, Math.min(stage.width - width, centerX - width / 2))
                                        y: frame ? (frame.y * stage.height >= 36
                                            ? frame.y * stage.height - 34
                                            : Math.min(stage.height - height, (frame.y + frame.h) * stage.height + 10)) : 0
                                        z: 999
                                        width: 24
                                        height: 24
                                        radius: 12
                                        color: editor.accentColor
                                        border.color: "#04141c"
                                        Accessible.name: qsTr("Alça de rotação")
                                        Canvas {
                                            anchors.centerIn: parent
                                            width: 16
                                            height: 16
                                            Accessible.ignored: true
                                            onPaint: {
                                                const ctx = getContext("2d")
                                                ctx.reset()
                                                ctx.strokeStyle = "#04141c"
                                                ctx.lineWidth = 1.6
                                                ctx.beginPath()
                                                ctx.arc(8, 8, 5.5, 0.2, 1.85 * Math.PI)
                                                ctx.moveTo(9, 6)
                                                ctx.lineTo(13, 6)
                                                ctx.lineTo(13, 2)
                                                ctx.stroke()
                                            }
                                        }
                                        ToolTip.visible: rotationMouse.containsMouse && !rotationMouse.pressed
                                        ToolTip.text: qsTr("Arraste para girar. Shift encaixa em passos de 15°.")
                                        MouseArea {
                                            id: rotationMouse
                                            anchors.fill: parent
                                            anchors.margins: -4
                                            hoverEnabled: true
                                            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                            property real startAngle: 0
                                            function angleAt(mouse) {
                                                const p = mapToItem(stage, mouse.x, mouse.y)
                                                return Math.atan2(p.y - rotationHandle.centerY, p.x - rotationHandle.centerX) * 180 / Math.PI
                                            }
                                            onPressed: mouse => { startAngle = angleAt(mouse) }
                                            onPositionChanged: mouse => {
                                                if (!pressed) return
                                                const delta = (angleAt(mouse) - startAngle + 540) % 360 - 180
                                                editor.rotationPreview = mouse.modifiers & Qt.ShiftModifier
                                                    ? Math.round(delta / 15) * 15 : delta
                                            }
                                            onCanceled: editor.rotationPreview = 0
                                            onReleased: {
                                                const degrees = editor.rotationPreview
                                                editor.rotationPreview = 0
                                                if (Math.abs(degrees) >= 0.1) editor.transformSelected("rotate", degrees)
                                            }
                                        }
                                    }

                                    Repeater {
                                        model: editor.guides
                                        delegate: Rectangle {
                                            required property var modelData
                                            color: editor.accentColor
                                            opacity: 0.8
                                            x: modelData.axis === "vertical" ? modelData.at * stage.width : 0
                                            y: modelData.axis === "horizontal" ? modelData.at * stage.height : 0
                                            width: modelData.axis === "vertical" ? 1 : stage.width
                                            height: modelData.axis === "horizontal" ? 1 : stage.height
                                            z: 1000
                                        }
                                    }

                                    Label {
                                        anchors.centerIn: parent
                                        visible: editor.layers.length === 0 && !!editor.snapshot
                                        width: parent.width * 0.7
                                        horizontalAlignment: Text.AlignHCenter
                                        wrapMode: Text.WordWrap
                                        color: editor.mutedColor
                                        text: qsTr("Cena vazia. Arraste uma foto da biblioteca ou um arquivo do gerenciador para começar, ou use T para adicionar texto.")
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.margins: 8
                            Label {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                color: editor.mutedColor
                                font.pixelSize: Math.round(12 * editor.visualScale)
                                text: qsTr("Arraste para mover · alças redimensionam (Shift livra a proporção) · setas ajustam 1 px")
                            }
                            Label {
                                objectName: "sceneScaleLabel"
                                color: editor.mutedColor
                                font.pixelSize: Math.round(12 * editor.visualScale)
                                text: qsTr("%1% · %2").arg(Math.round(area.stageWidth / editor.referenceWidth * 100))
                                    .arg(editor.zoom > 0 ? qsTr("zoom") : qsTr("escala da janela"))
                            }
                        }
                    }
                }

                // Cenas do projeto.
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: scenesColumn.implicitHeight + 20
                    radius: 10
                    color: editor.surfaceColor
                    border.color: editor.borderColor
                    ColumnLayout {
                        id: scenesColumn
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 6
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: qsTr("Cenas"); color: editor.textColor; font.bold: true; Layout.fillWidth: true }
                            Button {
                                objectName: "sceneCanvasIndex"
                                text: qsTr("Mostrar índice")
                                checkable: true
                                checked: editor.showIndexOnCanvas
                                visible: editor.layers.some(layer => !!layer.indexOverlay)
                                onToggled: editor.showIndexOnCanvas = checked
                            }
                            Button {
                                objectName: "scenePreviewCollection"
                                text: qsTr("Prévia da coleção")
                                visible: !!editor.currentScene?.collection
                                enabled: !editor.busy
                                onClicked: editor.openPlaybackPreview(true)
                            }
                            Button {
                                objectName: "sceneCollectionSettings"
                                Layout.preferredWidth: 96
                                text: qsTr("Coleção…")
                                enabled: !!editor.currentScene && !editor.busy
                                onClicked: {
                                    collectionName.text = editor.currentScene.collection || ""
                                    collectionDialog.open()
                                }
                            }
                            Button {
                                objectName: "sceneRemoveScene"
                                text: qsTr("Remover cena")
                                enabled: !!editor.documentData && editor.documentData.scenes.length > 1
                                onClicked: editor.edit("remove-scene", {sceneId: editor.currentScene.id},
                                                       qsTr("Cena removida. Desfazer está disponível."))
                            }
                            Button {
                                objectName: "sceneAddScene"
                                text: qsTr("+ Nova cena")
                                enabled: !!editor.snapshot
                                onClicked: editor.edit("add-scene", {name: qsTr("Nova cena")})
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            ListView {
                                objectName: "sceneScenePicker"
                                Layout.fillWidth: true
                                implicitHeight: 56
                                orientation: ListView.Horizontal
                                spacing: 6
                                clip: true
                                model: editor.documentData ? editor.documentData.scenes : []
                                delegate: Button {
                                    required property var modelData
                                    required property int index
                                    objectName: "sceneTab-" + modelData.id
                                    height: 52
                                    width: 150
                                    highlighted: !!editor.snapshot && modelData.id === editor.snapshot.sceneId
                                    Accessible.name: qsTr("Cena %1: %2").arg(index + 1).arg(modelData.name)
                                    ToolTip.visible: hovered && !!modelData.collection
                                    ToolTip.text: modelData.collection || ""
                                    onClicked: editor.edit("open-scene", {sceneId: modelData.id})
                                    contentItem: RowLayout {
                                        spacing: 6
                                        Rectangle {
                                            Layout.preferredWidth: 48
                                            Layout.preferredHeight: 27
                                            color: "#0b1620"
                                            radius: 3
                                            Image {
                                                anchors.fill: parent
                                                source: editor.sceneThumbnail(modelData)
                                                fillMode: Image.PreserveAspectCrop
                                                sourceSize.width: 96
                                                asynchronous: true
                                            }
                                        }
                                        ColumnLayout {
                                            Layout.minimumWidth: 0
                                            spacing: 0
                                            Layout.fillWidth: true
                                            Label { text: String(index + 1).padStart(2, "0"); color: editor.mutedColor; font.pixelSize: 11 }
                                            Label { text: modelData.collection || modelData.name; color: editor.textColor; elide: Text.ElideRight; Layout.fillWidth: true }
                                        }
                                    }
                                }
                            }
                            Rectangle {
                                id: mini
                                objectName: "sceneMiniPanel"
                                visible: miniToggle.checked
                                Layout.preferredWidth: Math.min(210, editor.canvasPanelWidth * 0.28)
                                Layout.preferredHeight: Math.min(210, editor.canvasPanelWidth * 0.28) / editor.previewRatio
                                clip: true
                                radius: 6
                                color: editor.surfaceColor
                                border.color: editor.accentColor
                                border.width: 2
                                Loader {
                                    anchors.centerIn: parent
                                    width: parent.width - 8
                                    height: width / editor.previewRatio
                                    active: mini.visible && !!editor.miniView && !playbackPreviewDialog.visible
                                    sourceComponent: SceneEsdeView {
                                        objectName: "sceneMiniRenderer"
                                        viewData: editor.miniView
                                        runtimeModel: ({
                                            minecraftPlayers: editor.minecraftPreviewPlayers,
                                            items: [{id: "studio-preview-1"}, {id: "studio-preview-2"}],
                                            selectedIndex: 0
                                        })
                                        interactive: false
                                        mediaPlaybackEnabled: visible
                                        mediaMuted: true
                                        reducedMotion: editor.reducedMotion
                                    }
                                }
                                Label {
                                    anchors.centerIn: parent
                                    visible: !editor.miniView || playbackPreviewDialog.visible
                                    color: editor.textColor
                                    text: playbackPreviewDialog.visible ? qsTr("Prévia ampliada")
                                        : editor.miniError || qsTr("Preparando…")
                                }
                                AbstractButton {
                                    objectName: "sceneMiniExpand"
                                    anchors.fill: parent
                                    Accessible.name: editor.miniError || qsTr("Ampliar miniprévia")
                                    background: Rectangle {
                                        color: "transparent"
                                        border.color: parent.visualFocus ? editor.textColor : "transparent"
                                        border.width: 2
                                    }
                                    onClicked: editor.miniError ? editor.scheduleMini() : editor.openPlaybackPreview(false)
                                }
                            }
                        }
                    }
                }
            }

            // Propriedades: geometria com unidades, alinhamento, tratamento, tipografia e camadas.
            Rectangle {
                Layout.preferredWidth: editor.inspectorPanelWidth
                Layout.maximumWidth: editor.inspectorPanelWidth
                Layout.minimumWidth: editor.inspectorPanelWidth
                clip: true
                Layout.fillHeight: true
                radius: 10
                color: editor.surfaceColor
                border.color: editor.borderColor

                ScrollView {
                    id: inspectorScroll

                    // Reavalie o foco atual após o layout, inclusive ao reduzir a janela.
                    function revealFocus() {
                        if (activeFocus && visible)
                            editor.revealInspector(Window.window?.activeFocusItem)
                    }
                    onActiveFocusChanged: if (activeFocus) Qt.callLater(revealFocus)
                    onContentHeightChanged: Qt.callLater(revealFocus)
                    onHeightChanged: Qt.callLater(revealFocus)
                    onWidthChanged: Qt.callLater(revealFocus)
                    Connections {
                        target: inspectorScroll.Window.window
                        function onActiveFocusItemChanged() {
                            Qt.callLater(inspectorScroll.revealFocus)
                        }
                    }
                    objectName: "sceneInspectorScroll"
                    anchors.fill: parent
                    anchors.margins: 10
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: inspectorScroll.availableWidth
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                Layout.minimumWidth: 0
                                spacing: 0
                                Layout.fillWidth: true
                                Label { text: qsTr("SELEÇÃO"); color: editor.mutedColor; font.pixelSize: Math.round(11 * editor.visualScale); font.bold: true; font.letterSpacing: 1.2 }
                                Label { text: qsTr("Propriedades"); color: editor.textColor; font.bold: true; font.pixelSize: Math.round(17 * editor.visualScale) }
                            }
                            Label {
                                objectName: "sceneSelectionCount"
                                text: editor.selection.length === 1 ? qsTr("1 item") : qsTr("%1 itens").arg(editor.selection.length)
                                color: editor.mutedColor
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: editor.selection.length === 0
                            wrapMode: Text.WordWrap
                            color: editor.mutedColor
                            text: qsTr("Nada selecionado. Clique numa camada; Shift+clique adiciona à seleção.")
                        }
                        CheckBox {
                            objectName: "sceneLayerIndexOverlay"
                            text: qsTr("Mostrar durante o salto de letra")
                            visible: ["text", "image"].includes(editor.selectedLayer?.kind)
                            checked: !!editor.selectedLayer?.indexOverlay
                            enabled: !editor.busy && !editor.selectedLayer?.locked
                            onToggled: editor.edit("set-flag", {
                                layerId: editor.selectedLayer.id, flag: "indexOverlay", value: checked
                            })
                        }
                        Label {
                            Layout.fillWidth: true
                            visible: editor.selection.length > 1 && !editor.selectedGroup
                            wrapMode: Text.WordWrap
                            color: editor.mutedColor
                            text: qsTr("%1 camadas na seleção. Arraste uma delas para mover o grupo.").arg(editor.selection.length)
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            visible: !!editor.selectedGroup
                            spacing: 4
                            SyncedField {
                                objectName: "sceneGroupName"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                modelText: editor.selectedGroup?.name || ""
                                Accessible.name: qsTr("Nome do grupo")
                                onEditingFinished: {
                                    const group = editor.selectedGroup
                                    if (group && text.trim() && text.trim() !== group.name)
                                        editor.edit("rename-group", {groupId: group.id, name: text.trim()})
                                }
                            }
                            Button {
                                objectName: "sceneUngroup"
                                text: qsTr("Desagrupar")
                                enabled: !editor.busy
                                onClicked: editor.edit("ungroup", {groupId: editor.selectedGroup.id})
                            }
                        }
                        ColumnLayout {
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            visible: !!editor.selectedGroup && !!editor.groupBounds
                            spacing: 4
                            Label { text: qsTr("Geometria do grupo"); color: editor.textColor; font.bold: true }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: 2
                                Repeater {
                                    model: [["x", qsTr("X"), false], ["y", qsTr("Y"), true],
                                            ["w", qsTr("Largura"), false], ["h", qsTr("Altura"), true]]
                                    delegate: ColumnLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        spacing: 0
                                        Label { text: modelData[1]; color: editor.mutedColor; font.pixelSize: 12 }
                                        SyncedField {
                                            objectName: "sceneGroupGeometry-" + modelData[0]
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: 40
                                            Layout.minimumWidth: 0
                                            enabled: editor.canTransformGroup
                                            modelText: editor.groupBounds ? String(editor.px(
                                                (editor.groupResizePreview || editor.groupBounds)[modelData[0]], modelData[2])) : ""
                                            validator: IntValidator { bottom: -4000; top: 8000 }
                                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                                            rightPadding: 26
                                            Accessible.name: qsTr("%1 do grupo em pixels de referência").arg(modelData[1])
                                            onEditingFinished: if (text !== modelText) editor.setGroupField(modelData[0], text)
                                            Label { anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter; text: "px"; color: editor.mutedColor; font.pixelSize: 11 }
                                        }
                                    }
                                }
                            }
                            CheckBox {
                                objectName: "sceneGroupKeepAspect"
                                text: qsTr("Manter proporção do grupo")
                                enabled: editor.canTransformGroup
                                checked: editor.keepGroupAspect
                                onToggled: editor.keepGroupAspect = checked
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                SpinBox {
                                    id: groupDegrees
                                    objectName: "sceneGroupDegrees"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    from: -180
                                    to: 180
                                    value: 90
                                    stepSize: 15
                                    editable: true
                                    enabled: editor.canTransformGroup
                                    Accessible.name: qsTr("Ângulo de rotação em graus")
                                }
                                Button {
                                    objectName: "sceneRotateGroup"
                                    text: qsTr("Girar (°)")
                                    enabled: editor.canTransformGroup && groupDegrees.value !== 0
                                    onClicked: editor.edit("rotate-group", {groupId: editor.selectedGroup.id,
                                        aspect: editor.previewAspect, degrees: groupDegrees.value})
                                }
                            }
                        }
                        Button {
                            objectName: "sceneGroupSelection"
                            Layout.fillWidth: true
                            visible: editor.canGroupSelection
                            enabled: !editor.busy
                            text: qsTr("Agrupar camadas")
                            onClicked: editor.edit("group-layers", {layerIds: editor.selection,
                                name: qsTr("Grupo %1").arg(editor.groups.length + 1)})
                        }
                        Button {
                            objectName: "sceneRestoreSelectedMedia"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.minimumHeight: editor.minimumInteractiveTarget
                            visible: editor.mediaIssue(editor.selectedLayer?.mediaId || "") !== ""
                            enabled: !editor.busy
                            text: qsTr("Restaurar original…")
                            onClicked: editor.openMediaRecovery(editor.selectedLayer.mediaId)
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            visible: !!editor.selectedGroup || editor.canTransformLayer
                            enabled: !editor.busy && (editor.selectedGroup ? editor.canTransformGroup : editor.canTransformLayer)
                            Repeater {
                                model: [["rotate", qsTr("Girar 90°"), "sceneRotateLayer"],
                                        ["flip-horizontal", qsTr("Espelhar horizontalmente"), "sceneFlipHorizontal"],
                                        ["flip-vertical", qsTr("Espelhar verticalmente"), "sceneFlipVertical"]]
                                delegate: SceneTool {
                                    symbol: modelData[0]
                                    required property var modelData
                                    objectName: modelData[2]
                                    visible: modelData[0] !== "rotate" || !editor.selectedGroup
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: editor.minimumInteractiveTarget
                                    text: modelData[1]
                                    onClicked: editor.transformSelected(modelData[0], 90)
                                }
                            }
                        }

                        // Geometria
                        ColumnLayout {
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            visible: editor.selectedLayer !== null
                            spacing: 4
                            SyncedField {
                                objectName: "sceneLayerName"
                                // Cresce até a coluna, nunca além: a largura implícita do TextField
                                // empurrava o inspetor para fora da janela em 1024 px (gate canônico).
                                Layout.preferredWidth: 40
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                modelText: editor.selectedLayer ? editor.selectedLayer.name : ""
                                font.bold: true
                                Accessible.name: qsTr("Nome da camada")
                                onEditingFinished: if (editor.selectedLayer && text.trim() !== "" && text !== editor.selectedLayer.name)
                                    editor.edit("rename-layer", {layerId: editor.selectedLayer.id, name: text})
                            }
                            GridLayout {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                columns: 2
                                columnSpacing: 6
                                rowSpacing: 2
                                Repeater {
                                    model: [["x", qsTr("X"), false], ["y", qsTr("Y"), true], ["w", qsTr("Largura"), false], ["h", qsTr("Altura"), true]]
                                    delegate: ColumnLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 0
                                        Label { text: modelData[1]; color: editor.mutedColor; font.pixelSize: 12 }
                                        SyncedField {
                                            objectName: "sceneGeometry-" + modelData[0]
                                            // Cresce até a coluna, nunca além: a largura implícita do TextField
                                            // empurrava o inspetor para fora da janela em 1024 px (gate canônico).
                                            Layout.preferredWidth: 40
                                            Layout.minimumWidth: 0
                                            Layout.fillWidth: true
                                            enabled: editor.selectedLayer !== null && !editor.selectedLayer.locked
                                            modelText: editor.selectedLayer ? String(editor.px(editor.geometryOf(editor.selectedLayer)[modelData[0]], modelData[2])) : ""
                                            validator: IntValidator { bottom: -4000; top: 8000 }
                                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                                            rightPadding: 28
                                            Accessible.name: qsTr("%1 em pixels de referência").arg(modelData[1])
                                            onEditingFinished: if (text !== modelText) editor.setGeometryField(modelData[0], text)
                                            Label { anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "px"; color: editor.mutedColor; font.pixelSize: 11 }
                                        }
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: editor.variantMode
                                Label {
                                    objectName: "sceneVariantState"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    wrapMode: Text.WordWrap
                                    color: editor.hasVariant(editor.selectedLayer) ? editor.accentColor : editor.mutedColor
                                    font.pixelSize: 12
                                    text: editor.hasVariant(editor.selectedLayer)
                                        ? qsTr("Variante %1 própria desta camada").arg(editor.previewAspect)
                                        : editor.selectedLayer?.anchor
                                            ? qsTr("Posição pela âncora. Editar cria uma variante.")
                                            : qsTr("Herdando 16:9; editar cria a variante %1").arg(editor.previewAspect)
                                }
                                Button {
                                    objectName: "sceneClearVariant"
                                    text: qsTr("Remover variante")
                                    visible: editor.hasVariant(editor.selectedLayer)
                                    onClicked: editor.edit("clear-variant", {layerId: editor.selectedLayer.id, aspect: editor.previewAspect},
                                                           qsTr("A camada voltou à composição de referência."))
                                }
                            }
                            CheckBox {
                                objectName: "sceneKeepAspect"
                                text: qsTr("Manter proporção")
                                checked: editor.keepAspect
                                onToggled: editor.keepAspect = checked
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Label { text: qsTr("Opacidade"); color: editor.mutedColor }
                                SyncedField {
                                    objectName: "sceneLayerOpacity"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.preferredWidth: 60
                                    enabled: !!editor.selectedLayer && !editor.selectedLayer.locked
                                    modelText: String(Math.round((editor.selectedLayer?.opacity ?? 1) * 100))
                                    validator: IntValidator { bottom: 0; top: 100 }
                                    Accessible.name: qsTr("Opacidade da camada em porcentagem")
                                    onEditingFinished: if (acceptableInput && text !== modelText)
                                        editor.edit("set-opacity", {layerId: editor.selectedLayer.id, opacity: Number(text) / 100})
                                }
                                Label { text: "%"; color: editor.mutedColor }
                            }
                            Label {
                                visible: anchorChoice.visible
                                text: qsTr("Âncora da camada")
                                color: editor.mutedColor
                            }
                            ComboBox {
                                id: anchorChoice
                                objectName: "sceneLayerAnchor"
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.minimumWidth: 0
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                readonly property var values: Array.from(editor.authoringControls?.anchors || [])
                                visible: values.length > 0 && !!editor.selectedLayer && editor.selectedLayer.kind !== "audio"
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                model: values.map(key => editor.anchorLabel(key))
                                currentIndex: values.indexOf(editor.selectedLayer?.anchor || "proportional")
                                Accessible.name: qsTr("Âncora da camada")
                                onActiveFocusChanged: if (activeFocus) editor.revealInspector(anchorChoice)
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Mantém a forma da camada ao mudar a proporção. Uma variante manual prevalece.")
                                onActivated: index => editor.edit("set-anchor", {layerId: editor.selectedLayer.id, anchor: values[index]})
                            }
                        }

                        // Alinhar
                        ColumnLayout {
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            visible: editor.selection.length > 0
                            spacing: 4
                            Label { text: qsTr("Alinhar"); color: editor.textColor; font.bold: true }
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                wrapMode: Text.WordWrap
                                text: editor.selectionLocked ? qsTr("Desbloqueie as camadas selecionadas para ajustar a composição.")
                                    : editor.compositionCount > 1 ? qsTr("Pelos limites da seleção · %1 itens").arg(editor.compositionCount)
                                    : qsTr("Pelos limites da cena")
                                color: editor.mutedColor; font.pixelSize: 12
                            }
                            CheckBox {
                                objectName: "sceneKeepCompositionGroups"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: editor.compositionGroupIds.length > 0 && editor.selection.length > 1
                                text: qsTr("Manter grupos juntos")
                                checked: editor.keepCompositionGroups
                                onToggled: editor.keepCompositionGroups = checked
                            }
                            GridLayout {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                columns: 3
                                columnSpacing: 4
                                rowSpacing: 4
                                Repeater {
                                    model: [["left", qsTr("Esquerda")], ["hcenter", qsTr("Centro H")], ["right", qsTr("Direita")],
                                            ["top", qsTr("Topo")], ["vcenter", qsTr("Centro V")], ["bottom", qsTr("Base")]]
                                    delegate: SceneTool {
                                        symbol: "align-" + modelData[0]
                                        required property var modelData
                                        objectName: "sceneAlign-" + modelData[0]
                                        Layout.fillWidth: true
                                        text: modelData[1]
                                        enabled: editor.compositionCount > 0 && !editor.busy && !editor.selectionLocked
                                        Accessible.name: qsTr("Alinhar: %1").arg(modelData[1])
                                        onClicked: editor.edit("align", {layerIds: editor.selection, mode: modelData[0],
                                            aspect: editor.previewAspect, keepGroups: editor.keepCompositionGroups}, qsTr("Alinhamento aplicado."))
                                    }
                                }
                            }
                            Label {
                                visible: editor.compositionCount >= 3
                                text: qsTr("Espaçamento uniforme")
                                color: editor.textColor
                                font.bold: true
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                visible: editor.compositionCount >= 3
                                Repeater {
                                    model: [["x", qsTr("Horizontal")], ["y", qsTr("Vertical")]]
                                    delegate: Button {
                                        required property var modelData
                                        objectName: "sceneDistribute-" + modelData[0]
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        Layout.minimumHeight: editor.minimumInteractiveTarget
                                        text: modelData[1]
                                        Accessible.name: qsTr("Espaçamento uniforme: %1").arg(modelData[1])
                                        enabled: !editor.busy && !editor.selectionLocked
                                        onClicked: editor.edit("distribute", {layerIds: editor.selection,
                                            axis: modelData[0], aspect: editor.previewAspect, keepGroups: editor.keepCompositionGroups},
                                            qsTr("Espaçamento aplicado."))
                                    }
                                }
                            }
                            GridLayout {
                                columns: width >= 4 * editor.minimumInteractiveTarget + 12 ? 4 : 2
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                columnSpacing: 4
                                SceneTool { symbol: "edit-duplicate"; Layout.fillWidth: true; objectName: "sceneDuplicate"; text: qsTr("Duplicar"); onClicked: editor.edit("duplicate", {layerIds: editor.selection}, qsTr("Camadas duplicadas.")) }
                                SceneTool { symbol: "edit-copy"; Layout.fillWidth: true; objectName: "sceneCopy"; text: qsTr("Copiar"); onClicked: editor.edit("copy", {layerIds: editor.selection}, qsTr("%n camada(s) copiada(s).", "", editor.selection.length)) }
                                SceneTool { symbol: "edit-paste"; Layout.fillWidth: true;
                                    objectName: "scenePaste"; text: qsTr("Colar")
                                    enabled: !!editor.snapshot && editor.snapshot.clipboard > 0
                                    onClicked: editor.edit("paste", {}, qsTr("Camadas coladas."))
                                }
                                SceneTool { symbol: "edit-delete"; Layout.fillWidth: true;
                                    objectName: "sceneRemoveSelection"; text: qsTr("Remover")
                                    onClicked: editor.edit("remove-layers", {layerIds: editor.selection}, qsTr("Camadas removidas. Desfazer está disponível."))
                                }
                            }
                        }

                        // Tratamento da foto (receita declarativa, master intacto).
                        ColumnLayout {
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            Layout.preferredWidth: inspectorScroll.availableWidth
                            Layout.maximumWidth: inspectorScroll.availableWidth
                            visible: editor.selectedLayer !== null && editor.selectedLayer.kind === "image"
                            spacing: 4
                            Label { text: qsTr("Fonte da imagem"); color: editor.textColor; font.bold: true }
                            Button {
                                objectName: "sceneEditMediaBinding"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                enabled: !editor.busy && !editor.selectedLayer?.locked && !!editor.selectedLayer?.mediaId
                                text: qsTr("Editar vínculo da mídia")
                                onClicked: editor.offerMediaDrop(editor.selectedLayer.mediaId, Qt.point(0, 0), editor.selectedLayer)
                            }
                            ComboBox {
                                objectName: "sceneImageBinding"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: !editor.selectedLayer?.content?.alternateMediaId
                                readonly property var values: editor.selectedLayer?.mediaId
                                    ? [""].concat(Array.from(editor.contentControls.imageFields || []))
                                    : Array.from(editor.contentControls.minecraftAvatarFields || [])
                                model: values.map(key => key ? editor.contentLabel(key) : qsTr("Imagem do projeto"))
                                currentIndex: Math.max(0, values.indexOf(editor.selectedLayer?.content?.field || ""))
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                Accessible.name: qsTr("Fonte da imagem")
                                onActivated: index => editor.setLayerContent("field", values[index])
                            }
                            CheckBox {
                                objectName: "sceneMinecraftPreviewAvatar"
                                Layout.fillWidth: true
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                visible: editor.selectedMinecraftAvatarSlot > 0
                                text: qsTr("Exibir avatar do jogador %1 na prévia").arg(editor.selectedMinecraftAvatarSlot)
                                checked: editor.minecraftPreviewAvatarSlots.includes(editor.selectedMinecraftAvatarSlot)
                                onToggled: {
                                    const player = editor.selectedMinecraftAvatarSlot
                                    if (player > 0)
                                        editor.minecraftPreviewAvatarSlots = checked
                                            ? editor.minecraftPreviewAvatarSlots.concat(player)
                                            : editor.minecraftPreviewAvatarSlots.filter(slot => slot !== player)
                                }
                            }
                            ComboBox {
                                objectName: "sceneCoverOffset"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                readonly property var positions: [null].concat(Array.from(editor.contentControls.coverOffsets || []))
                                visible: editor.selectedLayer?.content?.field === "coverUrl"
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                model: positions.map(offset => offset === null ? qsTr("Capa sem carrossel")
                                    : offset === 0 ? qsTr("Capa central")
                                    : offset < 0 ? qsTr("%1 à esquerda do foco").arg(-offset)
                                    : qsTr("%1 à direita do foco").arg(offset))
                                currentIndex: positions.indexOf(editor.selectedLayer?.content?.coverOffset ?? null)
                                Accessible.name: qsTr("Posição da capa no carrossel")
                                onActivated: index => editor.setLayerContent("coverOffset", positions[index])
                            }
                            Button {
                                objectName: "scenePreviewLibrary"
                                text: qsTr("Prévia com a biblioteca")
                                Layout.fillWidth: true
                                visible: !!editor.selectedLayer?.content?.field || !!editor.selectedLayer?.content?.alternateMediaId
                                enabled: !editor.busy
                                onClicked: editor.openPlaybackPreview(true)
                            }
                            Label {
                                Layout.fillWidth: true
                                visible: !!editor.selectedLayer?.content?.field
                                wrapMode: Text.WordWrap
                                color: editor.mutedColor; font.pixelSize: 12
                                text: qsTr("O canvas mostra a imagem de reserva. A prévia usa as mídias da biblioteca. O recorte manual se aplica à imagem de reserva.")
                            }
                            Label { text: qsTr("Tratamento da foto"); color: editor.textColor; font.bold: true }
                            Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: editor.mutedColor; font.pixelSize: 12
                                text: editor.selectedLayer && editor.selectedLayer.kind === "image"
                                    ? editor.masterName(editor.selectedLayer.mediaId) : ""
                            }
                            Label {
                                objectName: "sceneRecipeBackendNotice"
                                Layout.fillWidth: true
                                visible: !editor.recipeEffectsAvailable
                                wrapMode: Text.WordWrap
                                color: editor.warningColor; font.pixelSize: 12
                                text: editor.recipeBackendNotice
                            }
                            Flow {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                spacing: 4
                                Repeater {
                                    model: [["none", qsTr("Original")], ["mono", qsTr("Mono")], ["warm", qsTr("Quente")], ["cool", qsTr("Frio")]]
                                    delegate: Button {
                                        required property var modelData
                                        objectName: "scenePreset-" + modelData[0]
                                        text: modelData[1]
                                        checkable: true
                                        checked: !!editor.selectedLayer && editor.selectedLayer.recipe.preset === modelData[0]
                                        onClicked: editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: {preset: modelData[0]}})
                                    }
                                }
                            }
                            ComboBox {
                                // Compatibilidade com provas anteriores; o seletor visível acima é o principal.
                                objectName: "sceneRecipePreset"
                                visible: false
                                model: ["none", "mono", "warm", "cool"]
                                currentIndex: editor.selectedLayer ? Math.max(0, model.indexOf(editor.selectedLayer.recipe.preset)) : 0
                                onActivated: function(index) { editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: {preset: model[index]}}) }
                            }
                            Repeater {
                                model: [["brightness", qsTr("Brilho"), -1, 1, 0], ["saturation", qsTr("Saturação"), 0, 2, 1],
                                        ["focalX", qsTr("Ponto focal horizontal"), 0, 1, 0.5], ["focalY", qsTr("Ponto focal vertical"), 0, 1, 0.5]]
                                delegate: ColumnLayout {
                                    id: recipeRow
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 0
                                    readonly property real current: editor.selectedLayer && editor.selectedLayer.recipe
                                        ? Number(editor.selectedLayer.recipe[modelData[0]]) : modelData[4]
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: modelData[1]; color: editor.mutedColor; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label {
                                            color: editor.textColor; font.pixelSize: 12
                                            text: modelData[0] === "brightness" ? qsTr("%1%").arg(Math.round(100 + recipeSlider.value * 100))
                                                : qsTr("%1%").arg(Math.round(recipeSlider.value * 100))
                                        }
                                    }
                                    Slider {
                                        id: recipeSlider
                                        objectName: "sceneRecipe-" + modelData[0]
                                        Layout.fillWidth: true
                                        from: modelData[2]; to: modelData[3]
                                        value: recipeRow.current
                                        stepSize: 0.01
                                        Accessible.name: modelData[1]
                                        onPressedChanged: if (!pressed && editor.selectedLayer) {
                                            const recipe = {}
                                            recipe[modelData[0]] = value
                                            editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: recipe})
                                        }
                                    }
                                }
                            }
                            Label { text: qsTr("Enquadramento"); color: editor.mutedColor; font.pixelSize: 12 }
                            ComboBox {
                                objectName: "sceneRecipeFit"
                                Layout.fillWidth: true
                                model: [qsTr("Preencher (recorta)"), qsTr("Conter (mostra tudo)")]
                                readonly property var values: ["cover", "contain"]
                                currentIndex: editor.selectedLayer && editor.selectedLayer.recipe ? Math.max(0, values.indexOf(editor.selectedLayer.recipe.fit)) : 0
                                onActivated: function(index) { editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: {fit: values[index]}}) }
                            }
                            // Máscara e recorte: receita não destrutiva sobre o mesmo master.
                            Label { text: qsTr("Máscara"); color: editor.mutedColor; font.pixelSize: 12 }
                            Flow {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 4
                                Repeater {
                                    model: [["none", qsTr("Nenhuma")], ["rounded", qsTr("Arredondada")], ["ellipse", qsTr("Elipse")]]
                                    delegate: Button {
                                        required property var modelData
                                        objectName: "sceneMask-" + modelData[0]
                                        text: modelData[1]
                                        checkable: true
                                        checked: !!editor.selectedLayer && !!editor.selectedLayer.recipe
                                            && (editor.selectedLayer.recipe.mask ? editor.selectedLayer.recipe.mask.shape : "none") === modelData[0]
                                        onClicked: editor.edit("set-recipe", {layerId: editor.selectedLayer.id,
                                            recipe: {mask: {shape: modelData[0], radius: editor.selectedLayer.recipe.mask ? editor.selectedLayer.recipe.mask.radius : 0.15}}})
                                    }
                                }
                            }
                            Slider {
                                objectName: "sceneMaskRadius"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: !!editor.selectedLayer && !!editor.selectedLayer.recipe && !!editor.selectedLayer.recipe.mask
                                    && editor.selectedLayer.recipe.mask.shape === "rounded"
                                from: 0; to: 0.5; stepSize: 0.01
                                value: visible ? editor.selectedLayer.recipe.mask.radius : 0
                                Accessible.name: qsTr("Raio da máscara")
                                onPressedChanged: if (!pressed) editor.edit("set-recipe", {layerId: editor.selectedLayer.id,
                                    recipe: {mask: {shape: "rounded", radius: value}}})
                            }
                            Label {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                wrapMode: Text.WordWrap
                                visible: !editor.recipeEffectsAvailable && !!editor.selectedLayer && !!editor.selectedLayer.recipe
                                    && !!editor.selectedLayer.recipe.mask
                                color: editor.warningColor; font.pixelSize: 12
                                text: qsTr("A máscara está salva, mas este renderer não a desenha (software); a foto aparece retangular.")
                            }
                            Label { text: qsTr("Recorte (% do original)"); color: editor.mutedColor; font.pixelSize: 12 }
                            GridLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                columns: 2
                                columnSpacing: 6
                                Repeater {
                                    model: [["left", qsTr("Esquerda")], ["right", qsTr("Direita")], ["top", qsTr("Topo")], ["bottom", qsTr("Base")]]
                                    delegate: SyncedField {
                                        required property var modelData
                                        objectName: "sceneCrop-" + modelData[0]
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        Layout.preferredWidth: 40
                                        placeholderText: modelData[1]
                                        modelText: editor.selectedLayer && editor.selectedLayer.recipe && editor.selectedLayer.recipe.crop
                                            ? String(Math.round(editor.selectedLayer.recipe.crop[modelData[0]] * 100)) : "0"
                                        validator: IntValidator { bottom: 0; top: 45 }
                                        rightPadding: 24
                                        Accessible.name: qsTr("Recorte %1 em porcentagem").arg(modelData[1])
                                        onEditingFinished: {
                                            const crop = Object.assign({left: 0, top: 0, right: 0, bottom: 0},
                                                                       editor.selectedLayer.recipe.crop || ({}))
                                            crop[modelData[0]] = Number(text) / 100
                                            editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: {crop: crop}})
                                        }
                                        Label { anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter; text: "%"; color: editor.mutedColor; font.pixelSize: 11 }
                                    }
                                }
                            }
                            Button {
                                objectName: "sceneEffectsOpen"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Editar efeitos…")
                                enabled: editor.selectedLayer !== null && !editor.selectedLayer.locked && !editor.busy
                                onClicked: effects.open()
                            }
                        }

                        Button {
                            objectName: "sceneTimelineOpen"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: editor.selectedLayer !== null
                            enabled: visible && !editor.selectedLayer.locked && !editor.busy
                            text: qsTr("Editar timeline…")
                            onClicked: timeline.open()
                        }

                        Button {
                            objectName: "sceneAddProgressBar"
                            text: qsTr("Adicionar barra de carregamento")
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            enabled: !!editor.snapshot && !editor.busy
                            onClicked: editor.edit("add-progress")
                        }

                        Button {
                            objectName: "sceneCheckNativeBezel"
                            text: qsTr("Verificar bezel para RetroArch")
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            enabled: !!editor.snapshot && !editor.busy && !editor.dirty
                            visible: editor.layers.some(layer => layer.kind === "image")
                            onClicked: editor.call("studio.scene.transact", {
                                sessionId: editor.snapshot.sessionId, operation: "inspect-native-bezel", payload: {}
                            }, result => {
                                editor.notice = result.compatible
                                    ? qsTr("Bezel válido. Associe esta cena à etapa Bezel da Jornada.") : ""
                                editor.noticeIsError = false
                            })
                        }
                        Button {
                            objectName: "scenePreviewCheckpoints"
                            text: qsTr("Prévia de saves")
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: editor.layers.some(layer => layer.content?.field?.startsWith("save")
                                || layer.content?.action?.startsWith("checkpoint-"))
                            enabled: !editor.busy
                            onClicked: checkpointPreview.open()
                        }

                        Label { text: qsTr("Ação ao ativar"); visible: !!editor.selectedLayer && editor.selectedLayer.kind !== "audio"; color: editor.mutedColor }
                        ComboBox {
                            objectName: editor.selectedLayer?.kind === "text" ? "sceneTextAction" : "sceneVisualAction"
                            visible: !!editor.selectedLayer && editor.selectedLayer.kind !== "audio"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            readonly property var values: [""].concat(Array.from(editor.contentControls.actions))
                            model: values.map(key => key ? editor.contentLabel(key) : qsTr("Nenhuma ação"))
                            currentIndex: Math.max(0, values.indexOf(editor.selectedLayer?.content?.action || ""))
                            enabled: !editor.busy && !editor.selectedLayer?.locked
                            Accessible.name: qsTr("Ação ao ativar a camada")
                            onActivated: index => editor.setLayerContent("action", values[index])
                        }

                        // Wheel (seção 22.5): master único por item, aparências por receita.
                        ColumnLayout {
                            id: wheelInspector
                            objectName: "sceneWheelInspector"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            // Rótulos com quebra reportam a linha inteira como largura
                            // implícita; a seção fica presa à largura útil do inspetor.
                            Layout.preferredWidth: inspectorScroll.availableWidth
                            Layout.maximumWidth: inspectorScroll.availableWidth
                            visible: editor.selectedLayer !== null && editor.selectedLayer.kind === "wheel"
                            spacing: 4
                            readonly property var wheel: visible ? editor.selectedLayer.wheel : null
                            Label { text: qsTr("Wheel"); color: editor.textColor; font.bold: true }
                            Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: editor.mutedColor; font.pixelSize: 12
                                text: qsTr("Cada logo é um original da biblioteca, usado uma vez. Laterais e centro são receitas: nenhum arquivo é editado ou copiado.")
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Button {
                                    objectName: "sceneWheelPrevious"; text: qsTr("←")
                                    Accessible.name: qsTr("Foco anterior na prévia")
                                    onClicked: editor.stepWheel(editor.selectedLayer.id, -1)
                                }
                                Label {
                                    objectName: "sceneWheelFocusLabel"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    elide: Text.ElideRight
                                    horizontalAlignment: Text.AlignHCenter
                                    color: editor.textColor
                                    readonly property var compiled: wheelInspector.visible ? editor.compiledWheels[editor.selectedLayer.id] : null
                                    readonly property int index: compiled && compiled.count
                                        ? ((editor.wheelPreviewIndex(editor.selectedLayer.id) % compiled.count) + compiled.count) % compiled.count : 0
                                    text: compiled ? qsTr("Foco: %1 de %2 · %3").arg(index + 1).arg(compiled.count)
                                        .arg(editor.masterName(compiled.items[index])) : ""
                                }
                                Button {
                                    objectName: "sceneWheelNext"; text: qsTr("→")
                                    Accessible.name: qsTr("Próximo foco na prévia")
                                    onClicked: editor.stepWheel(editor.selectedLayer.id, 1)
                                }
                            }
                            Button {
                                objectName: "sceneWheelSetStart"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Foco inicial")
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Usar o foco da prévia como foco inicial da wheel")
                                onClicked: editor.setWheel({selected: Number(editor.wheelPreviewIndex(editor.selectedLayer.id)) % Math.max(1, wheelInspector.wheel.items.length)})
                            }
                            Repeater {
                                model: wheelInspector.wheel ? wheelInspector.wheel.items : []
                                delegate: RowLayout {
                                    id: wheelItemRow
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Label { Layout.fillWidth: true; Layout.minimumWidth: 0; elide: Text.ElideRight; color: editor.textColor
                                        text: (wheelItemRow.index + 1) + ". " + editor.masterName(wheelItemRow.modelData)
                                            + (editor.mediaStatus[wheelItemRow.modelData] !== "available" ? qsTr(" · ausente") : "") }
                                    Button { text: "↑"; implicitWidth: 32; enabled: wheelItemRow.index > 0
                                        Accessible.name: qsTr("Mover logo para cima")
                                        onClicked: { const items = wheelInspector.wheel.items.slice(); const t = items[wheelItemRow.index - 1]
                                            items[wheelItemRow.index - 1] = items[wheelItemRow.index]; items[wheelItemRow.index] = t; editor.setWheel({items: items}) } }
                                    Button { text: "×"; implicitWidth: 32; enabled: wheelInspector.wheel.items.length > 2
                                        Accessible.name: qsTr("Remover logo da wheel")
                                        onClicked: { const items = wheelInspector.wheel.items.slice(); items.splice(wheelItemRow.index, 1); editor.setWheel({items: items}) } }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                ComboBox {
                                    id: wheelAddPicker
                                    objectName: "sceneWheelAddPicker"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: editor.imageMasters.map(function(m) { return m.name })
                                    Accessible.name: qsTr("Logo para adicionar")
                                }
                                Button {
                                    objectName: "sceneWheelAdd"; text: qsTr("+")
                                    enabled: wheelInspector.wheel !== null && wheelInspector.wheel.items.length < 12 && wheelAddPicker.currentIndex >= 0
                                    Accessible.name: qsTr("Adicionar logo à wheel")
                                    onClicked: editor.setWheel({items: wheelInspector.wheel.items.concat([editor.imageMasters[wheelAddPicker.currentIndex].id])})
                                }
                            }
                            Label { text: qsTr("Laterais"); color: editor.textColor; font.bold: true }
                            Flow {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                spacing: 4
                                Repeater {
                                    model: [["grayscale", qsTr("Monocromático")], ["silhouette", qsTr("Silhueta")]]
                                    delegate: Button {
                                        required property var modelData
                                        objectName: "sceneWheelSide-" + modelData[0]
                                        text: modelData[1]
                                        checkable: true
                                        checked: !!wheelInspector.wheel && wheelInspector.wheel.side.mode === modelData[0]
                                        onClicked: editor.setWheel({side: {mode: modelData[0]}})
                                    }
                                }
                            }
                            SyncedField {
                                objectName: "sceneWheelSideColor"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: 40
                                visible: !!wheelInspector.wheel && wheelInspector.wheel.side.mode === "silhouette"
                                modelText: wheelInspector.wheel ? wheelInspector.wheel.side.color : ""
                                placeholderText: qsTr("Cor da silhueta")
                                validator: RegularExpressionValidator { regularExpression: /#?[0-9a-fA-F]{6}/ }
                                onEditingFinished: editor.setWheel({side: {color: text.charAt(0) === "#" ? text : "#" + text}})
                            }
                            Repeater {
                                model: [["side", "opacity", qsTr("Opacidade lateral"), 0, 1, "%"], ["side", "scale", qsTr("Escala lateral"), 0.25, 1, "×"],
                                        ["center", "scale", qsTr("Escala do centro"), 1, 2, "×"], ["center", "saturation", qsTr("Saturação do centro"), 0, 2, "%"],
                                        ["center", "outlineWidth", qsTr("Contorno do centro (px)"), 0, 24, "px"]]
                                delegate: ColumnLayout {
                                    id: wheelSliderRow
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 0
                                    readonly property real current: wheelInspector.wheel ? Number(wheelInspector.wheel[modelData[0]][modelData[1]]) : 0
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: wheelSliderRow.modelData[2]; color: editor.mutedColor; font.pixelSize: 12; Layout.fillWidth: true; Layout.minimumWidth: 0; elide: Text.ElideRight }
                                        Label {
                                            color: editor.textColor; font.pixelSize: 12
                                            text: wheelSliderRow.modelData[5] === "%" ? Math.round(wheelSlider.value * 100) + "%"
                                                : wheelSliderRow.modelData[5] === "px" ? Math.round(wheelSlider.value) + " px"
                                                : wheelSlider.value.toFixed(2) + "×"
                                        }
                                    }
                                    Slider {
                                        id: wheelSlider
                                        objectName: "sceneWheel-" + wheelSliderRow.modelData[0] + "-" + wheelSliderRow.modelData[1]
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        from: wheelSliderRow.modelData[3]; to: wheelSliderRow.modelData[4]
                                        stepSize: wheelSliderRow.modelData[5] === "px" ? 1 : 0.01
                                        value: wheelSliderRow.current
                                        Accessible.name: wheelSliderRow.modelData[2]
                                        onPressedChanged: if (!pressed) {
                                            const group = {}
                                            group[wheelSliderRow.modelData[1]] = value
                                            const changes = {}
                                            changes[wheelSliderRow.modelData[0]] = group
                                            editor.setWheel(changes)
                                        }
                                    }
                                }
                            }
                            SyncedField {
                                objectName: "sceneWheelOutlineColor"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: 40
                                modelText: wheelInspector.wheel ? wheelInspector.wheel.center.outlineColor : ""
                                placeholderText: qsTr("Cor do contorno")
                                validator: RegularExpressionValidator { regularExpression: /#?[0-9a-fA-F]{6}/ }
                                Accessible.name: qsTr("Cor do contorno do centro")
                                onEditingFinished: editor.setWheel({center: {outlineColor: text.charAt(0) === "#" ? text : "#" + text}})
                            }
                            Label { text: qsTr("Transição"); color: editor.textColor; font.bold: true }
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                SyncedField {
                                    objectName: "sceneWheelDuration"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.preferredWidth: 40
                                    modelText: wheelInspector.wheel ? String(wheelInspector.wheel.motion.durationMs) : ""
                                    validator: IntValidator { bottom: 0; top: 1500 }
                                    rightPadding: 28
                                    Accessible.name: qsTr("Duração da transição em milissegundos")
                                    onEditingFinished: editor.setWheel({motion: {durationMs: Number(text)}})
                                    Label { anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "ms"; color: editor.mutedColor; font.pixelSize: 11 }
                                }
                                ComboBox {
                                    objectName: "sceneWheelEasing"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: ["linear", "quadOut", "cubicOut", "cubicInOut", "backOut"]
                                    currentIndex: wheelInspector.wheel ? Math.max(0, model.indexOf(wheelInspector.wheel.motion.easing)) : 0
                                    Accessible.name: qsTr("Curva da transição")
                                    onActivated: function(index) { editor.setWheel({motion: {easing: model[index]}}) }
                                }
                            }
                            CheckBox {
                                objectName: "sceneWheelSnap"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Encerrar ao trocar")
                                ToolTip.visible: hovered
                                ToolTip.text: qsTr("Ao trocar de foco no meio da transição, encerra em vez de redirecionar")
                                checked: !!wheelInspector.wheel && wheelInspector.wheel.motion.interruption === "snap"
                                onToggled: editor.setWheel({motion: {interruption: checked ? "snap" : "retarget"}})
                            }
                            Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: editor.warningColor; font.pixelSize: 12
                                visible: !editor.recipeEffectsAvailable
                                text: qsTr("Neste renderer as receitas de cor e contorno não são desenhadas; o foco aparece por escala, opacidade e moldura.")
                            }
                        }

                        ColumnLayout {
                            id: playbackInspector
                            Layout.minimumWidth: 0
                            Layout.fillWidth: true
                            visible: editor.selectedPlayback
                            spacing: 6
                            readonly property var settings: editor.selectedLayer?.playback || ({})
                            Label { text: qsTr("Reprodução"); color: editor.textColor; font.bold: true }
                            ComboBox {
                                objectName: "sceneMediaEvent"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                readonly property var events: Array.from(editor.authoringControls.playback?.events || [])
                                model: events.map(event => event === "enter"
                                                  ? qsTr("Ao entrar na cena") : qsTr("Ao mudar a seleção"))
                                currentIndex: events.indexOf(playbackInspector.settings.event || "enter")
                                Accessible.name: qsTr("Iniciar reprodução")
                                onActivated: index => editor.setPlayback({event: events[index]})
                            }
                            ComboBox {
                                objectName: "sceneVideoBinding"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: editor.selectedLayer?.kind === "video"
                                enabled: !editor.busy && !!editor.selectedLayer?.mediaId && !editor.selectedLayer?.locked
                                model: [qsTr("Vídeo do projeto"), qsTr("Vídeo do jogo selecionado")]
                                currentIndex: editor.selectedLayer?.content?.field === "videoUrl" ? 1 : 0
                                Accessible.name: qsTr("Fonte do vídeo")
                                onActivated: index => editor.setLayerContent("field", index === 1 ? "videoUrl" : "")
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Label { Layout.fillWidth: true; text: qsTr("Volume (%)"); color: editor.mutedColor }
                                SpinBox {
                                    objectName: "sceneMediaVolume"
                                    enabled: !editor.busy && !editor.selectedLayer?.locked
                                    from: 0; to: 100; stepSize: 5
                                    editable: true
                                    value: Math.round(Number(playbackInspector.settings.volume || 0) * 100)
                                    Accessible.name: qsTr("Volume em porcentagem")
                                    onValueModified: editor.setPlayback({volume: value / 100})
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Label { Layout.fillWidth: true; text: qsTr("Atraso (ms)"); color: editor.mutedColor }
                                SpinBox {
                                    objectName: "sceneMediaDelay"
                                    enabled: !editor.busy && !editor.selectedLayer?.locked
                                    from: 0; to: editor.authoringControls.playback?.maxDelayMs || 0
                                    stepSize: 100
                                    editable: true
                                    value: playbackInspector.settings.delayMs || 0
                                    Accessible.name: qsTr("Atraso após o evento, em milissegundos")
                                    onValueModified: editor.setPlayback({delayMs: value})
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    wrapMode: Text.WordWrap
                                    text: qsTr("Limite (ms)")
                                    color: editor.mutedColor
                                }
                                SpinBox {
                                    objectName: "sceneMediaDuration"
                                    enabled: !editor.busy && !editor.selectedLayer?.locked
                                    from: 0; to: editor.authoringControls.playback?.maxDurationMs || 0
                                    stepSize: 1000
                                    editable: true
                                    value: playbackInspector.settings.durationMs || 0
                                    Accessible.name: qsTr("Limite de reprodução em milissegundos, zero para sem limite")
                                    ToolTip.visible: hovered
                                    ToolTip.text: qsTr("Parar após este tempo. Zero deixa a reprodução sem limite.")
                                    onValueModified: editor.setPlayback({durationMs: value})
                                }
                            }
                            CheckBox {
                                objectName: "sceneMediaLoop"
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                text: qsTr("Repetir")
                                checked: playbackInspector.settings.loop === true
                                onToggled: editor.setPlayback({loop: checked})
                            }
                            Button {
                                objectName: "sceneMediaPreview"
                                text: qsTr("Prévia audiovisual")
                                enabled: !editor.busy
                                Layout.fillWidth: true
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                onClicked: editor.openPlaybackPreview()
                            }
                            Button {
                                objectName: "sceneVideoPreviewLibrary"
                                text: qsTr("Prévia com a biblioteca")
                                visible: editor.selectedLayer?.content?.field === "videoUrl"
                                enabled: !editor.busy
                                Layout.fillWidth: true
                                Layout.minimumHeight: editor.minimumInteractiveTarget
                                onClicked: editor.openPlaybackPreview(true)
                            }
                        }

                        // Tipografia
                        ColumnLayout {
                            Layout.minimumWidth: 0
                            id: typography
                            Layout.fillWidth: true
                            visible: editor.selectedLayer !== null && editor.selectedLayer.kind === "text"
                            spacing: 4
                            readonly property var style: editor.selectedLayer && editor.selectedLayer.style ? editor.selectedLayer.style : ({})
                            Label { text: qsTr("Texto"); color: editor.textColor; font.bold: true }
                            SyncedArea {
                                objectName: "sceneTextContent"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 64
                                wrapMode: TextEdit.Wrap
                                modelText: editor.selectedLayer && editor.selectedLayer.kind === "text" ? editor.selectedLayer.text : ""
                                Accessible.name: qsTr("Conteúdo do texto")
                                onEditingFinished: if (editor.selectedLayer && editor.selectedLayer.kind === "text" && text !== editor.selectedLayer.text)
                                    editor.edit("set-text", {layerId: editor.selectedLayer.id, text: text})
                            }
                            Label { text: qsTr("Fonte do texto"); color: editor.mutedColor }
                            ComboBox {
                                objectName: "sceneTextBinding"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                readonly property var values: [""].concat(Array.from(editor.contentControls.fields))
                                model: values.map(key => key ? editor.contentLabel(key) : qsTr("Texto da camada"))
                                currentIndex: Math.max(0, values.indexOf(editor.selectedLayer?.content?.field || ""))
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                Accessible.name: qsTr("Fonte do texto")
                                onActivated: index => editor.setLayerContent("field", values[index])
                            }
                            ComboBox {
                                objectName: "sceneTitleOffset"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                readonly property var positions: [null].concat(Array.from(editor.contentControls.titleOffsets || []))
                                visible: editor.selectedLayer?.content?.field === "title"
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                model: positions.map(offset => offset === null ? qsTr("Título sem posição na lista")
                                    : offset === 0 ? qsTr("Título no foco")
                                    : offset < 0 ? qsTr("%1 acima do foco").arg(-offset) : qsTr("%1 abaixo do foco").arg(offset))
                                currentIndex: positions.indexOf(editor.selectedLayer?.content?.titleOffset ?? null)
                                Accessible.name: qsTr("Posição do título na lista")
                                onActivated: index => editor.setLayerContent("titleOffset", positions[index])
                            }
                            Label {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: editor.mutedColor
                                visible: !!editor.selectedLayer?.content
                                text: qsTr("O canvas usa dados de exemplo. A Jornada executa as ações disponíveis no Launcher.")
                            }
                            ComboBox {
                                objectName: "sceneTextFont"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                visible: editor.fontMasters.length > 0
                                enabled: !editor.busy && !editor.selectedLayer?.locked
                                readonly property var ids: [""].concat(editor.fontMasters.map(master => master.id))
                                model: [qsTr("Fonte do sistema")].concat(editor.fontMasters.map(master =>
                                    editor.mediaIssue(master.id) ? qsTr("%1 (indisponível)").arg(master.name) : master.name))
                                currentIndex: Math.max(0, ids.indexOf(typography.style.fontId || ""))
                                Accessible.name: qsTr("Arquivo da fonte")
                                onActivated: index => editor.edit("set-text", {layerId: editor.selectedLayer.id,
                                                                               style: {fontId: ids[index]}})
                            }
                            GridLayout {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                columns: 2
                                columnSpacing: 6
                                Label { text: qsTr("Tamanho"); color: editor.mutedColor; font.pixelSize: 12 }
                                SyncedField {
                                    id: fontSizeField
                                    objectName: "sceneTextSize"
                                    // Cresce até a coluna, nunca além: a largura implícita do TextField
                                    // empurrava o inspetor para fora da janela em 1024 px (gate canônico).
                                    Layout.preferredWidth: 40
                                    Layout.minimumWidth: 0
                                    Layout.fillWidth: true
                                    readonly property real fontReferenceHeight: editor.referenceHeight * editor.fontScaleOf(editor.selectedLayer)
                                    modelText: typography.style.fontSize !== undefined ? String(Math.round(typography.style.fontSize * fontReferenceHeight)) : ""
                                    validator: IntValidator {
                                        bottom: Math.ceil(fontSizeField.fontReferenceHeight * 0.01)
                                        top: Math.floor(fontSizeField.fontReferenceHeight * 0.5)
                                    }
                                    rightPadding: 28
                                    Accessible.name: qsTr("Tamanho da fonte em pixels de referência")
                                    onEditingFinished: editor.edit("set-text", {layerId: editor.selectedLayer.id,
                                                                               style: {fontSize: Number(text) / fontReferenceHeight}})
                                    Label { anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "px"; color: editor.mutedColor; font.pixelSize: 11 }
                                }
                                Label { text: qsTr("Cor"); color: editor.mutedColor; font.pixelSize: 12 }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Rectangle {
                                        Layout.preferredWidth: 24; Layout.preferredHeight: 24; radius: 4
                                        color: typography.style.color || editor.textColor
                                        border.color: editor.borderColor
                                    }
                                    SyncedField {
                                        objectName: "sceneTextColor"
                                        // Cresce até a coluna, nunca além: a largura implícita do TextField
                                        // empurrava o inspetor para fora da janela em 1024 px (gate canônico).
                                        Layout.preferredWidth: 40
                                        Layout.minimumWidth: 0
                                        Layout.fillWidth: true
                                        modelText: typography.style.color || ""
                                        // Aceita com ou sem '#'; o documento guarda sempre #rrggbb.
                                        validator: RegularExpressionValidator { regularExpression: /#?[0-9a-fA-F]{6}/ }
                                        Accessible.name: qsTr("Cor do texto em hexadecimal")
                                        onEditingFinished: editor.edit("set-text", {layerId: editor.selectedLayer.id,
                                            style: {color: text.charAt(0) === "#" ? text : "#" + text}})
                                    }
                                }
                            }
                            Flow {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                spacing: 4
                                Repeater {
                                    model: ["#f2f6fb", "#0b1620", "#13bdf2", "#f2b84b", "#ff6b73"]
                                    delegate: Rectangle {
                                        required property string modelData
                                        width: 28; height: 28; radius: 14
                                        color: modelData
                                        border.color: editor.borderColor
                                        Accessible.role: Accessible.Button
                                        Accessible.name: qsTr("Usar cor %1").arg(modelData)
                                        MouseArea {
                                            anchors.fill: parent
                                            onClicked: editor.edit("set-text", {layerId: editor.selectedLayer.id, style: {color: modelData}})
                                        }
                                    }
                                }
                            }
                            Flow {
                                Layout.minimumWidth: 0
                                Layout.fillWidth: true
                                spacing: 4
                                Repeater {
                                    model: [["weight", "regular", qsTr("Regular")], ["weight", "bold", qsTr("Negrito")],
                                            ["align", "left", qsTr("Esquerda")], ["align", "center", qsTr("Centro")], ["align", "right", qsTr("Direita")],
                                            ["family", "sans", qsTr("Sans")], ["family", "serif", qsTr("Serif")], ["family", "mono", qsTr("Mono")]]
                                    delegate: Button {
                                        id: typographyButton
                                        required property var modelData
                                        objectName: "sceneText-" + modelData[0] + "-" + modelData[1]
                                        text: modelData[2]
                                        width: Math.min(implicitWidth, parent.width)
                                        implicitHeight: Math.max(editor.minimumInteractiveTarget, implicitContentHeight + topPadding + bottomPadding)
                                        onActiveFocusChanged: if (activeFocus) editor.revealInspector(typographyButton)
                                        checkable: true
                                        enabled: !editor.busy && !editor.selectedLayer?.locked
                                            && (modelData[0] === "align" || !typography.style.fontId
                                                || !!editor.mediaIssue(typography.style.fontId))
                                        checked: !!editor.selectedLayer && !!editor.selectedLayer.style
                                            && editor.selectedLayer.style[modelData[0]] === modelData[1]
                                        onClicked: {
                                            const style = {}
                                            style[modelData[0]] = modelData[1]
                                            editor.edit("set-text", {layerId: editor.selectedLayer.id, style: style})
                                        }
                                    }
                                }
                            }
                        }

                        // Camadas
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: qsTr("Camadas"); color: editor.textColor; font.bold: true; Layout.fillWidth: true }
                            Label { text: String(editor.layers.length); color: editor.mutedColor }
                        }
                        Label {
                            visible: editor.layers.length === 0
                            text: qsTr("Nenhuma camada nesta cena.")
                            color: editor.mutedColor
                        }
                        ListView {
                            id: layerList
                            objectName: "sceneLayerList"
                            Layout.fillWidth: true
                            Layout.preferredHeight: Math.min(contentHeight, 260)
                            interactive: contentHeight > height
                            clip: true
                            spacing: 4
                            model: editor.layerTreeRows
                            function updateDrop(point) {
                                editor.treePointer = point
                                editor.treeDrop = null
                                if (!editor.treeDragSource || point.x < 0 || point.x >= width
                                        || point.y < 0 || point.y >= height)
                                    return
                                const y = point.y + contentY
                                const index = indexAt(point.x + contentX, y)
                                const tile = itemAtIndex(index)
                                if (!tile) return
                                const target = editor.layerTreeRows[index].node
                                const fraction = (y - tile.y) / tile.height
                                const zone = target.kind === "group" && fraction >= 0.27 && fraction <= 0.73
                                    ? "inside" : fraction < 0.5 ? "before" : "after"
                                if (editor.canPlaceTreeNode(editor.treeDragSource, target, zone))
                                    editor.treeDrop = {target: target, placement: zone}
                            }
                            Timer {
                                interval: 45
                                repeat: true
                                running: !!editor.treeDragSource && layerList.interactive
                                onTriggered: {
                                    const y = editor.treePointer.y
                                    if (y < 0 || y >= layerList.height) return
                                    const step = y < 18 ? -10 : y > layerList.height - 18 ? 10 : 0
                                    if (step === 0) return
                                    layerList.contentY = Math.max(0,
                                        Math.min(layerList.contentHeight - layerList.height, layerList.contentY + step))
                                    layerList.updateDrop(editor.treePointer)
                                }
                            }
                            delegate: Item {
                                id: treeRow
                                required property var modelData
                                readonly property var group: modelData.group || null
                                readonly property var entryLayer: modelData.layer || null
                                readonly property var node: modelData.node
                                width: ListView.view.width
                                height: rowControls.implicitHeight
                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    z: 2
                                    readonly property var drop: editor.treeDrop
                                    visible: !!drop && drop.target.kind === treeRow.node.kind
                                        && drop.target.id === treeRow.node.id
                                    readonly property bool inside: drop?.placement === "inside"
                                    y: drop?.placement === "after" ? parent.height - height : 0
                                    height: inside ? parent.height : 2
                                    color: inside ? "transparent" : editor.accentColor
                                    border.color: editor.accentColor
                                    border.width: inside ? 2 : 0
                                    radius: inside ? 4 : 0
                                }
                                RowLayout {
                                    id: rowControls
                                    anchors.fill: parent
                                    spacing: 2
                                    Item {
                                        visible: treeRow.node.depth > 0
                                        Layout.preferredWidth: Math.min(treeRow.node.depth, 5) * 9
                                    }
                                    Label {
                                        Layout.preferredWidth: 17
                                        Layout.fillHeight: true
                                        text: "≡"
                                        verticalAlignment: Text.AlignVCenter
                                        horizontalAlignment: Text.AlignHCenter
                                        color: grab.pressed ? editor.accentColor : editor.mutedColor
                                        ToolTip.visible: grab.containsMouse && !grab.pressed
                                        ToolTip.text: qsTr("Arraste para cima, para baixo ou para dentro de um grupo")
                                        MouseArea {
                                            id: grab
                                            objectName: "sceneTreeDrag-" + treeRow.node.kind + "-" + treeRow.node.id
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            preventStealing: true
                                            enabled: !editor.busy
                                            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                            onPressed: {
                                                editor.treeDragSource = treeRow.node
                                                editor.treeDrop = null
                                                editor.treePointer = Qt.point(-1, -1)
                                            }
                                            onPositionChanged: mouse => {
                                                if (pressed)
                                                    layerList.updateDrop(mapToItem(layerList, mouse.x, mouse.y))
                                            }
                                            onReleased: {
                                                const source = editor.treeDragSource
                                                const drop = editor.treeDrop
                                                editor.treeDragSource = null
                                                editor.treeDrop = null
                                                if (source && drop)
                                                    editor.moveTreeNode(source, drop.placement, drop.target)
                                            }
                                            onCanceled: {
                                                editor.treeDragSource = null
                                                editor.treeDrop = null
                                            }
                                        }
                                    }
                                    Button {
                                        objectName: "sceneGroupDisclosure-" + (treeRow.group?.id || "")
                                        visible: !!treeRow.group
                                        implicitWidth: 24
                                        readonly property bool collapsed: editor.collapsedGroups.includes(treeRow.group?.id)
                                        text: collapsed ? "+" : "−"
                                        Accessible.name: collapsed ? qsTr("Expandir %1").arg(treeRow.group?.name || "")
                                            : qsTr("Recolher %1").arg(treeRow.group?.name || "")
                                        onClicked: {
                                            const id = treeRow.group.id
                                            editor.collapsedGroups = collapsed
                                                ? editor.collapsedGroups.filter(value => value !== id)
                                                : editor.collapsedGroups.concat([id])
                                        }
                                    }
                                    Button {
                                        id: treeSelection
                                        objectName: treeRow.group ? "sceneGroupRow-" + treeRow.group.id
                                            : "sceneLayerRow-" + (treeRow.entryLayer?.id || "")
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: treeRow.group ? treeRow.group.name
                                            : (treeRow.entryLayer?.kind === "text" ? "T  " : "□  ") + (treeRow.entryLayer?.name || "")
                                        highlighted: treeRow.group ? editor.selectedGroup?.id === treeRow.group.id
                                            || editor.compositionGroupIds.includes(treeRow.group.id)
                                            : editor.selection.includes(treeRow.entryLayer?.id || "")
                                        Accessible.name: treeRow.group ? qsTr("Selecionar grupo %1").arg(treeRow.group.name)
                                            : qsTr("Selecionar camada %1").arg(treeRow.entryLayer?.name || "")
                                        function select(extend) {
                                            if (treeRow.group)
                                                editor.edit("select-group", {groupId: treeRow.group.id, extend: extend})
                                            else if (treeRow.entryLayer)
                                                editor.edit("select", {layerId: treeRow.entryLayer.id, extend: extend})
                                        }
                                        onClicked: select(false)
                                        Keys.onPressed: event => {
                                            if (event.key === Qt.Key_Space && (event.modifiers & Qt.ShiftModifier)) {
                                                treeSelection.select(true)
                                                event.accepted = true
                                            }
                                        }
                                        MouseArea {
                                            anchors.fill: parent
                                            onPressed: mouse => {
                                                mouse.accepted = !!(mouse.modifiers & Qt.ShiftModifier)
                                                if (mouse.accepted) treeSelection.forceActiveFocus(Qt.MouseFocusReason)
                                            }
                                            onClicked: treeSelection.select(true)
                                        }
                                    }
                                    Label {
                                        visible: !!treeRow.group
                                        text: treeRow.group ? String(editor.hierarchy.members[treeRow.group.id]?.length || 0) : ""
                                        color: editor.mutedColor
                                    }
                                    Button {
                                        visible: !!treeRow.entryLayer
                                        text: treeRow.entryLayer?.visible ? "●" : "○"
                                        implicitWidth: 36
                                        Accessible.name: treeRow.entryLayer?.visible ? qsTr("Ocultar %1").arg(treeRow.entryLayer.name)
                                            : qsTr("Mostrar %1").arg(treeRow.entryLayer?.name || "")
                                        onClicked: editor.edit("set-flag", {layerId: treeRow.entryLayer.id, flag: "visible", value: !treeRow.entryLayer.visible})
                                    }
                                    Button {
                                        visible: !!treeRow.entryLayer
                                        contentItem: Item {
                                            implicitHeight: 16
                                            Accessible.ignored: true
                                            Rectangle {
                                                id: shackle
                                                readonly property bool locked: !!treeRow.entryLayer?.locked
                                                anchors.centerIn: parent
                                                anchors.horizontalCenterOffset: locked ? 0 : 4
                                                anchors.verticalCenterOffset: -3
                                                width: 8
                                                height: 10
                                                radius: 4
                                                color: "transparent"
                                                border.color: locked ? editor.accentColor : editor.mutedColor
                                                border.width: 2
                                            }
                                            Rectangle {
                                                anchors.centerIn: parent
                                                anchors.verticalCenterOffset: 3
                                                width: 12
                                                height: 8
                                                radius: 2
                                                color: shackle.border.color
                                            }
                                        }
                                        implicitWidth: 36
                                        Accessible.name: treeRow.entryLayer?.locked ? qsTr("Desbloquear %1").arg(treeRow.entryLayer.name)
                                            : qsTr("Bloquear %1").arg(treeRow.entryLayer?.name || "")
                                        onClicked: editor.edit("set-flag", {layerId: treeRow.entryLayer.id, flag: "locked", value: !treeRow.entryLayer.locked})
                                    }
                                }
                            }
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            columns: 2
                            enabled: !!editor.selectedTreeNode && !editor.busy
                            Button {
                                objectName: "sceneTreeUp"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("↑ Acima")
                                enabled: editor.selectedSiblingIndex > 0
                                onClicked: editor.stepTreeNode(-1)
                            }
                            Button {
                                objectName: "sceneTreeDown"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("↓ Abaixo")
                                enabled: editor.selectedSiblingIndex >= 0
                                    && editor.selectedSiblingIndex + 1 < editor.selectedSiblings.length
                                onClicked: editor.stepTreeNode(1)
                            }
                            Button {
                                objectName: "sceneTreeMoveTo"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Mover para…")
                                enabled: editor.treeGroupTargets.length > 0
                                onClicked: treeDestination.open()
                            }
                            Button {
                                objectName: "sceneTreeOut"
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: qsTr("Nível acima")
                                enabled: !!editor.selectedTreeNode?.parentId
                                onClicked: editor.moveTreeNode(editor.selectedTreeNode, "out")
                            }
                        }
                    }
                }
            }
        }
    }

    ThemedDialog {
        id: treeDestination
        objectName: "sceneTreeMoveDialog"
        title: qsTr("Mover para um grupo")
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 420)
        padding: 18
        visualScale: editor.visualScale
        onOpened: treeDestinationChoice.currentIndex = 0
        contentItem: ColumnLayout {
            spacing: 12
            ComboBox {
                id: treeDestinationChoice
                objectName: "sceneTreeMoveChoice"
                Layout.fillWidth: true
                Layout.minimumHeight: editor.minimumInteractiveTarget
                Accessible.name: qsTr("Grupo de destino")
                model: editor.treeGroupTargets.map(node =>
                    "  ".repeat(Math.min(node.depth, 5)) + editor.groupsById[node.id].name)
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Button {
                    text: qsTr("Cancelar")
                    onClicked: treeDestination.close()
                }
                Button {
                    objectName: "sceneTreeMoveConfirm"
                    text: qsTr("Mover")
                    highlighted: true
                    enabled: treeDestinationChoice.currentIndex >= 0
                    onClicked: {
                        const destination = editor.treeGroupTargets[treeDestinationChoice.currentIndex]
                        if (destination)
                            editor.moveTreeNode(editor.selectedTreeNode, "inside", destination)
                        treeDestination.close()
                    }
                }
            }
        }
    }

    StudioSceneEffects {
        id: effects
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 500)
        height: Math.min(editor.height - 48, 480)
        palette: editor.palette
        definitions: editor.authoringControls.effects
        effects: editor.selectedLayer ? editor.selectedLayer.recipe.effects || [] : []
        busy: editor.busy
        errorMessage: editor.noticeIsError ? editor.notice : ""
        onChanged: function(nodes) {
            editor.edit("set-recipe", {layerId: editor.selectedLayer.id, recipe: {effects: nodes}})
        }
    }

    StudioSceneTimeline {
        id: timeline
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 840)
        height: Math.min(editor.height - 48, 660)
        palette: editor.palette
        controls: editor.authoringControls.motion
        tracks: editor.selectedLayer ? editor.selectedLayer.timelines || {} : {}
        repeatedEvents: editor.selectedLayer?.timelineLoops || []
        blurAvailable: editor.selectedLayer?.kind === "image"
        defaultBlur: editor.selectedLayer?.recipe?.effects?.find(effect => effect.type === "blur")?.radius || 0
        referenceWidth: editor.referenceWidth
        referenceHeight: editor.referenceHeight
        reducedMotion: editor.reducedMotion
        busy: editor.busy
        errorMessage: editor.noticeIsError ? editor.notice : ""
        onPreviewRequested: editor.previewMotion()
        onChanged: function(event, frames, repeat) {
            editor.call("studio.scene.transact", {sessionId: editor.snapshot.sessionId,
                operation: "set-timeline", payload: {layerId: editor.selectedLayer.id, event: event, frames: frames, repeat: repeat}},
                function(result) {
                    editor.apply(result)
                    if (timeline.visible) editor.previewMotion()
                })
        }
    }

    ThemedDialog {
        id: checkpointPreview
        objectName: "sceneCheckpointPreviewDialog"
        title: qsTr("Prévia de saves · dados de exemplo")
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 32, 980)
        height: Math.min(editor.height - 32, 670)
        property var compiledView: null
        surfaceColor: editor.surfaceColor
        raisedColor: editor.raisedColor
        borderColor: editor.borderColor
        textColor: editor.textColor
        mutedColor: editor.mutedColor
        accentColor: editor.accentColor
        onOpened: {
            const art = editor.layers.find(layer => layer.kind === "image" && editor.masterUrl(layer.mediaId))
            const capture = art ? editor.masterUrl(art.mediaId) : ""
            previewShelf.setModel({
                state: "ready", checkpoints: true, nextSlot: 4,
                saveAvailable: true, loadAvailable: true, annotationsEditable: true,
                entries: [
                    {slot: 3, checkpointId: "demo-3", timestamp: "2026-12-01T18:42:00",
                     thumbnailUrl: capture, available: true, favorite: true, marker: "boss",
                     note: qsTr("Entrada da fortaleza"), playtimeSeconds: 2520, compatibility: "native"},
                    {slot: 2, checkpointId: "demo-2", timestamp: "2026-12-01T18:19:00",
                     available: true, marker: "discovery", playtimeSeconds: 1140, compatibility: "native"}
                ]
            })
            previewShelf.openGallery("loadState")
            previewShelf.message = ""
            editor.previewMotion()
        }
        onClosed: compiledView = null
        contentItem: LauncherUi.LauncherSaveStateGallery {
            id: previewShelf
            objectName: "sceneCheckpointPreviewShelf"
            gameTitle: qsTr("Meridiano Boreal")
            theme: checkpointPreview.compiledView ? {compiledScene: {views: [checkpointPreview.compiledView]}} : null
            authoringEnabled: true
            accessibility: ({reducedMotion: editor.reducedMotion, visualScale: editor.visualScale})
            onSlotRequested: (action, slot) => {
                message = action === "newCheckpoint" ? qsTr("Prévia da ação Gravar")
                    : qsTr("Prévia da ação Retomar checkpoint %1").arg(slot)
            }
            onAnnotationRequested: (identity, changes) => {
                setModel(Object.assign({}, model, {
                    entries: entries.map(row => row.checkpointId === identity ? Object.assign({}, row, changes) : row)
                }))
            }
            onCloseRequested: checkpointPreview.close()
        }
    }

    ThemedDialog {
        id: playbackPreviewDialog
        objectName: "sceneMediaPreviewDialog"
        title: editor.playbackLibrary?.collection ? qsTr("Prévia · %1").arg(editor.playbackLibrary.collection)
            : editor.playbackLibrary ? qsTr("Prévia com a biblioteca") : qsTr("Prévia audiovisual")
        surfaceColor: editor.surfaceColor
        raisedColor: editor.raisedColor
        borderColor: editor.borderColor
        textColor: editor.textColor
        mutedColor: editor.mutedColor
        accentColor: editor.accentColor
        visualScale: editor.visualScale
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 32, 740)
        height: Math.min(editor.height - 32, 540)
        standardButtons: Dialog.Close
        property bool playing: true
        property int previewSelection: 0
        property var history: []
        property var links: ({})
        property var reference: null
        readonly property bool acceptsIndex: playbackRenderer.hasLetterIndex
            && playbackRenderer.runtimeItems.length > 0
        closePolicy: history.length ? Popup.NoAutoClose : Popup.CloseOnEscape
        readonly property bool hasTracks: playbackRenderer.elements.some(layer => !!layer.playback)
        onAboutToShow: {
            const closeButton = standardButton(Dialog.Close)
            if (closeButton) closeButton.text = qsTr("Fechar")
            playing = true
            previewSound.checked = false
            previewSelection = 0
        }
        onOpened: Qt.callLater(playbackRenderer.resetFocus)
        onClosed: {
            history = []
            reference = null
            links = ({})
            editor.playbackPreview = null
            editor.playbackLibrary = null
        }
        contentItem: ColumnLayout {
            RowLayout {
                Layout.fillWidth: true
                visible: localPlatform.model.length > 0
                ComboBox {
                    id: localPlatform
                    objectName: "sceneLocalLibraryPlatform"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    model: editor.playbackLibrary?.platforms || []
                    textRole: "name"
                    Accessible.name: qsTr("Plataforma da coleção local")
                    currentIndex: model.findIndex(option => option.id === editor.playbackLibrary?.platformId)
                    enabled: !editor.busy
                    onActivated: index => editor.openPlaybackPreview(true, model[index].id, 0)
                }
                Button {
                    objectName: "sceneLocalLibraryPreviousPage"
                    text: qsTr("Página anterior")
                    visible: editor.playbackLibrary?.total > editor.playbackLibrary?.pageSize
                    enabled: !editor.busy && editor.playbackLibrary?.page > 0
                    onClicked: editor.openPlaybackPreview(true, editor.playbackLibrary.platformId,
                                                         editor.playbackLibrary.page - 1)
                }
                Button {
                    objectName: "sceneLocalLibraryNextPage"
                    text: qsTr("Próxima página")
                    visible: editor.playbackLibrary?.total > editor.playbackLibrary?.pageSize
                    enabled: !editor.busy && (editor.playbackLibrary?.page + 1)
                        * editor.playbackLibrary?.pageSize < editor.playbackLibrary?.total
                    onClicked: editor.openPlaybackPreview(true, editor.playbackLibrary.platformId,
                                                         editor.playbackLibrary.page + 1)
                }
            }
            Rectangle {
                id: playbackStage
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: "#101a29"
                clip: true
                Keys.onEscapePressed: event => {
                    if (!playbackPreviewDialog.history.length) {
                        event.accepted = false
                        return
                    }
                    editor.restorePreviewMenu()
                }
                SceneEsdeView {
                    id: playbackRenderer
                    objectName: "sceneMediaPreviewRenderer"
                    anchors.centerIn: parent
                    width: Math.min(playbackStage.width, playbackStage.height * editor.previewRatio)
                    height: width / editor.previewRatio
                    viewData: editor.playbackPreview
                    runtimeModel: ({
                        controllers: editor.playbackControllers,
                        minecraftPlayers: editor.minecraftPreviewPlayers,
                        items: editor.playbackLibrary ? editor.playbackLibrary.items
                            : [{id: "studio-preview-1"}, {id: "studio-preview-2"}],
                        selectedIndex: playbackPreviewDialog.previewSelection,
                        indexGroups: editor.playbackLibrary?.indexGroups,
                        indexOffset: (editor.playbackLibrary?.page || 0) * (editor.playbackLibrary?.pageSize || 0),
                        totalItems: editor.playbackLibrary?.total || 0
                    })
                    interactive: !!editor.playbackLibrary && playbackPreviewDialog.visible
                    mediaPlaybackEnabled: playbackPreviewDialog.visible && playbackPreviewDialog.playing
                    mediaMuted: !previewSound.checked
                    reducedMotion: editor.reducedMotion
                    onItemFocused: function(itemId) {
                        if (!editor.playbackLibrary) return
                        const index = editor.playbackLibrary.items.findIndex(item => String(item.id) === itemId)
                        if (index >= 0) playbackPreviewDialog.previewSelection = index
                    }
                    onItemActivated: editor.openPreviewSelection()
                    onIndexPageRequested: function(index, letter) {
                        const library = editor.playbackLibrary
                        if (library?.pageSize)
                            editor.openPlaybackPreview(true, library.platformId || "",
                                Math.floor(index / library.pageSize), null, {index, letter})
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: {
                    if (!editor.playbackLibrary) return ""
                    const local = editor.playbackLibrary.source === "retrofe-local"
                    if (local && editor.playbackLibrary.state === "unavailable")
                        return qsTr("A coleção local está indisponível. A cena mostra as imagens de reserva.")
                    if (editor.playbackLibrary.collection && editor.playbackLibrary.state === "unavailable")
                        return qsTr("A coleção precisa da fonte RetroFE configurada no atalho de desenvolvimento.")
                    if (editor.playbackLibrary.state === "budget-exceeded")
                        return local ? qsTr("Esta plataforma excede o limite da prévia. Escolha outra plataforma.")
                            : qsTr("A biblioteca excede o limite desta prévia. Use um menu filtrado na Jornada.")
                    const count = playbackRenderer.runtimeItems.length
                    if (editor.playbackLibrary.menu)
                        return count ? "" : qsTr("Nenhum item encontrado neste menu da coleção.")
                    if (count === 0)
                        return editor.playbackLibrary.collection ? qsTr("Nenhum jogo da coleção foi encontrado nesta plataforma.")
                            : local ? qsTr("Nenhuma capa, captura ou vídeo encontrado para os jogos desta plataforma.")
                            : qsTr("Nenhum jogo publicado para a prévia. A cena mostra as imagens de reserva.")
                    if (editor.playbackLibrary.collection) {
                        if (editor.playbackLibrary.total === 1) return qsTr("1 jogo da coleção")
                        if (count === editor.playbackLibrary.total) return qsTr("%1 jogos da coleção").arg(count)
                        return qsTr("%1–%2 de %3 jogos da coleção").arg(editor.playbackLibrary.page
                            * editor.playbackLibrary.pageSize + 1)
                            .arg(editor.playbackLibrary.page * editor.playbackLibrary.pageSize + count)
                            .arg(editor.playbackLibrary.total)
                    }
                    if (local)
                        return qsTr("%1–%2 de %3 jogos com mídia").arg(editor.playbackLibrary.page
                            * editor.playbackLibrary.pageSize + 1)
                            .arg(editor.playbackLibrary.page * editor.playbackLibrary.pageSize + count)
                            .arg(editor.playbackLibrary.total)
                    return editor.playbackLibrary.total > count
                        ? qsTr("%1 de %2 jogos disponíveis nesta prévia").arg(count).arg(editor.playbackLibrary.total) : ""
                }
                color: editor.mutedColor
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                visible: playbackRenderer.renderObservations.some(row =>
                    ["failed", "unavailable", "partial"].includes(row.state))
                color: editor.warningColor
                text: {
                    if (!editor.playbackLibrary)
                        return qsTr("Uma camada ficou sem reprodução completa. Confira o arquivo e a saída de áudio.")
                    if (GraphicsInfo.api === GraphicsInfo.Software && playbackRenderer.elements.some(
                            layer => layer.kind === "video" && layer.binding?.field === "videoUrl" && !layer.source))
                        return qsTr("O modo de renderização por software exibe a imagem de reserva do vídeo.")
                    return qsTr("A mídia da seleção está indisponível ou não reproduziu por completo.")
                }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: playbackPreviewDialog.hasTracks || !!editor.playbackLibrary
                    || playbackPreviewDialog.history.length > 0 || playbackPreviewDialog.acceptsIndex
                Button {
                    objectName: "scenePreviewBack"
                    text: qsTr("Voltar")
                    visible: playbackPreviewDialog.history.length > 0
                    enabled: !editor.busy
                    onClicked: editor.restorePreviewMenu()
                }
                Button {
                    text: playbackPreviewDialog.playing ? qsTr("Parar") : qsTr("Reproduzir")
                    objectName: "sceneMediaTogglePlayback"
                    visible: playbackPreviewDialog.hasTracks
                    onClicked: playbackPreviewDialog.playing = !playbackPreviewDialog.playing
                }
                Button {
                    objectName: "sceneMediaChangeSelection"
                    text: qsTr("Simular mudança de seleção")
                    visible: !editor.playbackLibrary && playbackRenderer.elements.some(layer => layer.playback?.event === "highlightEnter")
                    enabled: playbackPreviewDialog.playing
                    onClicked: playbackPreviewDialog.previewSelection = 1 - playbackPreviewDialog.previewSelection
                }
                Button {
                    objectName: "sceneLibraryPrevious"
                    text: qsTr("Anterior")
                    visible: !!editor.playbackLibrary
                    enabled: playbackRenderer.runtimeItems.length > 1
                    onClicked: playbackRenderer.moveRuntimeItem("left")
                }
                Button {
                    objectName: "sceneLibraryNext"
                    text: qsTr("Próximo")
                    visible: !!editor.playbackLibrary
                    enabled: playbackRenderer.runtimeItems.length > 1
                    onClicked: playbackRenderer.moveRuntimeItem("right")
                }
                Button {
                    objectName: "scenePreviewOpenSelection"
                    text: qsTr("Abrir")
                    visible: !!editor.playbackLibrary?.menu
                    enabled: !editor.busy && !!editor.previewDestination(playbackRenderer.selectedItem)?.sceneId
                    onClicked: editor.openPreviewSelection()
                }
                Button {
                    objectName: "scenePreviousLetter"
                    text: qsTr("Letra anterior")
                    visible: playbackPreviewDialog.acceptsIndex
                    enabled: !editor.busy
                    onClicked: playbackRenderer.jumpLetter(-1)
                }
                Button {
                    objectName: "sceneNextLetter"
                    text: qsTr("Próxima letra")
                    visible: playbackPreviewDialog.acceptsIndex
                    enabled: !editor.busy
                    onClicked: playbackRenderer.jumpLetter(1)
                }
                CheckBox {
                    id: previewSound
                    text: qsTr("Ouvir na prévia")
                    visible: playbackPreviewDialog.hasTracks
                }
            }
        }
    }

    Dialog {
        id: collectionDialog
        objectName: "sceneCollectionDialog"
        title: qsTr("Coleção da cena")
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 32, 456)
        standardButtons: Dialog.Ok | Dialog.Cancel
        onAccepted: editor.edit("set-collection", {name: collectionName.text})
        contentItem: ColumnLayout {
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: qsTr("Use o nome da coleção no RetroFE para pré-visualizar seus jogos. Deixe vazio para usar a biblioteca geral.")
            }
            TextField {
                id: collectionName
                objectName: "sceneCollectionName"
                Layout.fillWidth: true
                maximumLength: 96
                Accessible.name: qsTr("Nome da coleção RetroFE")
            }
        }
    }

    // Fechar com alterações pendentes: salvar, manter no rascunho ou continuar.
    Dialog {
        id: projectPicker
        objectName: "sceneProjectPicker"
        title: qsTr("Abrir projeto de cena")
        modal: true
        anchors.centerIn: parent
        width: Math.min(460, editor.width - 48)
        standardButtons: Dialog.Close
        contentItem: ListView {
            id: projectList
            readonly property real rowHeight: Math.max(40, editor.minimumInteractiveTarget)
            model: editor.savedProjects.includes(editor.initialProjectId) || !editor.initialProjectId
                ? editor.savedProjects : [editor.initialProjectId].concat(editor.savedProjects)
            implicitHeight: Math.min(300, rowHeight * count)
            implicitWidth: 360
            clip: true
            currentIndex: -1
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: Button {
                required property string modelData
                objectName: "sceneProject-" + modelData
                width: projectList.width - 14
                height: projectList.rowHeight
                text: modelData === editor.initialProjectId && !editor.savedProjects.includes(modelData)
                    ? qsTr("Rascunho de trabalho") : modelData.replace(/^org\.steamzero\./, "")
                highlighted: modelData === editor.projectId
                onClicked: {
                    projectPicker.close()
                    editor.chooseProject(modelData)
                }
            }
        }
    }

    Dialog {
        id: closeGuard
        objectName: "sceneCloseGuard"
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 480)
        title: qsTr("Há alterações não salvas")
        closePolicy: Popup.CloseOnEscape
        property string nextProject: ""
        property string nextScene: ""
        function leave(saveFirst) {
            const target = nextProject
            const scene = nextScene
            const complete = function() {
                if (target)
                    editor.open(!scene && !editor.savedProjects.includes(target), target, scene)
                else
                    editor.closeRequested()
            }
            close()
            if (saveFirst) editor.save(complete)
            else complete()
        }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: qsTr("Salve agora ou mantenha as alterações no rascunho. Ele será oferecido na próxima abertura.")
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Button {
                    objectName: "sceneCloseKeepEditing"
                    text: qsTr("Continuar editando")
                    onClicked: closeGuard.close()
                }
                Button {
                    objectName: "sceneCloseKeepDraft"
                    text: closeGuard.nextProject ? qsTr("Manter rascunho") : qsTr("Fechar e manter rascunho")
                    onClicked: closeGuard.leave(false)
                }
                Button {
                    objectName: "sceneCloseSave"
                    text: closeGuard.nextProject ? qsTr("Salvar e trocar") : qsTr("Salvar e fechar")
                    highlighted: true
                    onClicked: closeGuard.leave(true)
                }
            }
        }
    }

    ThemedDialog {
        id: mediaPlacement
        objectName: "sceneMediaPlacement"
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 510)
        padding: 18
        title: qsTr("Como usar esta mídia?")
        surfaceColor: editor.surfaceColor
        raisedColor: editor.raisedColor
        borderColor: editor.borderColor
        textColor: editor.textColor
        mutedColor: editor.mutedColor
        accentColor: editor.accentColor
        visualScale: editor.visualScale
        property var source: null
        property point point: Qt.point(0.5, 0.5)
        property string initialSession: ""
        property string initialScene: ""
        property string layerId: ""
        readonly property bool imageSource: source?.mediaType?.startsWith("image/") === true
        function place(content) {
            if (!source || editor.busy || editor.snapshot?.sessionId !== initialSession
                    || editor.currentScene?.id !== initialScene)
                return
            if (layerId) {
                const action = editor.layers.find(layer => layer.id === layerId)?.content?.action
                editor.edit("set-content", {layerId, content: action
                    ? Object.assign({action: action}, content || {}) : (content || {})})
            } else {
                const payload = {mediaId: source.id, x: point.x, y: point.y}
                if (content) payload.content = content
                editor.edit("drop", payload)
            }
            close()
        }
        onClosed: source = null
        contentItem: ColumnLayout {
            spacing: 10
            Label {
                Layout.fillWidth: true
                text: mediaPlacement.source?.name || ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.bold: true
                color: editor.textColor
            }
            Button {
                objectName: "scenePlaceFixedMedia"
                Layout.fillWidth: true
                Layout.minimumHeight: editor.minimumInteractiveTarget
                text: qsTr("Fixa · usar este original")
                onClicked: mediaPlacement.place(null)
            }
            ComboBox {
                id: placementMode
                objectName: "scenePlaceMediaMode"
                visible: mediaPlacement.imageSource
                Layout.fillWidth: true
                model: [qsTr("Mídia do jogo em foco"), qsTr("Imagem por plataforma"), qsTr("Imagem por horário")]
                Accessible.name: qsTr("Contexto da mídia dinâmica")
            }
            ComboBox {
                id: placementField
                objectName: "scenePlaceMediaField"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                visible: placementMode.currentIndex === 0
                readonly property var fields: mediaPlacement.source?.mediaType?.startsWith("video/")
                    ? ["videoUrl"] : Array.from(editor.contentControls.imageFields || [])
                model: fields.map(editor.contentLabel)
                Accessible.name: qsTr("Fonte dinâmica")
            }
            ComboBox {
                id: placementAlternate
                objectName: "scenePlaceAlternateMedia"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                visible: placementMode.currentIndex > 0
                readonly property var candidates: editor.imageMasters.filter(master =>
                    master.id !== mediaPlacement.source?.id && editor.mediaIssue(master.id) === "")
                readonly property var ids: candidates.map(master => master.id)
                model: candidates.map(master => master.name)
                Accessible.name: qsTr("Imagem alternativa do projeto")
            }
            ComboBox {
                id: placementPlatform
                objectName: "scenePlaceMediaPlatform"
                visible: placementMode.currentIndex === 1
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                model: {
                    const values = editor.snapshot?.assetPlatforms || []
                    const saved = editor.selectedLayer?.content?.platformId
                    return saved && !values.some(row => row.id === saved)
                        ? values.concat([{id: saved, name: saved}]) : values
                }
                textRole: "name"
                valueRole: "id"
                Accessible.name: qsTr("Plataforma de exibição")
            }
            RowLayout {
                visible: placementMode.currentIndex === 2
                Label { text: qsTr("Das"); color: editor.textColor }
                SpinBox { id: placementStart; from: 0; to: 23; Accessible.name: qsTr("Hora inicial") }
                Label { text: qsTr("até"); color: editor.textColor }
                SpinBox { id: placementEnd; from: 0; to: 23; Accessible.name: qsTr("Hora final") }
                Label { text: qsTr("hora local"); color: editor.mutedColor }
            }
            Button {
                objectName: "scenePlaceDynamicMedia"
                Layout.fillWidth: true
                Layout.minimumHeight: editor.minimumInteractiveTarget
                text: qsTr("Dinâmica · vincular à fonte selecionada")
                enabled: placementMode.currentIndex === 0 ? placementField.currentIndex >= 0
                    : placementAlternate.currentIndex >= 0 && (placementMode.currentIndex === 1
                        ? placementPlatform.currentIndex >= 0 : placementStart.value !== placementEnd.value)
                highlighted: true
                onClicked: {
                    if (placementMode.currentIndex === 0) {
                        const field = placementField.fields[placementField.currentIndex]
                        const previous = editor.selectedLayer?.content
                        const content = {field}
                        if (mediaPlacement.layerId && field === "coverUrl" && Number.isInteger(previous?.coverOffset))
                            content.coverOffset = previous.coverOffset
                        mediaPlacement.place(content)
                    } else {
                        const content = {alternateMediaId: placementAlternate.ids[placementAlternate.currentIndex]}
                        if (placementMode.currentIndex === 1)
                            content.platformId = placementPlatform.currentValue
                        else {
                            content.hourStart = placementStart.value
                            content.hourEnd = placementEnd.value
                        }
                        mediaPlacement.place(content)
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: editor.mutedColor
                text: placementMode.currentIndex === 0
                    ? qsTr("Quando a fonte dinâmica estiver vazia, a camada mostra o original escolhido.")
                    : qsTr("A imagem alternativa aparece quando a regra é atendida. Fora dela, a camada mostra o original.")
            }
            Button {
                Layout.alignment: Qt.AlignRight
                text: qsTr("Cancelar")
                onClicked: mediaPlacement.close()
            }
        }
    }

    ThemedDialog {
        id: categoryDialog
        objectName: "sceneAssetCategoryDialog"
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 450)
        padding: 18
        title: qsTr("Categoria da imagem")
        surfaceColor: editor.surfaceColor
        raisedColor: editor.raisedColor
        borderColor: editor.borderColor
        textColor: editor.textColor
        mutedColor: editor.mutedColor
        accentColor: editor.accentColor
        visualScale: editor.visualScale
        property var source: null
        onClosed: source = null
        contentItem: ColumnLayout {
            ComboBox {
                id: categoryPicker
                objectName: "sceneAssetCategoryPicker"
                Layout.fillWidth: true
                readonly property var categories: editor.assetCategories
                    .map(row => row.id).filter(id => !["audio", "video", "font"].includes(id))
                model: categories.map(editor.categoryLabel)
                Accessible.name: qsTr("Categoria da imagem")
            }
            DialogButtonBox {
                standardButtons: DialogButtonBox.Save | DialogButtonBox.Cancel
                onAccepted: {
                    if (categoryDialog.source && categoryPicker.currentIndex >= 0)
                        editor.edit("set-media-category", {
                            mediaId: categoryDialog.source.id, category: categoryPicker.categories[categoryPicker.currentIndex]
                        })
                    categoryDialog.close()
                }
                onRejected: categoryDialog.close()
            }
        }
    }

    ThemedDialog {
        id: mediaRecovery
        objectName: "sceneMediaRecovery"
        modal: true
        anchors.centerIn: parent
        width: Math.min(editor.width - 48, 460)
        padding: 18
        title: qsTr("Restaurar original")
        surfaceColor: editor.surfaceColor
        raisedColor: editor.raisedColor
        borderColor: editor.borderColor
        textColor: editor.textColor
        mutedColor: editor.mutedColor
        accentColor: editor.accentColor
        visualScale: editor.visualScale
        property string sessionId: ""
        property var master: null
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: mediaRecovery.master?.name || ""
                color: editor.textColor
                font.bold: true
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: editor.mutedColor
                text: qsTr("Escolha uma cópia exata do arquivo original. O Studio confere o conteúdo e recupera todas as camadas que usam essa mídia.")
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                Button {
                    Layout.minimumHeight: editor.minimumInteractiveTarget
                    text: qsTr("Cancelar")
                    onClicked: mediaRecovery.close()
                }
                Button {
                    objectName: "sceneChooseMediaRecoveryFile"
                    Layout.minimumHeight: editor.minimumInteractiveTarget
                    text: qsTr("Escolher arquivo…")
                    highlighted: true
                    onClicked: recoveryFile.open()
                }
            }
        }
    }
    FileDialog {
        id: recoveryFile
        objectName: "sceneMediaRecoveryFile"
        title: qsTr("Localizar o arquivo original")
        fileMode: FileDialog.OpenFile
        onAccepted: {
            const session = mediaRecovery.sessionId
            const mediaId = mediaRecovery.master?.id || ""
            mediaRecovery.close()
            if (mediaId !== "") editor.restoreMedia(session, mediaId, selectedFile)
        }
    }

    FileDialog {
        id: photoDialog
        title: qsTr("Trazer mídia")
        fileMode: FileDialog.OpenFiles
        nameFilters: [qsTr("Mídias e fontes (*.png *.jpg *.jpeg *.webp *.wav *.mp4 *.webm *.ttf *.otf)")]
        onAccepted: selectedFiles.forEach(function(url) { editor.importFile(url, "folder") })
    }
    FileDialog {
        id: libraryDialog
        title: qsTr("Escolher da biblioteca canônica")
        fileMode: FileDialog.OpenFiles
        nameFilters: [qsTr("Mídias e fontes (*.png *.jpg *.jpeg *.webp *.wav *.mp4 *.webm *.ttf *.otf)")]
        onAccepted: selectedFiles.forEach(function(url) { editor.importFile(url, "library") })
    }
}
