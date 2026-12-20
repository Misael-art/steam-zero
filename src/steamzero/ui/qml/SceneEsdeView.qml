// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Desenha uma view do IR de cena. Consome SOMENTE o grafo já materializado pela
// engine: nada aqui carrega QML, script ou shader vindo do pacote de tema, e o
// caminho de imagem chega como URI de blob já resolvido e validado no domínio.
//
// O ES-DE descreve posição e tamanho em fração da tela, e `origin` diz qual
// ponto do elemento cai sobre `pos`. Tratar `pos` como canto superior esquerdo
// desalinharia todo elemento centrado — que é a maioria dos que importam.
pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import QtQuick.Window
import "sceneTransform.js" as SceneTransform

Item {
    id: view

    // Uma view do IR: { id, elements: [...] }.
    required property var viewData
    // Elementos que a engine compilou mas este renderizador ainda não desenha.
    property alias unsupportedKinds: view.d_unsupported
    property var d_unsupported: []
    readonly property bool hasLetterIndex: elements.some(element =>
        element.appearance?.indexOverlay === true && element.appearance.visible !== false)
    property string indexLetter: ""
    property real indexOpacity: 0
    readonly property int indexOffset: Number(runtimeModel?.indexOffset || 0)
    signal indexPageRequested(int index, string letter)

    readonly property var elements: viewData && viewData.elements ? viewData.elements : []
    property int localHour: new Date().getHours()
    Timer {
        interval: 15000
        repeat: true
        running: view.visible && view.elements.some(element => Number.isInteger(element.contextualImage?.hourStart))
        onRunningChanged: if (running) view.localHour = new Date().getHours()
        onTriggered: view.localHour = new Date().getHours()
    }
    readonly property string viewId: viewData && viewData.id ? String(viewData.id) : ""
    readonly property var unsupportedTimelines: {
        const out = []
        for (const element of elements) {
            for (const event of Object.keys(element.on || ({}))) {
                if (!view.motionEvents.includes(event) || !view.timeline(element, event))
                    out.push({id: element.id, event: event,
                        reason: qsTr("Evento ou propriedade de movimento sem suporte")})
            }
        }
        return out
    }

    // Eventos de movimento que este renderizador executa. `exit` é a saída da
    // view (RetroFE onExit): toca antes de a superfície trocar de tela.
    // `highlightEnter` é o RetroFE onHighlightEnter: toca quando a seleção
    // muda (playHighlight) e recomeça do estado atual a cada nova seleção.
    // `highlightExit` toca ao deixar o destaque. Se o mesmo elemento também
    // declara a entrada, ela começa quando a saída termina.
    // `menuJumpEnter`/`menuJumpExit` acompanham o índice de letra já existente.
    // `gameEnter` toca quando a ação `play` é aceita. A cena não decide o
    // lançamento. `gameExit` toca quando essa cena volta a ficar visível.
    readonly property var motionEvents: ["enter", "exit", "highlightEnter", "highlightExit",
        "menuJumpEnter", "menuJumpExit", "gameEnter", "gameExit"]
    // Teto da transição de saída: a animação nunca segura a operação de
    // sessão nem o controle do usuário além deste limite.
    property int exitBudgetMs: 1500
    // Cópia de saída: elementos nascem no estado final de entrada, sem animá-la.
    property bool startSettled: false
    property bool mediaPlaybackEnabled: true
    property bool mediaMuted: false
    property string confirmedSelectionKey: String(selectedItem?.journeyRecordId || selectedItem?.id || "")
    property string d_lastConfirmedSelection: ""
    signal selectionAdvanced()
    // Somente a prévia da Cena percorre um evento em um tempo escolhido.
    property int motionPreviewTime: -1
    property string motionPreviewEvent: "enter"
    readonly property bool exiting: d_exiting
    property bool d_exiting: false
    property bool d_gameLaunched: false
    property int d_exitPending: 0
    signal exitFinished(bool completed)

    function entryTimeline(element) { return view.timeline(element, "enter") }

    function timeline(element, eventName) {
        const blocks = element.on && element.on[eventName]
        if (!view.isDrawable(element) || !blocks || typeof blocks !== "object"
                || !Number.isInteger(blocks.length) || blocks.length < 1 || blocks.length > 32)
            return null
        for (let blockIndex = 0; blockIndex < blocks.length; ++blockIndex) {
            const block = blocks[blockIndex]
            const clips = block && block.animations
            if (!block || !Number.isFinite(block.duration) || block.duration < 0
                    || block.duration > 60 || !clips || typeof clips !== "object"
                    || !Number.isInteger(clips.length) || clips.length < 1 || clips.length > 16)
                return null
            const properties = new Set()
            for (let clipIndex = 0; clipIndex < clips.length; ++clipIndex) {
                const clip = clips[clipIndex]
                if (!clip || (!["alpha", "x", "y", "nop"].includes(clip.property)
                        && !(element.origin?.kind === "steamzero-scene-authoring-v2"
                                  && (clip.property === "scale"
                                      || (clip.property === "blur" && element.kind === "image"))))
                        || properties.has(clip.property)
                        || !view.validEndpoint(clip.property, clip.to)
                        || (clip.from !== undefined && !view.validEndpoint(clip.property, clip.from))
                        || (clip.easing !== undefined
                            && !["linear", "easeIn", "easeOut", "easeInOut"].includes(clip.easing)))
                    return null
                properties.add(clip.property)
            }
        }
        return blocks
    }

    function validEndpoint(propertyName, value) {
        if (!Number.isFinite(value)) return false
        if (propertyName === "alpha") return value >= 0 && value <= 1
        if (propertyName === "blur") return value >= 0 && value <= 64
        if (propertyName === "scale") return value >= 0.5 && value <= 2
        return Math.abs(value) <= 8192
    }

    function easedProgress(easing, progress) {
        switch (easing) {
        case "easeIn": return progress * progress
        case "easeOut": return progress * (2 - progress)
        case "easeInOut": return progress < 0.5
            ? 2 * progress * progress : 1 - 2 * (1 - progress) * (1 - progress)
        default: return progress
        }
    }

    function motionValue(from, to, easing, progress) {
        if (progress >= 1) return to
        return from + (to - from) * view.easedProgress(easing, progress)
    }

    function sampleTimeline(element, eventName, timeMs, base) {
        const first = eventName === "enter" ? null : view.timeline(element, "enter")
        const blocks = view.timeline(element, eventName)
        const values = Object.assign({}, base)
        // Exit and highlight previews start from the completed entrance.
        for (const block of first || [])
            for (const clip of block.animations)
                if (clip.property !== "nop") values[clip.property] = clip.to
        let remaining = timeMs
        for (const block of blocks || []) {
            const duration = Math.round(block.duration * 1000)
            const progress = view.reducedMotion || duration === 0 ? 1 : Math.min(1, remaining / duration)
            for (const clip of block.animations) {
                const name = clip.property
                if (name !== "nop")
                    values[name] = view.motionValue(clip.from === undefined ? values[name] : clip.from,
                                                    clip.to, clip.easing, progress)
            }
            if (progress < 1) break
            if (!view.reducedMotion) remaining -= duration
        }
        return values
    }

    // Inicia a saída. Cada elemento com timeline de saída parte do estado atual;
    // a view emite exitFinished(true) quando todos assentam, ou (false) no teto.
    function playExit() {
        if (view.d_exiting)
            return
        let budget = Math.max(0, view.exitBudgetMs)
        view.d_exiting = true
        view.d_exitPending = 0
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader?.startExit && loader.startExit()) {
                view.d_exitPending += 1
                if (loader.authoredMotion)
                    budget = Math.max(budget, Math.min(10000, loader.exitDurationMs) + 100)
            }
        }
        if (view.d_exitPending === 0) {
            Qt.callLater(view.finishExit, true)
            return
        }
        exitBudget.interval = budget
        exitBudget.restart()
    }

    function exitSettled() {
        if (!view.d_exiting) return
        view.d_exitPending -= 1
        if (view.d_exitPending <= 0)
            Qt.callLater(view.finishExit, true)
    }

    function finishExit(completed) {
        if (!view.d_exiting) return
        exitBudget.stop()
        view.d_exiting = false
        view.exitFinished(completed)
    }

    // Nova seleção: toca onHighlightEnter nos elementos que o declaram. Não
    // interfere numa saída em curso; seleção rápida recomeça do estado atual.
    function playHighlight() {
        if (view.d_exiting) return 0
        let started = 0
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader && loader.startHighlight && loader.startHighlight())
                started += 1
        }
        return started
    }

    // Índice alfabético: entrada ao mostrar a letra, saída ao dispensá-la.
    // Não interrompe a saída da view.
    function playMenuJump(entering) {
        if (view.d_exiting) return 0
        const eventName = entering ? "menuJumpEnter" : "menuJumpExit"
        let started = 0
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader && loader.startNamed && loader.startNamed(eventName))
                started += 1
        }
        return started
    }

    // Ação `play` aceita: entrada de jogo do tema. Não espera o emulador nem
    // substitui a saída da view.
    function playGameEnter() {
        if (view.d_exiting) return 0
        let started = 0
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader && loader.startNamed && loader.startNamed("gameEnter"))
                started += 1
        }
        return started
    }

    // Retorno à mesma cena depois de um `play` aceito. Não substitui a saída
    // da view nem espera o emulador.
    function playGameExit() {
        if (view.d_exiting) return 0
        view.d_gameLaunched = false
        let started = 0
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader && loader.startNamed && loader.startNamed("gameExit"))
                started += 1
        }
        return started
    }

    // Navegação durante ou após a saída (retorno à tela): interrompe e devolve a
    // cena ao estado final de entrada.
    function cancelExit() {
        exitBudget.stop()
        view.d_exiting = false
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (loader && loader.abortExit) loader.abortExit()
        }
    }

    Timer {
        id: exitBudget
        repeat: false
        onTriggered: view.finishExit(false)
    }
    function elementAt(index) {
        const loader = elementRepeater.itemAt(index)
        return loader ? loader.item : null
    }
    readonly property var renderObservations: {
        const out = []
        for (let i = 0; i < elementRepeater.count; ++i) {
            const loader = elementRepeater.itemAt(i)
            if (!loader) continue
            const item = loader.item
            let state = !loader.visible || loader.opacity <= 0 ? "hidden"
                : !item || loader.width <= 0 || loader.height <= 0 ? "notDrawn" : "rendered"
            if (state === "rendered" && loader.modelData.kind === "image")
                state = item.sourceStatus === Image.Ready
                    ? (item.effectsDrawn === false ? "partial" : "rendered")
                    : item.sourceStatus === Image.Error ? "decodeFailed" : "loading"
            if (state === "rendered" && loader.modelData.playback)
                state = loader.modelData.kind === "video" && item.ready ? "rendered" : item.playbackState
            if (state === "rendered" && loader.modelData.appearance?.fontId && !item.externalFontReady)
                state = "partial"
            out.push({id: loader.modelData.id, kind: loader.modelData.kind, state: state})
        }
        return out
    }
    readonly property int renderedCount: renderObservations.filter(function(row) {
        return row.state === "rendered"
    }).length

    // Conteúdo publicado pelo dashboard. A cena continua sendo declarativa:
    // este modelo só contém valores já projetados (jogos, mídia e ações), e
    // nunca caminhos arbitrários para QML, scripts ou executáveis.
    property var runtimeModel: ({})
    property bool reducedMotion: false
    property bool highContrast: false

    // A cena pode ser usada como uma superfície interativa sem ganhar regras
    // próprias de catálogo. O IR continua sendo a fonte da geometria; esta
    // camada só percorre os elementos que o IR marcou como dados de interação.
    property bool interactive: false
    property bool activateTitleOnTap: false
    property var sceneActions: ({})
    property bool authoredActionNavigation: false
    property color focusColor: "#13bdf2"
    property int currentFocusIndex: -1
    signal elementFocused(string elementId)
    signal elementActivated(string elementId)
    // Eventos semânticos da biblioteca. A cena não decide o que "Jogar" faz;
    // apenas informa ao shell qual registro sanitizado recebeu foco/ativação.
    signal itemFocused(string itemId)
    signal itemActivated(string itemId)
    signal sceneActionRequested(string eventId)

    property int activeItemIndex: 0

    readonly property var focusableElements: {
        const out = []
        for (let i = 0; i < view.elements.length; ++i) {
            const element = view.elements[i]
            if (view.isFocusable(element)) out.push(element)
        }
        return out
    }

    readonly property string currentFocusId: {
        const element = view.focusableElements[view.currentFocusIndex]
        return element && element.id ? String(element.id) : ""
    }

    // Geometria é obrigatória para desenhar. Um elemento que não declara nem
    // posição nem tamanho não é "elemento na origem em tamanho natural": é
    // elemento cuja geometria mora em algo que não chegou até aqui (variante,
    // include não resolvido). Desenhá-lo mesmo assim inventaria layout, que é
    // o que o IR se recusa a fazer — e na prática cobria a cena com uma arte
    // esticada até a tela inteira.
    function hasGeometry(element) {
        const lay = element.layout
        if (!lay) return false
        // `cropWidth`/`cropHeight` entram porque é assim que o vídeo declara
        // tamanho nos temas medidos; sem eles um vídeo em (0,0) com recorte
        // 0.28x0.33 seria lido como "sem geometria" e sumiria da cena.
        return ["x", "y", "width", "height", "maxWidth", "maxHeight",
                "cropWidth", "cropHeight", "itemWidth", "itemHeight"]
            .some(function(key) { return Number(lay[key]) > 0 })
    }

    // Tipos cuja geometria o tema declara mas cujo CONTEÚDO vem do runtime:
    // a lista de sistemas, o vídeo do jogo, os atalhos do controle. A superfície
    // desenha a estrutura e marca o conteúdo como vindo de dados, em vez de
    // inventar títulos e capas que o tema nunca prometeu.
    readonly property var dataDrivenKinds: ["carousel", "helpSystem", "rating", "badges",
        "systemStatus", "textList", "grid", "gameListInfo", "gameSelector"]

    readonly property var runtimeItems: runtimeModel && runtimeModel.items
        && runtimeModel.items.length !== undefined ? Array.from(runtimeModel.items) : []
    readonly property var selectedItem: view.runtimeItems.length > 0
        && view.activeItemIndex >= 0
        && view.activeItemIndex < view.runtimeItems.length
        ? view.runtimeItems[view.activeItemIndex]
        : (runtimeModel && runtimeModel.selected ? runtimeModel.selected : ({}))

    function syncRuntimeSelection() {
        const raw = runtimeModel && runtimeModel.selectedIndex !== undefined
            ? Number(runtimeModel.selectedIndex) : 0
        const requested = raw === raw ? Math.floor(raw) : 0
        if (view.runtimeItems.length === 0) {
            view.activeItemIndex = 0
            return
        }
        view.activeItemIndex = Math.max(0, Math.min(requested, view.runtimeItems.length - 1))
    }

    function syncConfirmedSelection() {
        // The Launcher briefly waits for the presentation of the new selection.
        // Preserve the previous confirmed identity across that interval.
        if (!view.visible || !view.mediaPlaybackEnabled || view.exiting || view.startSettled
                || view.confirmedSelectionKey === "") return
        const previous = view.d_lastConfirmedSelection
        view.d_lastConfirmedSelection = view.confirmedSelectionKey
        if (previous !== "" && previous !== view.d_lastConfirmedSelection) {
            view.playHighlight()
            view.selectionAdvanced()
        }
    }

    function focusedRuntimeKind() {
        if (view.currentFocusIndex < 0 || view.currentFocusIndex >= view.focusableElements.length)
            return ""
        const element = view.focusableElements[view.currentFocusIndex]
        return element && element.kind ? String(element.kind) : ""
    }

    function moveRuntimeItem(direction) {
        if (view.runtimeItems.length < 2)
            return false
        if (direction !== "left" && direction !== "right")
            return false
        const delta = direction === "left" ? -1 : 1
        let next = view.activeItemIndex + delta
        if (next < 0)
            next = view.runtimeItems.length - 1
        if (next >= view.runtimeItems.length)
            next = 0
        return view.selectRuntimeItem(next)
    }

    function indexGroups() {
        if (Array.isArray(view.runtimeModel.indexGroups))
            return view.runtimeModel.indexGroups
        const groups = []
        view.runtimeItems.forEach((item, index) => {
            const initial = String(item.title || item.name || "").trim().normalize("NFD").charAt(0)
            const letter = /^[0-9]$/.test(initial) || initial.toUpperCase() !== initial.toLowerCase()
                ? initial.toUpperCase().charAt(0) : "#"
            if (!groups.length || groups[groups.length - 1].letter !== letter)
                groups.push({index: index + view.indexOffset, letter})
        })
        return groups
    }

    function jumpLetter(step) {
        if (!view.interactive || !view.hasLetterIndex || !view.runtimeItems.length) return false
        const groups = view.indexGroups()
        if (!groups.length) return false
        view.forceActiveFocus()
        if (groups.length === 1) {
            view.presentLetterIndex(groups[0].letter)
            return true
        }
        const current = view.indexOffset + view.activeItemIndex
        const after = groups.findIndex(group => group.index > current)
        const currentGroup = after < 0 ? groups.length - 1 : Math.max(0, after - 1)
        const target = groups[(currentGroup + step + groups.length) % groups.length]
        const local = target.index - view.indexOffset
        if (local < 0 || local >= view.runtimeItems.length) {
            view.indexPageRequested(target.index, target.letter)
        } else {
            view.selectRuntimeItem(local)
            view.presentLetterIndex(target.letter)
        }
        return true
    }

    function animateIndex(to, duration) {
        if (to === 0 && view.indexLetter)
            view.playMenuJump(false)
        indexFade.stop()
        if (view.reducedMotion) {
            view.indexOpacity = to
            if (to === 0) view.indexLetter = ""
            return
        }
        indexFade.from = view.indexOpacity
        indexFade.to = to
        indexFade.duration = duration
        indexFade.start()
    }

    function presentLetterIndex(letter) {
        view.playMenuJump(true)
        view.indexLetter = letter
        view.animateIndex(1, 60)
        indexHold.restart()
    }

    function dismissLetterIndex() {
        if (!view.indexLetter) return false
        indexHold.stop()
        view.animateIndex(0, 10)
        return true
    }

    function clearLetterIndex() {
        indexHold.stop()
        indexFade.stop()
        view.indexOpacity = 0
        view.indexLetter = ""
    }

    Timer {
        id: indexHold
        interval: 650
        onTriggered: view.animateIndex(0, 280)
    }

    NumberAnimation {
        id: indexFade
        target: view
        property: "indexOpacity"
        onFinished: if (to === 0) view.indexLetter = ""
    }

    function selectRuntimeItem(index) {
        const item = view.runtimeItems[index]
        if (!item) return false
        view.activeItemIndex = index
        if (item && item.id !== undefined)
            view.itemFocused(String(item.id))
        return true
    }

    function coverSlotIndex(offset) {
        const count = view.runtimeItems.length
        // Keep neighbours unique in a short list, preferring the right slot on a tie.
        if (!count || offset < -Math.floor((count - 1) / 2) || offset > Math.floor(count / 2))
            return -1
        return (view.activeItemIndex + offset + count) % count
    }

    function bindingValue(binding, item) {
        if (!binding) return ""
        const source = typeof binding === "string" ? "item" : String(binding.source || "item")
        const field = typeof binding === "string" ? binding : String(binding.field || "")
        if (source === "controllers") {
            const controller = view.controllerFor(field)
            return field.endsWith("Icon") ? controller?.iconUrl || "" : controller?.name || ""
        }
        if (source === "minecraftPlayers") {
            const match = /^minecraftP([1-4])(Name|Avatar)$/.exec(field)
            const players = view.runtimeModel?.minecraftPlayers
            const player = match && Array.isArray(players) ? players[Number(match[1]) - 1] : null
            if (match?.[2] === "Name")
                return typeof player?.name === "string" ? player.name : ""
            const avatar = player?.avatar
            return typeof avatar === "string" && avatar.length <= 4096
                && /^data:image\/png;base64,[A-Za-z0-9+/]+={0,2}$/.test(avatar) ? avatar : ""
        }
        if (source === "scene") {
            if (field === "indexLetter") return view.indexLetter
            if (field === "selectionPosition" && view.runtimeItems.length)
                return qsTr("%1 / %2").arg(view.indexOffset + view.activeItemIndex + 1)
                    .arg(view.runtimeModel.totalItems || view.runtimeItems.length)
            return ""
        }
        const row = source === "system" ? (runtimeModel.system || ({}))
            : source === "status" ? (runtimeModel.status || ({}))
            : source === "actions" ? (runtimeModel.actions || ({}))
            : source === "save" ? (runtimeModel.save || ({}))
            : item || view.selectedItem
        if (!row || !field) return ""
        const value = row[field]
        if (binding.valueType === "string" && typeof value !== "string") return ""
        if (binding.valueType === "integer" && !Number.isInteger(value)) return ""
        return value === undefined || value === null ? "" : value
    }

    function controllerFor(field) {
        const match = /^controllerP([1-8])(Name|Icon)$/.exec(field || "")
        const controllers = view.runtimeModel?.controllers
        return match && Array.isArray(controllers)
            ? controllers.find(row => row.player === Number(match[1])) : null
    }

    function valueFor(element, item) {
        if (!element) return ""
        return view.bindingValue(element.binding, item)
    }

    function textFor(element, item, fallback) {
        if (!element) return fallback || ""
        if (element.text) return String(element.text)
        if (Number.isInteger(element.binding?.titleOffset)) {
            const index = view.coverSlotIndex(element.binding.titleOffset)
            if (index < 0)
                return element.binding.titleOffset === 0 ? String(element.fallbackText || fallback || "") : ""
            item = view.runtimeItems[index]
        }
        const value = view.valueFor(element, item)
        return value === "" || value === undefined
            ? String(element.fallbackText || fallback || "") : String(value)
    }

    function mediaFor(item, role) {
        const row = item || view.selectedItem || ({})
        const order = role === "video" ? ["videoUrl", "heroUrl", "fanartUrl", "coverUrl"]
            : role === "background" ? ["heroUrl", "fanartUrl", "coverUrl", "bannerUrl"]
            : ["coverUrl", "artworkUrl", "bannerUrl"]
        for (let i = 0; i < order.length; ++i) {
            if (row[order[i]]) return String(row[order[i]])
        }
        return ""
    }

    function sourceFor(element, item, role) {
        if (element && element.source) return String(element.source)
        const value = view.valueFor(element, item)
        return value ? String(value) : view.mediaFor(item, role || "cover")
    }

    function contextualImageFor(element, item) {
        const binding = element?.contextualImage
        let uri
        if (binding?.alternateSource !== undefined) {
            if (binding.platformId) {
                if (binding.platformId !== String(item?.platformId || item?.id || ""))
                    return ""
            } else {
                const start = binding.hourStart
                const end = binding.hourEnd
                const inside = start < end ? localHour >= start && localHour < end
                    : localHour >= start || localHour < end
                if (!inside) return ""
            }
            uri = binding.alternateSource
        } else {
            if (Number.isInteger(binding?.coverOffset)) {
                const slot = view.coverSlotIndex(binding.coverOffset)
                item = slot < 0 ? null : view.runtimeItems[slot]
                if (!item) return ""
            }
            uri = view.bindingValue(binding, item)
        }
        return typeof uri === "string"
            && (uri.startsWith("file:///") || uri.startsWith("qrc:/") || uri.startsWith("data:image/"))
            ? uri : ""
    }

    function contextualVideoFor(element) {
        const uri = view.valueFor(element, view.selectedItem)
        return typeof uri === "string" && uri.startsWith("file:///") ? uri : ""
    }

    // Variantes por proporção (cena do Studio): a geometria da proporção mais
    // próxima da view substitui a base 16:9; sem variante, vale a base.
    readonly property var aspectRatios: ({"16:9": 16 / 9, "16:10": 16 / 10, "21:9": 21 / 9})
    readonly property string aspectName: {
        const ratio = view.height > 0 ? view.width / view.height : 16 / 9
        let best = "16:9"
        for (const name in aspectRatios)
            if (Math.abs(aspectRatios[name] - ratio) < Math.abs(aspectRatios[best] - ratio))
                best = name
        return best
    }
    function layoutFor(element) {
        const base = element && element.layout ? element.layout : ({})
        const variant = element && element.variants ? element.variants[view.aspectName] : undefined
        if (variant) return Object.assign({}, base, variant, {transform: variant.transform || null})
        const anchor = element?.origin?.kind === "steamzero-scene-authoring-v2" ? element.anchor : null
        if (!anchor || view.width <= 0 || view.height <= 0 || !(base.width > 0 && base.height > 0))
            return base
        const ratio = view.width / view.height
        // Match the Studio's normalized contain projection, with the chosen
        // point fixed to the equivalent corner, edge or center of the stage.
        let sx = Math.min(1, anchor.referenceAspect / ratio)
        let sy = Math.min(1, ratio / anchor.referenceAspect)
        const minimum = Math.max(1, anchor.minimumSize / (base.width * sx),
                                 anchor.minimumSize / (base.height * sy))
        sx *= minimum
        sy *= minimum
        const layout = Object.assign({}, base, {
            x: anchor.x + (base.x - anchor.x) * sx,
            y: anchor.y + (base.y - anchor.y) * sy,
            width: Math.max(anchor.minimumSize, base.width * sx),
            height: Math.max(anchor.minimumSize, base.height * sy)
        })
        if (base.fontSize !== undefined) layout.fontSize = base.fontSize * sy
        return layout
    }

    function isDrawable(element) {
        if (!view.hasGeometry(element)) return false
        // `visible: false` é escolha do tema, não falha nossa. Contá-lo como
        // desenhado inflaria a fidelidade com um elemento que o próprio tema
        // manda esconder.
        if (element.appearance && element.appearance.visible === false) return false
        // `scope: menu` descreve o elemento COM UM MENU ABERTO. Desenhá-lo na
        // view base empilhava um segundo helpsystem sobre o do tema, com outra
        // posição e outra cor — dois conjuntos de atalhos disputando o rodapé.
        if (element.layout && element.layout.scope === "menu") return false
        if (element.kind === "image")
            return element.contextualImage?.source === "minecraftPlayers"
                ? !!view.contextualImageFor(element, view.selectedItem)
                : !!view.sourceFor(element, view.selectedItem, "cover")
        if (element.kind === "progress") return element.origin?.kind === "steamzero-scene-authoring-v2"
        if (element.kind === "wheel") return !!element.wheel && element.wheel.count > 0
        if (element.kind === "text" || element.kind === "boundText")
            return !!(element.text || element.binding || view.selectedItem)
        if (element.playback && (element.kind === "audio" || element.kind === "video"))
            return true // The track reports unavailable media without trying another resource type.
        if (element.kind === "video")
            return !!(view.sourceFor(element, view.selectedItem, "video") || view.selectedItem)
        return view.dataDrivenKinds.indexOf(element.kind) !== -1
    }

    // Um elemento sem `source` resolvido e sem texto não desenha pixel. Contar
    // separado evita declarar fidelidade a partir do que foi só compilado.
    readonly property int drawnCount: {
        let n = 0
        for (let i = 0; i < elements.length; ++i) {
            if (elements[i].kind !== "audio" && view.isDrawable(elements[i])) n += 1
        }
        return n
    }
    readonly property bool hasPlayableTracks: elements.some(element => element.playback
        && view.isDrawable(element)
        && (element.source || (element.kind === "video" && view.contextualVideoFor(element))))

    // O que a engine compilou e esta superfície não desenhou, com a razão.
    readonly property var notDrawn: {
        const out = []
        for (let i = 0; i < elements.length; ++i) {
            const e = elements[i]
            if (view.isDrawable(e)) continue
            const reason = !view.hasGeometry(e)
                ? "sem geometria declarada"
                : (e.appearance && e.appearance.visible === false)
                    ? "o tema declara invisivel"
                    : (e.layout && e.layout.scope === "menu")
                        ? "escopo 'menu': so aparece com menu aberto"
                    : (["image", "text", "boundText", "video"].indexOf(e.kind) === -1)
                        ? "tipo ainda nao desenhado: " + e.kind
                        : "sem asset resolvido"
            out.push({"id": e.id, "kind": e.kind, "reason": reason})
        }
        return out
    }

    // O ES-DE escreve a cor como `RRGGBBAA`; o QML lê `#AARRGGBB`. Passar a
    // string adiante sem reordenar trocaria o alfa pelo vermelho — um branco
    // opaco `ffffffff` sobreviveria por acaso, e qualquer cor com alfa não.
    function esdeColor(value, fallback) {
        if (typeof value !== "string" || value.length === 0)
            return fallback
        const hex = value.charAt(0) === "#" ? value.slice(1) : value
        if (hex.length === 8)
            return "#" + hex.slice(6, 8) + hex.slice(0, 6)
        if (hex.length === 6)
            return "#" + hex
        return fallback
    }

    function numberOr(container, key, fallback) {
        if (!container) return fallback
        const value = Number(container[key])
        return value === value ? value : fallback
    }

    function isFocusable(element) {
        if (!view.isDrawable(element)) return false
        if (element.selectable === false) return false
        if (element.sceneAction) return view.canRunSceneAction(element.sceneAction)
        if (element.contextualImage?.coverOffset === 0 || element.binding?.titleOffset === 0)
            return !view.authoredActionNavigation && view.runtimeItems.length > 0
        // São os nós que representam conteúdo navegável do runtime. Imagens e
        // textos decorativos continuam fora da tabulação da cena.
        if (element.interactive === true) return true
        return ["carousel", "textList", "grid", "gameSelector"].indexOf(element.kind) !== -1
    }

    function geometryFor(element) {
        const lay = view.layoutFor(element)
        const transformed = element?.origin?.kind === "steamzero-scene-authoring-v2" && lay.transform
        if (transformed || (element && element.on && element.on.enter)) {
            const index = view.elements.findIndex(function(candidate) {
                return candidate.id === element.id
            })
            const node = index >= 0 ? elementRepeater.itemAt(index) : null
            if (node && node.modelData.id === element.id) {
                if (transformed)
                    return SceneTransform.mappedBounds(node, view)
                if (node.entryBlocks)
                    return {x: node.x, y: node.y, width: node.width, height: node.height}
            }
        }
        const fx = view.numberOr(lay, "x", 0)
        const fy = view.numberOr(lay, "y", 0)
        const fw = view.numberOr(lay, "width", 0)
        const fh = view.numberOr(lay, "height", 0)
        const width = fw > 0
            ? fw * view.width
            : (view.numberOr(lay, "maxWidth", 0) || view.numberOr(lay, "cropWidth", 0))
                * view.width
        const height = fh > 0
            ? fh * view.height
            : (view.numberOr(lay, "maxHeight", 0) || view.numberOr(lay, "cropHeight", 0))
                * view.height
        const ox = view.numberOr(lay, "xOrigin", 0)
        const oy = view.numberOr(lay, "yOrigin", 0)
        return {
            "x": fx * view.width - ox * width,
            "y": fy * view.height - oy * height,
            "width": width,
            "height": height
        }
    }

    function focusGeometry(element) {
        return view.geometryFor(element)
    }

    function resetFocus() {
        if (!view.interactive || view.focusableElements.length === 0) {
            view.currentFocusIndex = -1
            if (view.interactive && view.hasLetterIndex)
                view.forceActiveFocus()
            return
        }
        view.currentFocusIndex = 0
        view.forceActiveFocus()
        view.elementFocused(view.currentFocusId)
    }

    function focusCandidate(direction) {
        if (view.currentFocusIndex < 0 || view.currentFocusIndex >= view.focusableElements.length)
            return -1
        const current = view.geometryFor(view.focusableElements[view.currentFocusIndex])
        const cx = current.x + current.width / 2
        const cy = current.y + current.height / 2
        let best = -1
        let bestScore = Number.POSITIVE_INFINITY
        for (let i = 0; i < view.focusableElements.length; ++i) {
            if (i === view.currentFocusIndex) continue
            const candidate = view.geometryFor(view.focusableElements[i])
            const dx = candidate.x + candidate.width / 2 - cx
            const dy = candidate.y + candidate.height / 2 - cy
            let primary
            let secondary
            if (direction === "left" || direction === "right") {
                if (direction === "left" && dx >= 0) continue
                if (direction === "right" && dx <= 0) continue
                primary = Math.abs(dx)
                secondary = Math.abs(dy)
            } else {
                if (direction === "up" && dy >= 0) continue
                if (direction === "down" && dy <= 0) continue
                primary = Math.abs(dy)
                secondary = Math.abs(dx)
            }
            const score = primary * 1000 + secondary
            if (score < bestScore) {
                bestScore = score
                best = i
            }
        }
        return best
    }

    function moveFocus(direction) {
        if (!view.interactive || view.focusableElements.length === 0) return false
        if (view.currentFocusIndex < 0) {
            view.resetFocus()
            return true
        }
        // Um carrossel é um foco único com vários itens. Antes de procurar
        // outro nó geométrico, as setas horizontais percorrem a biblioteca;
        // sem isso a cena parecia navegável, mas o catálogo nunca mudava.
        const focused = view.focusableElements[view.currentFocusIndex]
        if (focused?.binding?.titleOffset === 0 && view.moveRuntimeItem(
                direction === "up" ? "left" : direction === "down" ? "right" : direction))
            return true
        if ((["carousel", "gameSelector", "grid", "textList"].includes(view.focusedRuntimeKind())
                || focused?.contextualImage?.coverOffset === 0)
                && view.moveRuntimeItem(direction))
            return true
        const target = view.focusCandidate(direction)
        if (target < 0) return false
        view.currentFocusIndex = target
        view.forceActiveFocus()
        view.elementFocused(view.currentFocusId)
        return true
    }

    function activateCurrentFocus() {
        if (!view.interactive || view.currentFocusIndex < 0) return false
        const element = view.focusableElements[view.currentFocusIndex]
        if (!element) return false
        if (element.sceneAction) return view.runSceneAction(element.sceneAction)
        view.elementActivated(view.currentFocusId)
        const item = view.selectedItem
        if (item && item.id !== undefined)
            view.itemActivated(String(item.id))
        return true
    }

    function canRunSceneAction(eventId) {
        return ["select", "play", "back", "retry", "open-saves", "open-controllers",
            "open-minecraft", "open-minecraft-participants",
            "checkpoint-new", "checkpoint-resume", "checkpoint-previous", "checkpoint-next",
            "checkpoint-favorite",
            "session-pause", "session-save", "session-load",
            "session-disc", "session-hd-pack", "session-exit", "session-screenshot",
            "session-mute", "session-fast-forward", "session-rewind",
            "session-transmission", "session-record-video", "session-close"].includes(eventId)
            && view.interactive && view.sceneActions[eventId] === true
    }

    function sceneActionLabel(eventId) {
        switch (eventId) {
        case "play": return qsTr("Jogar seleção atual")
        case "back": return qsTr("Voltar na Jornada")
        case "retry": return qsTr("Tentar novamente")
        case "open-saves": return qsTr("Abrir partidas salvas")
        case "open-controllers": return qsTr("Abrir controles")
        case "open-minecraft": return qsTr("Escolher perfil do Minecraft")
        case "open-minecraft-participants": return qsTr("Jogadores do Minecraft")
        case "checkpoint-new": return qsTr("Gravar checkpoint")
        case "checkpoint-resume": return qsTr("Retomar checkpoint")
        case "checkpoint-previous": return qsTr("Checkpoint anterior")
        case "checkpoint-next": return qsTr("Próximo checkpoint")
        case "checkpoint-favorite": return qsTr("Alternar favorito")
        case "session-pause": return qsTr("Pausar ou retomar")
        case "session-save": return qsTr("Gravar save")
        case "session-load": return qsTr("Carregar save")
        case "session-disc": return qsTr("Trocar disco")
        case "session-hd-pack": return qsTr("HD Pack")
        case "session-exit": return qsTr("Sair do jogo")
        case "session-screenshot": return qsTr("Capturar imagem")
        case "session-mute": return qsTr("Silenciar")
        case "session-fast-forward": return qsTr("Avançar rápido")
        case "session-rewind": return qsTr("Rebobinar")
        case "session-transmission": return qsTr("Compartilhar tela")
        case "session-record-video": return qsTr("Gravar vídeo")
        case "session-close": return qsTr("Voltar ao jogo")
        default: return qsTr("Abrir seleção atual")
        }
    }

    function runSceneAction(eventId) {
        if (!view.visible || view.exiting || !view.canRunSceneAction(eventId)) return false
        if (eventId === "play") {
            view.d_gameLaunched = true
            view.playGameEnter()
        }
        view.sceneActionRequested(eventId)
        return true
    }

    onInteractiveChanged: Qt.callLater(view.resetFocus)
    onViewDataChanged: {
        view.clearLetterIndex()
        if (view.visible)
            view.d_gameLaunched = false
    }
    onFocusableElementsChanged: if (view.authoredActionNavigation
                                     && (view.currentFocusIndex < 0 || view.currentFocusIndex >= view.focusableElements.length))
        Qt.callLater(view.resetFocus)
    onRuntimeModelChanged: Qt.callLater(view.syncRuntimeSelection)
    onConfirmedSelectionKeyChanged: Qt.callLater(view.syncConfirmedSelection)
    onMediaPlaybackEnabledChanged: Qt.callLater(view.syncConfirmedSelection)
    onVisibleChanged: {
        Qt.callLater(view.syncConfirmedSelection)
        if (view.visible && view.d_gameLaunched && !view.d_exiting)
            view.playGameExit()
    }
    onViewIdChanged: {
        view.d_lastConfirmedSelection = ""
        Qt.callLater(view.syncConfirmedSelection)
    }
    Component.onCompleted: {
        view.syncRuntimeSelection()
        Qt.callLater(view.syncConfirmedSelection)
        if (view.interactive) Qt.callLater(view.resetFocus)
    }

    focus: view.interactive
    activeFocusOnTab: view.interactive
    Accessible.name: qsTr("Cena do tema")

    Keys.onPressed: function(event) {
        if (!view.interactive) return
        let handled = true
        switch (event.key) {
        case Qt.Key_Left: handled = !view.authoredActionNavigation && view.moveFocus("left"); break
        case Qt.Key_Right: handled = !view.authoredActionNavigation && view.moveFocus("right"); break
        case Qt.Key_Up: handled = view.moveFocus("up"); break
        case Qt.Key_Down: handled = view.moveFocus("down"); break
        case Qt.Key_PageUp: handled = view.jumpLetter(1); break
        case Qt.Key_PageDown: handled = view.jumpLetter(-1); break
        case Qt.Key_Escape: handled = view.dismissLetterIndex(); break
        case Qt.Key_Return:
        case Qt.Key_Enter:
        case Qt.Key_Space: handled = view.activateCurrentFocus() || view.authoredActionNavigation; break
        default: handled = false
        }
        event.accepted = handled
    }

    Repeater {
        id: elementRepeater
        model: view.elements

        delegate: Loader {
            id: node
            required property var modelData

            readonly property var lay: view.layoutFor(modelData)
            readonly property var app: modelData?.appearance ? modelData.appearance : ({})

            readonly property real fx: view.numberOr(lay, "x", 0)
            readonly property real fy: view.numberOr(lay, "y", 0)
            readonly property real fw: view.numberOr(lay, "width", 0)
            readonly property real fh: view.numberOr(lay, "height", 0)
            readonly property real ox: view.numberOr(lay, "xOrigin", 0)
            readonly property real oy: view.numberOr(lay, "yOrigin", 0)
            readonly property bool authoredMotion: modelData?.origin?.kind === "steamzero-scene-authoring-v2"
            // Authored timelines store positions against the 16:9 rectangle.
            // Resolve the origin at paint time so resizing does not restart them.
            readonly property real motionX: authoredMotion ? view.numberOr(modelData.layout, "x", 0) : fx
            readonly property real motionY: authoredMotion ? view.numberOr(modelData.layout, "y", 0) : fy
            readonly property var basis: authoredMotion && lay.transform ? lay.transform : SceneTransform.identity
            readonly property real motionDx: (renderedValue("x", motionX) - motionX) * view.width
            readonly property real motionDy: (renderedValue("y", motionY) - motionY) * view.height

            // Largura zero em `size` significa "derive do conteúdo" no ES-DE,
            // não "invisível": cair para a tela inteira encobriria a cena, e
            // cair para zero apagaria o elemento. Deriva-se do maxSize quando há.
            readonly property real pw: fw > 0
                ? fw * view.width
                : (view.numberOr(lay, "maxWidth", 0)
                   || view.numberOr(lay, "cropWidth", 0)) * view.width
            readonly property real ph: fh > 0
                ? fh * view.height
                : (view.numberOr(lay, "maxHeight", 0)
                   || view.numberOr(lay, "cropHeight", 0)) * view.height

            readonly property var entryBlocks: modelData.on && modelData.on.enter
                ? view.entryTimeline(modelData) : null
            readonly property var exitBlocks: modelData.on && modelData.on.exit
                ? view.timeline(modelData, "exit") : null
            readonly property var highlightBlocks: modelData.on && modelData.on.highlightEnter
                ? view.timeline(modelData, "highlightEnter") : null
            readonly property var highlightExitBlocks: modelData.on && modelData.on.highlightExit
                ? view.timeline(modelData, "highlightExit") : null
            property string phaseEvent: "enter"
            readonly property bool exitPhase: phaseEvent === "exit"
            readonly property var phaseBlocks: view.timeline(modelData, phaseEvent)
            readonly property bool entryVisible: visible && entryBlocks !== null && view.motionPreviewTime < 0
            readonly property bool entryReducedMotion: (entryVisible || phaseEvent !== "enter") && view.reducedMotion
            readonly property real baseBlur: Array.from(app.effects || []).find(
                effect => effect.type === "blur")?.parameters?.radius || 0
            readonly property bool animatedBlur: ["enter", "exit", "highlightEnter", "highlightExit",
                "menuJumpEnter", "menuJumpExit", "gameEnter", "gameExit"].some(eventName =>
                view.timeline(modelData, eventName)?.some(block =>
                    block.animations.some(clip => clip.property === "blur")))
            readonly property bool phaseRepeats: authoredMotion && phaseEvent !== "exit"
                && phaseEvent !== "highlightExit" && phaseEvent !== "menuJumpExit"
                && phaseEvent !== "gameExit"
                && Array.from(modelData.motionLoops || []).includes(phaseEvent)
                && !!phaseBlocks?.some(block => block.duration > 0)
            readonly property int exitDurationMs: (exitBlocks || []).reduce(
                (total, block) => total + Math.round(block.duration * 1000), 0)
            readonly property real baseOpacity: view.numberOr(app, "opacity", 1)
            readonly property var sampledMotion: view.motionPreviewTime >= 0
                ? view.sampleTimeline(modelData, view.motionPreviewEvent, view.motionPreviewTime,
                                      {alpha: baseOpacity, x: motionX, y: motionY, scale: 1, blur: baseBlur}) : null
            property bool entryReady: false
            property int entryIndex: 0
            property real entryProgress: 1
            property var entryValues: ({})
            property var entryFrom: ({})
            property var entryTo: ({})
            property var entryEasing: ({})

            function entryValue(channel, fallback) {
                if (entryTo[channel] !== undefined) {
                    return view.motionValue(entryFrom[channel], entryTo[channel],
                                            entryEasing[channel], entryProgress)
                }
                return entryValues[channel] === undefined ? fallback : entryValues[channel]
            }

            function renderedValue(channel, fallback) {
                return sampledMotion === null ? entryValue(channel, fallback) : sampledMotion[channel]
            }

            // Começa um evento a partir do valor exibido agora (inclusive no
            // meio de outra animação), sem saltar para o fim do bloco corrente.
            function startEvent(eventName, blocks) {
                if (!visible || blocks === null)
                    return false
                entryClock.stop()
                entryValues = {
                    alpha: entryValue("alpha", baseOpacity), x: entryValue("x", motionX),
                    y: entryValue("y", motionY), scale: entryValue("scale", 1),
                    blur: entryValue("blur", baseBlur)}
                entryTo = ({})
                entryProgress = 1
                phaseEvent = eventName
                entryIndex = 0
                advanceEntry()
                return true
            }
            function startExit() {
                if (exitBlocks === null && phaseRepeats) entryClock.stop()
                return startEvent("exit", exitBlocks)
            }
            function startNamed(eventName) {
                if (phaseEvent === "exit" || view.motionEvents.indexOf(eventName) < 0)
                    return false
                const blocks = view.timeline(modelData, eventName)
                return blocks !== null && startEvent(eventName, blocks)
            }
            function startHighlight() {
                if (phaseEvent === "exit")
                    return false
                // Deixa o destaque atual. Sem entrada declarada, a primeira
                // mudança de seleção já é a saída do estado inicial.
                if (highlightExitBlocks !== null && phaseEvent !== "highlightExit"
                        && (phaseEvent === "highlightEnter" || highlightBlocks === null))
                    return startEvent("highlightExit", highlightExitBlocks)
                return highlightBlocks !== null && startEvent("highlightEnter", highlightBlocks)
            }

            function abortExit() {
                if (!exitPhase) return
                phaseEvent = "enter"
                resetEntry()
                settleAll()
            }

            function settleAll() {
                entryClock.stop()
                while (entryIndex < (phaseBlocks ? phaseBlocks.length : 0) || entryProgress < 1) {
                    settleEntry()
                    if (!phaseBlocks || entryIndex >= phaseBlocks.length) break
                    const block = phaseBlocks[entryIndex++]
                    const targets = {}
                    for (const clip of block.animations)
                        if (clip.property !== "nop") targets[clip.property] = clip.to
                    entryTo = targets
                }
                settleEntry()
            }

            function resetEntry() {
                entryClock.stop()
                phaseEvent = "enter"
                entryIndex = 0
                entryValues = {alpha: baseOpacity, x: motionX, y: motionY, scale: 1, blur: baseBlur}
                entryTo = ({})
                if (entryVisible)
                    advanceEntry()
                else
                    entryValues = ({})
            }

            function advanceEntry() {
                const blocks = phaseBlocks
                while (blocks && (phaseEvent !== "enter" || entryVisible) && entryIndex < blocks.length) {
                    const block = blocks[entryIndex++]
                    const starts = {}
                    const targets = {}
                    const curves = {}
                    for (let clipIndex = 0; clipIndex < block.animations.length; ++clipIndex) {
                        const clip = block.animations[clipIndex]
                        const channel = clip.property
                        if (channel === "nop")
                            continue
                        starts[channel] = clip.from === undefined ? entryValues[channel] : clip.from
                        targets[channel] = clip.to
                        curves[channel] = clip.easing
                    }
                    entryFrom = starts
                    entryTo = targets
                    entryEasing = curves
                    if (!view.reducedMotion && block.duration > 0) {
                        entryProgress = 0
                        entryClock.duration = Math.max(1, Math.round(block.duration * 1000))
                        entryClock.start()
                        return
                    }
                    settleEntry()
                }
                if (exitPhase && blocks && entryIndex >= blocks.length)
                    Qt.callLater(view.exitSettled)
                else if (phaseEvent === "highlightExit" && blocks && entryIndex >= blocks.length
                         && highlightBlocks !== null)
                    startEvent("highlightEnter", highlightBlocks)
                else if (phaseRepeats && visible && view.visible && !view.exiting
                         && !view.reducedMotion && !(view.startSettled && phaseEvent === "enter")) {
                    entryIndex = 0
                    advanceEntry()
                }
            }

            function settleEntry() {
                entryValues = Object.assign({}, entryValues, entryTo)
                entryTo = ({})
                entryProgress = 1
            }

            onEntryVisibleChanged: {
                if (entryReady && phaseEvent === "enter") {
                    resetEntry()
                    if (view.startSettled && entryVisible)
                        settleAll()
                }
            }
            onEntryReducedMotionChanged: {
                if (entryReady && entryReducedMotion && entryClock.running) {
                    entryClock.stop()
                    settleEntry()
                    advanceEntry()
                }
            }
            Component.onCompleted: {
                entryReady = true
                if (entryVisible) {
                    resetEntry()
                    if (view.startSettled)
                        settleAll()
                }
            }

            NumberAnimation {
                id: entryClock
                target: node
                property: "entryProgress"
                from: 0
                to: 1
                onFinished: {
                    node.settleEntry()
                    node.advanceEntry()
                }
            }

            x: fx * view.width + basis[0] * motionDx + basis[1] * motionDy - ox * width
            y: fy * view.height + basis[2] * motionDx + basis[3] * motionDy - oy * height
            width: pw > 0 ? pw : implicitWidth
            height: ph > 0 ? ph : implicitHeight
            z: view.numberOr(app, "layer", 0)
            opacity: renderedValue("alpha", baseOpacity) * (app.indexOverlay ? view.indexOpacity : 1)
            scale: renderedValue("scale", 1)
            transform: Matrix4x4 { matrix: SceneTransform.centered(node.basis, node.width, node.height) }
            visible: app.visible !== false
            readonly property bool visualAction: modelData.kind !== "text" && modelData.kind !== "boundText"
                && !!modelData.sceneAction && view.interactive
            Accessible.role: visualAction ? Accessible.Button : Accessible.NoRole
            Accessible.name: visualAction ? String(modelData.name || view.sceneActionLabel(modelData.sceneAction)) : ""
            Accessible.onPressAction: if (visualAction) view.runSceneAction(modelData.sceneAction)
            TapHandler {
                enabled: node.visualAction && view.canRunSceneAction(modelData.sceneAction)
                cursorShape: Qt.PointingHandCursor
                onTapped: view.runSceneAction(modelData.sceneAction)
            }

            sourceComponent: {
                if (!view.isDrawable(modelData))
                    return null
                if (modelData.kind === "image") return imageComponent
                if (modelData.kind === "progress") return progressComponent
                if (modelData.kind === "wheel") return wheelComponent
                if (modelData.kind === "text" || modelData.kind === "boundText") return textComponent
                if (modelData.playback && (modelData.kind === "audio" || modelData.kind === "video"))
                    return authoredTrackComponent
                if (modelData.kind === "video") return videoComponent
                if (modelData.kind === "carousel") return carouselComponent
                if (modelData.kind === "rating") return ratingComponent
                if (modelData.kind === "badges") return badgesComponent
                if (modelData.kind === "systemStatus") return systemStatusComponent
                if (modelData.kind === "textList") return textListComponent
                if (modelData.kind === "grid") return gridComponent
                if (modelData.kind === "gameListInfo") return gameListInfoComponent
                if (modelData.kind === "gameSelector") return gameSelectorComponent
                return helpComponent
            }

            Component {
                id: progressComponent
                ProgressBar {
                    objectName: "sceneLoadingProgress"
                    readonly property var fraction: view.runtimeModel?.status?.progress
                    readonly property bool known: Number.isFinite(fraction) && fraction >= 0 && fraction <= 1
                    indeterminate: !known && !view.reducedMotion
                    value: known ? fraction : 0
                    palette.highlight: view.highContrast ? "#ffffff" : view.esdeColor(app.color, "#64cbec")
                    Accessible.name: qsTr("Carregamento")
                    Accessible.description: String(view.runtimeModel?.status?.stageMessage || "")
                }
            }

            Component {
                id: imageComponent
                Item {
                    id: imageElement
                    readonly property int sourceStatus: artwork.status
                    readonly property int libraryCoverIndex: Number.isInteger(modelData?.contextualImage?.coverOffset)
                        ? view.coverSlotIndex(modelData.contextualImage.coverOffset) : -1
                    TapHandler {
                        enabled: view.interactive && !modelData?.sceneAction
                            && !view.authoredActionNavigation && imageElement.libraryCoverIndex >= 0
                        onTapped: view.selectRuntimeItem(imageElement.libraryCoverIndex)
                    }
                    // Receita nativa (cena do Studio): efeitos allowlisted pelo
                    // renderer compartilhado. O renderer de software do Qt Quick
                    // não executa MultiEffect; a foto original continua visível e
                    // a observação vira "partial" em vez de sucesso.
                    // A lista do IR chega como sequência do Qt, não como Array JS:
                    // Array.isArray seria sempre falso e a receita sumiria calada.
                    readonly property var effects: app.effects && app.effects.length !== undefined
                        ? Array.from(app.effects) : []
                    objectName: "sceneRuntimeImage"
                    readonly property real timelineBlur: node.animatedBlur ? node.renderedValue("blur", node.baseBlur) : -1
                    readonly property bool hasEffects: effects.length > 0 || timelineBlur >= 0
                    readonly property var mask: app.mask
                    readonly property string maskShape: mask ? String(mask.shape) : "none"
                    readonly property real maskRadius: mask ? Number(mask.radius) : 0
                    readonly property bool maskDrawable: GraphicsInfo.api !== GraphicsInfo.Software && !view.highContrast
                    readonly property bool effectsDrawn: (!hasEffects
                        || (effectLoader.status === Loader.Ready && effectLoader.item !== null))
                        && (maskShape === "none" || maskDrawable)
                    // `cover` exato: a foto cobre o slot e o ponto focal (fração da
                    // sobra, como object-position) escolhe o recorte; sem terços.
                    readonly property bool coverMode: lay.tile !== true && app.fit === "cover"
                    clip: coverMode
                    // Com máscara, o SceneMaskEffect (mesmo componente do editor) desenha
                    // este conteúdo; o master não é alterado.
                    Item {
                        id: maskedContent
                        anchors.fill: parent
                        visible: imageMask.status !== Loader.Ready
                    Image {
                        id: artwork
                        objectName: "sceneArtwork"
                        readonly property real coverScale: implicitWidth > 0 && implicitHeight > 0
                            ? Math.max(imageElement.width / implicitWidth, imageElement.height / implicitHeight) : 1
                        width: imageElement.coverMode && implicitWidth > 0 ? implicitWidth * coverScale : imageElement.width
                        height: imageElement.coverMode && implicitHeight > 0 ? implicitHeight * coverScale : imageElement.height
                        x: imageElement.coverMode ? (imageElement.width - width) * (app?.focalX === undefined ? 0.5 : app.focalX) : 0
                        y: imageElement.coverMode ? (imageElement.height - height) * (app?.focalY === undefined ? 0.5 : app.focalY) : 0
                        readonly property string runtimeSource: view.contextualImageFor(modelData, view.selectedItem)
                        property string failedRuntimeSource: ""
                        readonly property bool usesRuntimeSource: runtimeSource !== "" && runtimeSource !== failedRuntimeSource
                        onRuntimeSourceChanged: failedRuntimeSource = ""
                        source: usesRuntimeSource ? runtimeSource
                            : modelData?.contextualImage?.source === "minecraftPlayers" ? ""
                            : view.sourceFor(modelData, view.selectedItem, "cover")
                        cache: modelData?.contextualImage?.source !== "minecraftPlayers"
                        onStatusChanged: if (status === Image.Error && usesRuntimeSource)
                            failedRuntimeSource = runtimeSource
                        // Recorte não destrutivo da receita nativa, em coordenadas do master.
                        readonly property var controllerClip: usesRuntimeSource
                            && modelData?.contextualImage?.source === "controllers"
                            ? view.controllerFor(modelData.contextualImage.field)?.clip : null
                        sourceClipRect: controllerClip ? Qt.rect(controllerClip[0], controllerClip[1],
                            controllerClip[2], controllerClip[3])
                            : !usesRuntimeSource && app?.crop && app.sourceWidth ? Qt.rect(
                            app.crop.left * app.sourceWidth, app.crop.top * app.sourceHeight,
                            (1 - app.crop.left - app.crop.right) * app.sourceWidth,
                            (1 - app.crop.top - app.crop.bottom) * app.sourceHeight) : Qt.rect(0, 0, 0, 0)
                        // `tile` e o resto do IR pedem preenchimento distinto; sem
                        // isto um fundo 1x1 esticaria em vez de repetir.
                        fillMode: lay.tile === true ? Image.Tile
                            : imageElement.coverMode ? Image.Stretch : Image.PreserveAspectFit
                        asynchronous: true
                        smooth: true
                        visible: source.toString().length > 0
                            && (effectLoader.status !== Loader.Ready || effectLoader.item === null)
                        layer.enabled: effectLoader.status === Loader.Ready
                    }
                    Loader {
                        id: effectLoader
                        x: artwork.x; y: artwork.y
                        width: artwork.width; height: artwork.height
                        active: imageElement.hasEffects && GraphicsInfo.api !== GraphicsInfo.Software
                            && !view.highContrast
                        source: active ? "MediaMultiEffectRenderer.qml" : ""
                        onLoaded: {
                            item.sourceItem = artwork
                            item.effects = Qt.binding(function() { return imageElement.effects })
                            item.animatedBlurRadius = Qt.binding(function() { return imageElement.timelineBlur })
                        }
                    }
                    }
                    Loader {
                        id: imageMask
                        anchors.fill: parent
                        active: imageElement.maskShape !== "none" && imageElement.maskDrawable
                        source: active ? "SceneMaskEffect.qml" : ""
                        onLoaded: {
                            item.source = maskedContent
                            item.shape = Qt.binding(function() { return imageElement.maskShape })
                            item.radius = Qt.binding(function() { return imageElement.maskRadius })
                        }
                    }
                    Rectangle {
                        anchors.fill: parent
                        // Sem fonte ou com erro de decode; a foto oculta por estar
                        // sendo desenhada pelo efeito não é arte ausente.
                        visible: artwork.status === Image.Error || artwork.source.toString().length === 0
                        color: view.highContrast ? "#000000" : "#172532"
                        border.color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#5d7182")
                        border.width: view.highContrast ? 2 : 1
                        Text {
                            textFormat: Text.PlainText
                            anchors.centerIn: parent
                            width: parent.width - 12
                            text: qsTr("Arte indisponível")
                            color: view.highContrast ? "#ffffff" : "#b8c7d2"
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                        }
                    }
                }
            }


            // O carrossel é dirigido pelo catálogo real. Quando ele está vazio,
            // a mesma composição permanece legível com slots de fallback.
            Component {
                id: carouselComponent
                Item {
                    readonly property int declaredSlots: Math.max(
                        1, Math.min(12, Math.round(view.numberOr(lay, "maxItemCount", 3))))
                    readonly property int slots: view.runtimeItems.length > 0
                        ? Math.min(12, view.runtimeItems.length) : declaredSlots
                    readonly property real slotW: view.numberOr(lay, "itemWidth", 0.12) * view.width
                    readonly property real slotH: view.numberOr(lay, "itemHeight", 0.18)
                        * view.height
                    readonly property real gap: Math.max(
                        4, view.numberOr(lay, "itemMarginX", 0.01) * view.width)

                    Rectangle {
                        anchors.fill: parent
                        color: view.esdeColor(app.color, "#00000000")
                    }
                    Row {
                        anchors.centerIn: parent
                        spacing: parent.gap
                        Repeater {
                            model: parent.parent.slots
                            delegate: Rectangle {
                                required property int index
                                readonly property var item: view.runtimeItems.length > index
                                    ? view.runtimeItems[index] : ({})
                                width: slotW
                                height: slotH
                                radius: view.numberOr(lay, "imageCornerRadius", 0) * view.width
                                color: view.highContrast ? "#000000" : "#14212e"
                                border.color: view.esdeColor(app.textColor, "#3a4c5e")
                                border.width: index === view.activeItemIndex ? 2 : 1
                                opacity: index === view.activeItemIndex
                                    ? 1 : (view.reducedMotion ? 0.7 : 0.82)
                                scale: index === view.activeItemIndex
                                    ? (view.reducedMotion ? 1 : 1.04) : 1
                                Image {
                                    anchors.fill: parent
                                    anchors.margins: 2
                                    source: view.mediaFor(item, "cover")
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                    cache: true
                                    visible: source.toString().length > 0
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    anchors.centerIn: parent
                                    width: parent.width - 10
                                    text: item.name || item.title || qsTr("Sem capa")
                                    visible: parent.children[0].visible === false
                                    color: view.esdeColor(app.textColor, "#9eabba")
                                    horizontalAlignment: Text.AlignHCenter
                                    elide: Text.ElideRight
                                    wrapMode: Text.Wrap
                                    font.pixelSize: Math.max(
                                        10, view.numberOr(lay, "fontSize", 0.02) * view.height)
                                }
                            }
                        }
                    }
                }
            }

            Component {
                id: authoredTrackComponent
                SceneTrack {
                    id: authoredTrack
                    objectName: "sceneAuthoredTrack"
                    preferredSource: modelData?.kind === "video" ? view.contextualVideoFor(modelData) : ""
                    masterSource: String(modelData?.source || "")
                    audioOnly: modelData?.kind === "audio"
                    hideUntilReady: modelData?.binding?.field === "videoUrl" && !masterSource
                    muted: view.mediaMuted
                    options: modelData?.playback || ({})
                    playbackEnabled: view.mediaPlaybackEnabled && visible && !view.exiting
                        && !view.startSettled && (audioOnly || !view.reducedMotion)
                    Connections {
                        target: view
                        function onSelectionAdvanced() { authoredTrack.triggerSelection() }
                    }

                    Rectangle {
                        anchors.fill: parent
                        visible: !authoredTrack.audioOnly && !authoredTrack.hideUntilReady
                        color: "#101a29"
                        z: -1
                        Text {
                            anchors.centerIn: parent
                            width: Math.max(0, parent.width - 16)
                            horizontalAlignment: Text.AlignHCenter
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: authoredTrack.playbackState === "failed"
                                || authoredTrack.playbackState === "unavailable"
                                ? qsTr("Vídeo indisponível") : String(modelData.name || qsTr("Vídeo"))
                            color: "#c7d5e5"
                        }
                    }
                }
            }

            // O vídeo entra por Loader dinâmico, e não por `import QtMultimedia`
            // no topo: um host sem o módulo faria a CENA INTEIRA falhar ao
            // carregar, e a regra é que falha degrada e nunca trava. Sem o
            // módulo, o quadro fica com a cor declarada e o motivo aparece.
            Component {
                id: videoComponent
                Item {
                    id: videoHost
                    property var player: null
                    readonly property bool multimediaReady: player !== null && player.ready

                    // Fanart/capa continuam visíveis quando QtMultimedia está
                    // ausente ou o vídeo está corrompido. O quadro de erro fica
                    // sobre a arte e explica o estado sem deixar tela preta.
                    Image {
                        anchors.fill: parent
                        source: view.mediaFor(view.selectedItem, "background")
                        fillMode: Image.PreserveAspectCrop
                        asynchronous: true
                        cache: true
                        visible: source.toString().length > 0 && !videoHost.multimediaReady
                        opacity: 0.72
                    }

                    Rectangle {
                        anchors.fill: parent
                        color: view.esdeColor(app.color, "#0b1118")
                        visible: !videoHost.multimediaReady
                        Text {
                            textFormat: Text.PlainText
                            anchors.centerIn: parent
                            text: videoHost.player === null
                                ? qsTr("vídeo indisponível")
                                : qsTr("vídeo não reproduziu")
                            color: "#9eabba"
                            font.pixelSize: 12
                        }
                    }

                    Component.onCompleted: {
                        // `ready` observa a REPRODUCAO, nao a criacao do objeto:
                        // marcar pronto so porque o componente instanciou fazia o
                        // quadro degradado nunca aparecer, e uma falha silenciosa
                        // virava retangulo em branco sem explicacao nenhuma.
                        // A fonte vem do id da raiz. MediaPlayer nao e item visual,
                        // entao o encadeamento por hierarquia nao resolve para o Item
                        // que o contem: a fonte ficava vazia e o video nunca
                        // carregava, com o quadro degradado dizendo a verdade sobre um
                        // defeito que era nosso, nao do host.
                        const source = 'import QtQuick; import QtMultimedia; Item {'
                            + ' id: root; property url clip;'
                            + ' readonly property bool ready: mp.error === MediaPlayer.NoError'
                            + ' && mp.mediaStatus >= MediaPlayer.LoadedMedia;'
                            + ' anchors.fill: parent;'
                            + ' MediaPlayer { id: mp; source: root.clip; loops: MediaPlayer.Infinite;'
                            + ' videoOutput: out; Component.onCompleted: play() }'
                            + ' VideoOutput { id: out; anchors.fill: parent;'
                            + ' fillMode: VideoOutput.PreserveAspectCrop } }'
                        try {
                            const item = Qt.createQmlObject(source, videoHost, "esdeVideo")
                            item.clip = view.sourceFor(modelData, view.selectedItem, "video")
                            videoHost.player = item
                        } catch (error) {
                            // Sem QtMultimedia: o quadro degradado acima fica.
                            videoHost.player = null
                        }
                    }
                }
            }

            // Os atalhos vêm do runtime (quais botões valem naquela tela), então
            // a superfície desenha as ENTRADAS com o espaçamento e a cor do tema
            // e marca o conteúdo como dado. Escrever "A: Selecionar" aqui seria
            // afirmar um mapeamento que o tema não declara.
            Component {
                id: helpComponent
                Row {
                    spacing: Math.max(6, view.numberOr(lay, "entrySpacing", 0.01) * view.width)
                    Repeater {
                        model: view.runtimeModel && Array.isArray(view.runtimeModel.actions)
                            && view.runtimeModel.actions.length > 0
                            ? view.runtimeModel.actions : [qsTr("Selecionar"), qsTr("Detalhes"), qsTr("Jogar")]
                        delegate: Row {
                            required property var modelData
                            spacing: Math.max(
                                3, view.numberOr(lay, "iconTextSpacing", 0.004) * view.width)
                            Rectangle {
                                width: helpText.font.pixelSize
                                height: width
                                radius: width / 2
                                color: view.esdeColor(app.iconColor, "#cccccc")
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                textFormat: Text.PlainText
                                id: helpText
                                text: String(modelData)
                                color: view.esdeColor(app.textColor, "#cccccc")
                                font.pixelSize: Math.max(
                                    10, view.numberOr(lay, "fontSize", 0.03) * view.height
                                        * view.numberOr(lay, "entryRelativeScale", 1))
                            }
                        }
                    }
                }
            }

            Component {
                id: wheelComponent
                // Wheel da Cena do Studio: os estados já vêm resolvidos pela
                // Theme Engine; a seleção do runtime escolhe o estado.
                SceneWheelView {
                    wheel: modelData.wheel
                    selected: view.interactive ? view.activeItemIndex
                        : (modelData.wheel && modelData.wheel.selected !== undefined ? modelData.wheel.selected : 0)
                    reducedMotion: view.reducedMotion
                    highContrast: view.highContrast
                }
            }

            Component {
                id: textComponent
                Text {
                    id: textElement
                    objectName: "sceneRuntimeText"
                    readonly property bool externalFontReady: runtimeFont.ready
                    readonly property int titleSlotIndex: Number.isInteger(modelData?.binding?.titleOffset)
                        ? view.coverSlotIndex(modelData.binding.titleOffset) : -1
                    readonly property bool action: !!modelData?.sceneAction
                    readonly property bool available: action && view.canRunSceneAction(modelData.sceneAction)
                    readonly property string actionLabel: view.sceneActionLabel(modelData.sceneAction)
                    textFormat: Text.PlainText
                    text: view.textFor(modelData, view.selectedItem,
                                       action ? actionLabel : (modelData?.binding ? qsTr("Sem dados") : ""))
                    color: view.highContrast ? "#ffffff" : view.esdeColor(app.color, "#e8eef6")
                    font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.035)
                                                 * view.height)
                    SceneFont {
                        id: runtimeFont
                        masterSource: node.authoredMotion ? String(app.fontSource || "") : ""
                        fallbackBold: app.weight === "bold"
                        fallbackFamily: app.family === "serif" ? "serif" : app.family === "mono" ? "monospace"
                            : app.family === "sans" ? "sans-serif" : ""
                    }
                    font.family: runtimeFont.resolvedFamily
                    font.styleName: runtimeFont.resolvedStyle
                    font.weight: runtimeFont.resolvedWeight
                    horizontalAlignment: app.align === "center" ? Text.AlignHCenter
                        : app.align === "right" ? Text.AlignRight : Text.AlignLeft
                    wrapMode: app.wrap === true ? Text.WordWrap : Text.NoWrap
                    elide: Text.ElideRight
                    verticalAlignment: Text.AlignVCenter
                    leftPadding: action ? 8 : 0
                    rightPadding: action ? 8 : 0
                    Accessible.role: action ? Accessible.Button : Accessible.StaticText
                    Accessible.name: text
                    Accessible.description: !action ? "" : available ? actionLabel : qsTr("Ação indisponível neste contexto")
                    Accessible.onPressAction: view.runSceneAction(modelData.sceneAction)
                    Rectangle {
                        anchors.fill: parent
                        z: -1
                        visible: textElement.action
                        color: view.highContrast ? "#000000" : "#233749"
                        border.color: textElement.available ? view.focusColor : "#8392a1"
                        radius: 4
                    }
                    TapHandler {
                        enabled: textElement.available || (view.interactive && !view.authoredActionNavigation
                            && textElement.titleSlotIndex >= 0)
                        onTapped: {
                            if (textElement.available)
                                view.runSceneAction(modelData.sceneAction)
                            else if (view.selectRuntimeItem(textElement.titleSlotIndex)
                                     && view.activateTitleOnTap)
                                view.itemActivated(String(view.selectedItem.id))
                        }
                    }
                }
            }

            Component {
                id: ratingComponent
                Row {
                    spacing: 3
                    Text {
                        textFormat: Text.PlainText
                        text: "★"
                        color: view.esdeColor(app.color, "#f4c542")
                        font.pixelSize: Math.max(12, view.numberOr(lay, "fontSize", 0.03) * view.height)
                    }
                    Text {
                        textFormat: Text.PlainText
                        text: view.selectedItem.rating || view.selectedItem.score || qsTr("Sem avaliação")
                        color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#e8eef6")
                        font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.03) * view.height)
                    }
                }
            }

            Component {
                id: badgesComponent
                Row {
                    spacing: 6
                    Repeater {
                        model: view.selectedItem.badges && view.selectedItem.badges.length
                            ? view.selectedItem.badges : [qsTr("Sem selo")]
                        delegate: Rectangle {
                            required property var modelData
                            implicitWidth: badgeText.implicitWidth + 14
                            implicitHeight: badgeText.implicitHeight + 8
                            color: view.highContrast ? "#000000" : view.esdeColor(app.color, "#304354")
                            border.color: view.esdeColor(app.textColor, "#8aa1b4")
                            border.width: 1
                            radius: 4
                            Text {
                                textFormat: Text.PlainText
                                id: badgeText
                                anchors.centerIn: parent
                                text: String(modelData)
                                color: "#ffffff"
                                font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.02) * view.height)
                            }
                        }
                    }
                }
            }

            Component {
                id: systemStatusComponent
                Text {
                    textFormat: Text.PlainText
                    text: view.runtimeModel.status && view.runtimeModel.status.label
                        ? String(view.runtimeModel.status.label) : qsTr("Estado indisponível")
                    color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#e8eef6")
                    font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.025) * view.height)
                    elide: Text.ElideRight
                }
            }

            Component {
                id: textListComponent
                Column {
                    spacing: 4
                    Repeater {
                        model: view.runtimeItems.length > 0 ? view.runtimeItems : [({})]
                        delegate: Text {
                            required property var modelData
                            text: modelData.name || modelData.title || qsTr("Sem título")
                            color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#e8eef6")
                            font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.025) * view.height)
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            Component {
                id: gridComponent
                Grid {
                    columns: Math.max(1, Math.round(view.numberOr(lay, "columns", 4)))
                    spacing: Math.max(4, view.numberOr(lay, "itemMarginX", 0.01) * view.width)
                    Repeater {
                        model: view.runtimeItems
                        delegate: Rectangle {
                            required property var modelData
                            width: view.numberOr(lay, "itemWidth", 0.12) * view.width
                            height: view.numberOr(lay, "itemHeight", 0.18) * view.height
                            color: view.highContrast ? "#000000" : "#172532"
                            border.color: view.esdeColor(app.textColor, "#5d7182")
                            Image {
                                anchors.fill: parent
                                anchors.margins: 2
                                source: view.mediaFor(modelData, "cover")
                                fillMode: Image.PreserveAspectFit
                                visible: source.toString().length > 0
                            }
                            Text {
                                textFormat: Text.PlainText
                                anchors.centerIn: parent
                                text: modelData.name || modelData.title || qsTr("Sem capa")
                                visible: parent.children[0].visible === false
                                color: "#ffffff"
                                width: parent.width - 8
                                horizontalAlignment: Text.AlignHCenter
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }

            Component {
                id: gameListInfoComponent
                Column {
                    spacing: 5
                    Repeater {
                        model: [view.selectedItem.name || view.selectedItem.title || qsTr("Jogo sem título"),
                            view.selectedItem.genre || "", view.selectedItem.year || ""]
                        delegate: Text {
                            required property var modelData
                            visible: String(modelData).length > 0
                            text: String(modelData)
                            color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#e8eef6")
                            font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.025) * view.height)
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            Component {
                id: gameSelectorComponent
                Text {
                    textFormat: Text.PlainText
                    text: view.selectedItem.name || view.selectedItem.title || qsTr("Selecione um jogo")
                    color: view.highContrast ? "#ffffff" : view.esdeColor(app.textColor, "#e8eef6")
                    font.pixelSize: Math.max(10, view.numberOr(lay, "fontSize", 0.03) * view.height)
                    elide: Text.ElideRight
                }
            }
        }
    }

    // O anel é um elemento da cena, não um overlay do painel. Assim a mesma
    // geometria declarada pelo tema continua governando o foco visível.
    SceneFocusRing {
        id: sceneFocusRing
        z: 100000
        model: {
            const element = view.focusableElements[view.currentFocusIndex]
            const rect = element ? view.focusGeometry(element) : ({})
            return {
                "id": element && element.id ? "focus-" + String(element.id) : "scene-focus-ring",
                "x": rect.x || 0,
                "y": rect.y || 0,
                "width": rect.width || 0,
                "height": rect.height || 0,
                "visible": view.interactive && !!element && (rect.width || 0) > 0
                    && (rect.height || 0) > 0,
                "color": view.focusColor,
                "borderWidth": 3
            }
        }
    }
}
