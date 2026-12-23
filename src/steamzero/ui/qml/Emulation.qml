// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window
import "readiness.js" as Readiness
import "sizes.js" as Sizes

Item {
    id: page

    required property var emulation
    required property color backgroundColor
    required property color sidebarColor
    required property color surfaceColor
    required property color raisedColor
    required property color borderColor
    required property color textColor
    required property color mutedColor
    required property color cyanColor
    required property color cyanDarkColor
    required property color greenColor
    required property color amberColor
    required property color redColor

    signal actionRequested(var action)
    signal componentActionRequested(var component)
    signal systemRequested()
    signal minecraftComponentActionRequested(var row)
    signal minecraftAddProfile(string componentId)
    signal minecraftOpenProfile(string componentId, string profileId)
    signal minecraftPollPreparation(string componentId, string jobId, bool retryOpening)
    signal minecraftLoadControls(string componentId, string profileId, string profileName)
    signal minecraftLoadMatchDiagnostics(int requestId)
    signal minecraftSaveControls(string componentId, string profileId, var controls)
    signal robloxRequested(string actionId, var payload)

    property bool globalManagementActive: true
    property string servicePlatformId: ""
    property var minecraftComponents: []
    property var robloxView: ({"favorites": [], "canOpenPage": false})
    property string robloxLinkDraft: ""
    property bool robloxPending: false
    property real visualScale: 1.0
    property int platformIndex: 0
    property int scopeIndex: 0
    property int areaIndex: 0
    property int emulatorIndex: 0
    property int gameIndex: 0
    property string synchronizedPlatformId: ""
    property var pendingAction: null
    property string pendingPath: ""
    property string gameSearchText: ""
    property string gameSortKey: "name"
    property bool gameSortAscending: true
    property bool gameDetailsOpen: false
    property string selectedGameId: ""
    property string pendingEmulatorGameId: ""
    property string pendingEmulatorId: ""
    property string steamUserId: ""
    property string expandedRetroPresetId: ""
    property int gameWindowSize: 60
    property var localActionMessages: ({})
    property bool reducedMotion: false
    property Item gameDetailsInvoker: null
    readonly property bool compactLayout: width <= 1296 || height <= 720
    readonly property bool ultrawideLayout: width >= 1900
    readonly property int responsiveGutter: compactLayout ? 12 : 22
    readonly property int minimumTouchTarget: 48
    readonly property int bottomSafeInset: minimumTouchTarget + responsiveGutter
    readonly property int motionDuration: reducedMotion ? 0 : 180

    // Mesma regra de Main.qml: o texto sobre ciano escuro precisa escolher entre
    // textColor e backgroundColor, pois textColor é escuro no tema claro.
    function _channelLuminance(value) {
        return value <= 0.03928 ? value / 12.92
                                : Math.pow((value + 0.055) / 1.055, 2.4)
    }

    function _relativeLuminance(value: color): real {
        return 0.2126 * _channelLuminance(value.r)
             + 0.7152 * _channelLuminance(value.g)
             + 0.0722 * _channelLuminance(value.b)
    }

    function _contrastRatio(first: color, second: color): real {
        const a = _relativeLuminance(first)
        const b = _relativeLuminance(second)
        return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
    }

    // Mantém a cor preferida (estado, legenda) quando ela já é legível sobre a
    // superfície; as tintas de prontidão são escuras fixas e o verde do tema
    // claro some sobre elas.
    function _readableOn(preferred: color, surface: color): color {
        return _contrastRatio(preferred, surface) >= 4.5 ? preferred : _contrastTextColor(surface)
    }

    function _contrastTextColor(surface: color): color {
        return _contrastRatio(textColor, surface)
            >= _contrastRatio(backgroundColor, surface)
            ? textColor : backgroundColor
    }

    function scaledTextSize(value) {
        return Math.max(1, Math.round(Number(value) * visualScale))
    }
    readonly property int contentMaxWidth: ultrawideLayout ? 1400 : 1800
    readonly property bool servicePlatformActive: servicePlatformId !== ""
    readonly property bool technicalPlatformActive: !globalManagementActive && !servicePlatformActive
    readonly property bool showAreaSidebar: technicalPlatformActive && !isGameLibrary() && !compactLayout
    readonly property bool showContextPanel: technicalPlatformActive && (isGameLibrary()
        ? gameDetailsOpen && !compactLayout && width >= 900
        : !compactLayout && width >= 1500)
    property alias compactPrimaryActionControl: compactPrimaryAction
    property alias libraryListControl: contentScroll
    property alias gameDetailsControl: contextPanel
    readonly property var gameSearchControl: compactLayout
        ? compactGameSearchField : gameSearchField
    property alias gamePanelScrollControl: gamePanelScroll
    property alias gameDetailsCloseControl: gameDetailsCloseButton
    property alias scopeControlRepeater: scopeRepeater
    property alias compactAreaControl: compactAreaPicker
    property alias platformControl: platformPicker
    property alias compactGameRepeaterControl: compactGameRepeater
    property alias compactSortControl: compactSortPicker
    property alias contentScrollControl: contentScroll
    property alias cardsRepeaterControl: cardsRepeater
    property alias minecraftRows: minecraftServiceRows

    readonly property var defaultAreas: [
        {"id": "overview", "label": qsTr("Visão geral"), "iconKey": "view-dashboard"},
        {"id": "keysFirmware", "label": qsTr("Requisitos"), "iconKey": "document-encrypt"},
        {"id": "updatesDlc", "label": qsTr("Conteúdo adicional"), "iconKey": "download"},
        {"id": "modsCheats", "label": qsTr("Mods e extras"), "iconKey": "extension"},
        {"id": "graphicsPerformance", "label": qsTr("Gráficos e fluidez"), "iconKey": "video-display"},
        {"id": "controls", "label": qsTr("Controles"), "iconKey": "input-gaming"},
        {"id": "saves", "label": qsTr("Saves"), "iconKey": "document-save"},
        {"id": "shaderCache", "label": qsTr("Cache gráfico"), "iconKey": "applications-graphics"},
        {"id": "media", "label": qsTr("Mídia"), "iconKey": "image-x-generic"},
        {"id": "storage", "label": qsTr("Armazenamento"), "iconKey": "drive-harddisk"},
        {"id": "advanced", "label": qsTr("Avançado"), "iconKey": "configure"}
    ]
    readonly property var defaultScopes: [
        {"id": "global", "label": qsTr("Global"), "iconKey": "globe",
         "enabled": true, "reason": null},
        {"id": "emulator", "label": qsTr("Emulador"), "iconKey": "applications-games",
         "enabled": true, "reason": null},
        {"id": "game", "label": qsTr("Por jogo"), "iconKey": "media-playback-start",
         "enabled": true, "reason": null},
        {"id": "handheld", "label": qsTr("Portátil"), "iconKey": "computer-laptop",
         "enabled": true, "reason": null},
        {"id": "dock", "label": qsTr("Dock"), "iconKey": "video-display",
         "enabled": true, "reason": null}
    ]
    readonly property var platforms: emulation && emulation.platforms
        && emulation.platforms.length > 0 ? emulation.platforms : []
    readonly property var globalManagement: emulation && emulation.globalManagement
        ? emulation.globalManagement : ({
            "id": "emulation-global",
            "name": qsTr("Gestão geral"),
            "iconKey": "applications-games",
            "state": platforms.length > 0 ? "unverified" : "unavailable",
            "statusLabel": qsTr("Visão consolidada das plataformas"),
            "technicalPlatformCount": platforms.length,
            "editorialDestinationCount": platforms.length > 0 ? platforms.length + 1 : 0,
            "editorialExperienceCount": canonicalExperiences.length,
            "editorialSource": {"id": "steam", "name": "Steam",
                "detail": qsTr("Origem editorial adicional; não é plataforma técnica.")},
            "platformCards": [],
            "emulators": [],
            "directories": [],
            "mediaProviders": []
        })
    readonly property var servicePlatforms: [
        {
            "id": "minecraft",
            "name": qsTr("Minecraft"),
            "iconKey": "applications-games",
            "detail": qsTr("Java e Bedrock · contas, controles e diagnóstico")
        },
        {
            "id": "roblox",
            "name": qsTr("Roblox"),
            "iconKey": "applications-games",
            "detail": qsTr("Favoritos públicos · página ou cliente")
        }
    ]
    readonly property var selectedService: {
        const match = servicePlatforms.find(function(item) {
            return item.id === servicePlatformId
        })
        return match || ({})
    }
    readonly property var platformChoices: [{
        "id": "emulation-global",
        "name": globalManagement.name,
        "iconKey": globalManagement.iconKey
    }].concat(platforms).concat(servicePlatforms)
    // Fonte canônica para navegação e identidade do tema. `platforms` permanece
    // o read model operacional até cada experiência concluir sua certificação.
    readonly property var canonicalExperiences: emulation && emulation.canonicalExperiences
        && emulation.canonicalExperiences.length > 0 ? emulation.canonicalExperiences : []
    readonly property var retroExperience: emulation && emulation.retroExperience
        ? emulation.retroExperience : ({"presets": []})
    readonly property var selectedPlatform: platforms.length > 0
        && platformIndex < platforms.length ? platforms[platformIndex] : ({
            "id": "unavailable",
            "name": qsTr("Plataformas indisponíveis"),
            "shortName": qsTr("Emulação"),
            "iconKey": "applications-games",
            "state": "unavailable",
            "statusLabel": qsTr("Aguardando catálogo de plataformas"),
            "scopes": defaultScopes,
            "areas": defaultAreas,
            "readiness": Readiness.notInspected(
                qsTr("Verificação ainda não disponível"),
                qsTr("A bridge local ainda não publicou o catálogo de plataformas."),
                null,
                [qsTr("Backend de emulação ainda não conectado")]),
            "emulators": [],
            "games": []
        })
    readonly property var headerContext: servicePlatformActive
        ? selectedService : globalManagementActive ? globalManagement : selectedPlatform
    readonly property var scopes: selectedPlatform.scopes && selectedPlatform.scopes.length > 0
        ? selectedPlatform.scopes : defaultScopes
    readonly property var areas: selectedPlatform.areas && selectedPlatform.areas.length > 0
        ? selectedPlatform.areas : defaultAreas
    readonly property var emulators: selectedPlatform.emulators || []
    readonly property var games: selectedPlatform.games || []
    readonly property var globalSettings: selectedPlatform.globalSettings || ({})
    readonly property var runtimeProfiles: selectedPlatform.runtimeProfiles || ({})
    readonly property int emulatorMaintenanceCount: emulatorMaintenanceRepeater.count
    readonly property var selectedEmulator: emulators.length > 0 && emulatorIndex < emulators.length
        ? emulators[emulatorIndex] : ({
            "id": "", "name": qsTr("Nenhum emulador verificado"), "state": "unsupported",
            "statusLabel": qsTr("Indisponível")
        })
    readonly property var emptyGame: ({
            "id": "", "titleId": "", "name": qsTr("Nenhum jogo detectado"),
            "state": "empty", "statusLabel": qsTr("Biblioteca vazia")
        })
    readonly property var selectedGame: games.length > 0 && gameIndex < games.length
        && games[gameIndex] ? games[gameIndex] : emptyGame
    readonly property var filteredGameRows: filteredGames()
    readonly property var visibleGameRows: filteredGameRows.slice(0, gameWindowSize)
    readonly property int renderedGameCount:
        compactGameRepeater.count + desktopGameRepeater.count
    readonly property var selectedArea: areas.length > 0 && areaIndex < areas.length
        ? areas[areaIndex] : defaultAreas[0]
    readonly property var readiness: Readiness.normalize(selectedPlatform.readiness,
        Readiness.notInspected(qsTr("Verificando plataforma"),
            qsTr("Nenhuma mudança será feita durante a verificação."), null, []))
    readonly property var areaData: {
        const allData = selectedPlatform.areaData || {}
        return allData[selectedArea.id] || {}
    }

    function normalizedIndex(index, rows) {
        return rows.length > 0 ? Math.max(0, Math.min(index, rows.length - 1)) : 0
    }

    function publishedPrimaryEmulatorIndex() {
        const primary = selectedPlatform.primaryEmulator || ({})
        const primaryId = String(primary.id || selectedPlatform.defaultEmulatorId || "")
        const published = emulators.findIndex(function(item) {
            return String(item.id || "") === primaryId
        })
        if (published >= 0)
            return published
        const installed = emulators.findIndex(function(item) {
            return item.installState === "installed"
                || item.installState === "degraded"
                || item.state === "installed" || item.state === "ready"
        })
        return installed >= 0 ? installed : normalizedIndex(emulatorIndex, emulators)
    }

    function gameArtwork(game) {
        if (!game)
            return selectedPlatform.fallbackArtworkAsset || ""
        return game.coverUrl || game.bannerAsset || game.fallbackArtworkUrl
            || selectedPlatform.fallbackArtworkAsset || ""
    }

    function platformContentFilters() {
        const media = selectedPlatform.media || ({})
        const extensions = media.extensions || []
        if (extensions.length === 0)
            return [qsTr("Todos os arquivos (*)")]
        const patterns = extensions.map(function(extension) {
            return "*." + String(extension)
        }).join(" ")
        return [
            qsTr("Conteúdo %1 (%2)").arg(selectedPlatform.shortName || selectedPlatform.name)
                .arg(patterns),
            qsTr("Todos os arquivos (*)")
        ]
    }

    function resetContext() {
        scopeIndex = 0
        areaIndex = 0
        emulatorIndex = 0
        gameIndex = 0
    }

    function syncPublishedSelection() {
        const platformId = String(selectedPlatform.id || "")
        if (synchronizedPlatformId !== "" && synchronizedPlatformId === platformId) {
            scopeIndex = normalizedIndex(scopeIndex, scopes)
            areaIndex = normalizedIndex(areaIndex, areas)
            emulatorIndex = normalizedIndex(emulatorIndex, emulators)
            gameIndex = normalizedIndex(gameIndex, games)
            syncGameSelection()
            return
        }
        const scope = selectedPlatform.selectedScope || "global"
        const publishedScope = scopes.findIndex(function(item) { return item.id === scope })
        scopeIndex = publishedScope >= 0 ? publishedScope : 0
        const area = selectedPlatform.selectedArea || "overview"
        const publishedArea = areas.findIndex(function(item) { return item.id === area })
        areaIndex = publishedArea >= 0 ? publishedArea : 0
        emulatorIndex = publishedPrimaryEmulatorIndex()
        gameIndex = normalizedIndex(gameIndex, games)
        synchronizedPlatformId = platformId
        syncGameSelection()
    }

    // Devolve se a navegação aconteceu. Antes saía em silêncio quando a
    // plataforma não estava no workspace publicado: o clique não produzia efeito
    // nem aviso. Quem chama decide como contar a falha.
    function openPlatformFromGlobal(platformId) {
        const index = platforms.findIndex(function(item) {
            return String(item.id || "") === String(platformId || "")
        })
        if (index < 0)
            return false
        servicePlatformId = ""
        platformIndex = index
        globalManagementActive = false
        resetContext()
        return true
    }

    function openServicePlatform(platformId) {
        const known = servicePlatforms.some(function(item) {
            return item.id === String(platformId || "")
        })
        if (!known)
            return false
        servicePlatformId = String(platformId)
        globalManagementActive = false
        return true
    }

    function platformPickerIndex() {
        if (globalManagementActive)
            return 0
        if (servicePlatformId !== "") {
            const offset = servicePlatforms.findIndex(function(item) {
                return item.id === servicePlatformId
            })
            return offset < 0 ? 0 : platforms.length + 1 + offset
        }
        return platformIndex + 1
    }

    function syncGameSelection() {
        if (games.length === 0) {
            gameIndex = 0
            selectedGameId = ""
            return
        }
        const published = games.findIndex(function(game) { return game.id === selectedGameId })
        gameIndex = published >= 0 ? published : normalizedIndex(gameIndex, games)
        selectedGameId = String(games[gameIndex].id || "")
        if (pendingEmulatorGameId !== "") {
            const pendingGame = games.find(function(game) {
                return game.id === pendingEmulatorGameId
            })
            if (pendingGame && pendingGame.emulatorId === pendingEmulatorId) {
                pendingEmulatorGameId = ""
                pendingEmulatorId = ""
            }
        }
    }

    function cancelPendingEmulatorSelection() {
        pendingEmulatorGameId = ""
        pendingEmulatorId = ""
    }

    onSelectedPlatformChanged: Qt.callLater(syncPublishedSelection)
    onGamesChanged: {
        resetGameWindow()
        Qt.callLater(syncGameSelection)
    }
    onGameSearchTextChanged: resetGameWindow()
    onGameSortKeyChanged: resetGameWindow()
    onGameSortAscendingChanged: resetGameWindow()
    Component.onCompleted: syncPublishedSelection()

    function moveVerticalFocus(forward) {
        const hostWindow = page.Window.window
        const active = hostWindow ? hostWindow.activeFocusItem : null
        const next = active ? active.nextItemInFocusChain(forward) : null
        if (next) {
            next.forceActiveFocus(Qt.TabFocusReason)
            Qt.callLater(page.revealFocusedItem, next)
        }
    }

    function revealInScroll(scroll, item) {
        if (!scroll || !scroll.contentItem || !item)
            return false
        const flickable = scroll.contentItem
        const point = item.mapToItem(flickable.contentItem, 0, 0)
        if (point.y < 0 || point.y > flickable.contentHeight)
            return false
        const top = point.y - 12
        const bottom = point.y + item.height + 12
        if (top < flickable.contentY)
            flickable.contentY = Math.max(0, top)
        else if (bottom > flickable.contentY + flickable.height)
            flickable.contentY = Math.min(
                Math.max(0, flickable.contentHeight - flickable.height),
                bottom - flickable.height
            )
        return true
    }

    function revealFocusedItem(item) {
        if (page.isGameLibrary() && page.gameDetailsOpen
                && page.revealInScroll(gamePanelScroll, item))
            return
        page.revealInScroll(contentScroll, item)
    }

    Keys.onUpPressed: function(event) {
        page.moveVerticalFocus(false)
        event.accepted = true
    }
    Keys.onDownPressed: function(event) {
        page.moveVerticalFocus(true)
        event.accepted = true
    }

    Connections {
        target: page.Window.window
        enabled: target !== null
        ignoreUnknownSignals: true
        function onActiveFocusItemChanged() {
            const item = target ? target.activeFocusItem : null
            if (item)
                Qt.callLater(page.revealFocusedItem, item)
        }
    }

    function stateColor(state) {
        if (["ready", "installed", "available", "healthy", "compatible", "active"]
                .indexOf(state) >= 0)
            return greenColor
        if (["attention", "degraded", "missing", "blocked", "stale", "incompatible", "unavailable"]
                .indexOf(state) >= 0)
            return amberColor
        if (["failed", "error", "corrupt"].indexOf(state) >= 0)
            return redColor
        return mutedColor
    }

    function stateIcon(state) {
        if (["ready", "installed", "available", "healthy", "compatible", "active"]
                .indexOf(state) >= 0)
            return "dialog-ok-apply"
        if (["attention", "degraded", "missing", "blocked", "stale", "incompatible", "unavailable"]
                .indexOf(state) >= 0)
            return "dialog-warning"
        if (["failed", "error", "corrupt"].indexOf(state) >= 0)
            return "dialog-error"
        return "dialog-information"
    }

    function visualIcon(key) {
        const icons = {
            "dashboard": "view-dashboard",
            "key": "document-encrypt",
            "emulator": "applications-games",
            "gamepad": "input-gaming",
            "handheld": "computer-laptop",
            "dock": "video-display",
            "save": "document-save",
            "sparkles": "applications-graphics",
            "image": "image-x-generic",
            "storage": "drive-harddisk",
            "tune": "configure"
        }
        return icons[key] || key || "dialog-information"
    }

    function cardMetric(card) {
        // UX-04: a medida de bytes chega inteira do contrato (`metricBytes`,
        // `capacityBytes`) e é lida pelo formatador compartilhado. Os cartões sem
        // medida de bytes continuam na fonte textual própria deles.
        if (card.metricBytes !== undefined && card.metricBytes !== null) {
            const medida = Sizes.bytes(card.metricBytes)
            if (card.capacityBytes !== undefined && card.capacityBytes !== null)
                return medida + " / " + Sizes.bytes(card.capacityBytes)
            return medida
        }
        if (card.metric !== undefined && card.metric !== null)
            return String(card.metric)
        if (card.count !== undefined && card.count !== null)
            return String(card.count)
        if (card.installed !== undefined && card.installed !== null)
            return String(card.installed)
        if (card.required !== undefined && card.required !== null)
            return String(card.required)
        return "—"
    }

    // UX-03: o contrato decide estado, número e causa; a página só entrega ao
    // módulo compartilhado as tintas do seu tema. `percent >= 80` não existe mais
    // aqui — ele pintava de verde uma categoria codificada, uma proporção real e
    // a mera existência de jogos com a mesma cor.

    function readinessTone() {
        return Readiness.tone(readiness)
    }

    function readinessColor() {
        return Readiness.accent(readiness, {
            "green": greenColor, "amber": amberColor, "red": redColor, "muted": mutedColor
        })
    }

    function readinessSurface() {
        const tint = Readiness.surface(readiness)
        return tint === "" ? surfaceColor : tint
    }

    // A caixa de bloqueios fica sobre o painel, que já é `surfaceColor`: sem
    // tinta de estado ela precisa de um relevo próprio para continuar visível,
    // mas nunca de uma cor de estado. O âmbar fixo que havia aqui pintava de
    // "atenção" um estado `blocked` — a mesma categoria com a cor errada.
    function readinessBlockersSurface() {
        const tint = Readiness.surface(readiness)
        return tint === "" ? raisedColor : tint
    }

    // Sem medição publicada não há número, mas um estado verificado ("Pronto")
    // ainda é informação; "—" fica para o que não foi inspecionado.
    function readinessValueText() {
        if (Readiness.percent(readiness) === null && Readiness.verification(readiness) === "verified"
                && Readiness.headline(readiness) !== "")
            return Readiness.headline(readiness)
        return Readiness.percentText(readiness, "—")
    }

    function readinessActionText() {
        return Readiness.action(readiness)
    }

    // `compute_readiness` publica `blockers` com a ação de cada impedimento e
    // `nextAction` com a primeira delas (domain/emulation_workspace.py:553-558).
    // Na caixa "Antes de continuar" a mesma frase saía como próxima ação e como
    // primeiro bloco. A deduplicação é da superfície: o contrato continua
    // publicando a lista completa para quem precisar dela inteira.
    function readinessBlockerRows() {
        const acao = Readiness.action(readiness)
        const todos = Readiness.blockers(readiness)
        if (acao === "")
            return todos
        const restantes = []
        for (let indice = 0; indice < todos.length; indice++)
            if (todos[indice] !== acao)
                restantes.push(todos[indice])
        return restantes
    }

    // A próxima ação precisa ser alcançada mesmo quando o painel de contexto está
    // fora da tela: abaixo de 1500 px ele é ocultado, e ali o cartão é o único
    // lugar onde o usuário leria "o que fazer agora".
    function readinessActionVisible() {
        return !showContextPanel && readinessActionText() !== ""
    }

    function readinessSummary() {
        const ratio = Readiness.ratioText(readiness)
        const dimension = Readiness.dimensionText(readiness)
        if (ratio === "")
            return qsTr("Prontidão: %1").arg(readinessValueText())
        if (dimension === "")
            return qsTr("Prontidão: %1 (%2)").arg(readinessValueText()).arg(ratio)
        return qsTr("Prontidão: %1 (%2 — %3)").arg(readinessValueText())
            .arg(ratio).arg(dimension)
    }

    function scopeId() {
        return scopes.length > 0 && scopeIndex < scopes.length ? scopes[scopeIndex].id : "global"
    }

    function isGlobalOverview() {
        return scopeId() === "global" && selectedArea.id === "overview"
    }

    function isEmulatorOverview() {
        return scopeId() === "emulator" && selectedArea.id === "overview"
    }

    function isGameLibrary() {
        return scopeId() === "game" && selectedArea.id === "overview"
    }

    function selectEmulator(index) {
        emulatorIndex = normalizedIndex(index, emulators)
        const emulator = selectedEmulator
        const actions = emulator.actions || []
        const preference = actions.find(function(action) {
            return action.id === "game.emulator.default" && action.enabled === true
        })
        if (preference)
            page.actionRequested(preference)
    }

    function selectScope(index, invoker) {
        scopeIndex = normalizedIndex(index, scopes)
        if (scopeId() === "game" || scopeId() === "emulator")
            areaIndex = areaIndexById("overview")
        if (scopeId() === "game") {
            if (invoker)
                gameDetailsInvoker = invoker
            gameDetailsOpen = true
            if (compactLayout)
                Qt.callLater(function() { gameDetailsCloseButton.forceActiveFocus() })
        }
    }

    function filteredGames() {
        const query = gameSearchText.trim().toLocaleLowerCase()
        const rows = games.filter(function(game) {
            if (query === "")
                return true
            return String(game.name || "").toLocaleLowerCase().indexOf(query) >= 0
                || String(game.titleId || "").toLocaleLowerCase().indexOf(query) >= 0
        })
        rows.sort(function(left, right) {
            let leftValue
            let rightValue
            if (gameSortKey === "size") {
                leftValue = Number(left.size || 0)
                rightValue = Number(right.size || 0)
            } else {
                leftValue = String(left[gameSortKey] || "").toLocaleLowerCase()
                rightValue = String(right[gameSortKey] || "").toLocaleLowerCase()
            }
            let comparison = 0
            if (leftValue < rightValue)
                comparison = -1
            else if (leftValue > rightValue)
                comparison = 1
            if (comparison === 0)
                comparison = String(left.name || "").localeCompare(String(right.name || ""))
            return gameSortAscending ? comparison : -comparison
        })
        return rows
    }

    function resetGameWindow() {
        gameWindowSize = 60
    }

    function growGameWindow() {
        if (!isGameLibrary() || gameWindowSize >= filteredGameRows.length)
            return
        gameWindowSize = Math.min(filteredGameRows.length, gameWindowSize + 60)
    }

    function setGameSort(key) {
        if (gameSortKey === key)
            gameSortAscending = !gameSortAscending
        else {
            gameSortKey = key
            gameSortAscending = true
        }
    }

    function selectGame(game, invoker) {
        if (!game)
            return
        const index = games.findIndex(function(candidate) {
            return candidate.id === game.id && candidate.path === game.path
        })
        if (index >= 0)
            gameIndex = index
        selectedGameId = String(game.id || "")
        if (invoker)
            gameDetailsInvoker = invoker
        gameDetailsOpen = true
        if (compactLayout)
            Qt.callLater(function() { gameDetailsCloseButton.forceActiveFocus() })
    }

    function closeGameDetails() {
        gameDetailsOpen = false
        const invoker = gameDetailsInvoker
        Qt.callLater(function() {
            if (invoker && invoker.visible && invoker.enabled)
                invoker.forceActiveFocus(Qt.TabFocusReason)
        })
    }

    function formatBytes(value) {
        return Sizes.bytes(value)
    }

    function compatibilityState(game, emulatorId) {
        const compatibility = game && game.compatibility ? game.compatibility : {}
        const value = compatibility[emulatorId]
        return value && value.state ? String(value.state) : String(value || "unknown")
    }

    function compatibilityLabel(state) {
        const labels = {
            "perfect": qsTr("Perfeito"), "compatible": qsTr("Perfeito"),
            "playable": qsTr("Jogável"), "nothing": qsTr("Nada"),
            "boots": qsTr("Inicializa"), "menus": qsTr("Menus"),
            "ingame": qsTr("Em jogo"), "broken": qsTr("Quebrado"),
            "failed": qsTr("Quebrado"), "unknown": qsTr("Não avaliado")
        }
        return labels[state] || qsTr("Não avaliado")
    }

    function compatibilityDetail(game, emulatorId, emulatorName) {
        const compatibility = game && game.compatibility ? game.compatibility : {}
        const value = compatibility[emulatorId]
        let detail = emulatorName + ": " + compatibilityLabel(compatibilityState(game, emulatorId))
        if (value && value.build)
            detail += qsTr(" • build %1").arg(String(value.build))
        if (value && value.testedBuild && value.testedBuild !== value.build)
            detail += qsTr(" • teste %1").arg(String(value.testedBuild))
        if (value && value.reason)
            detail += qsTr(" • %1").arg(String(value.reason))
        return detail
    }

    function contentDetail(game) {
        if (!game || !game.contentState || game.contentState === "complete")
            return ""
        return game.contentReason || qsTr("Conteúdo PS5 requer revisão")
    }

    function sourceDetail(game) {
        if (!game || (game.platformId !== "playstation-5" && game.platform !== "playstation-5"))
            return ""
        const source = game.sourceIdentity
        if (!source)
            return ""
        const labels = {
            "local": qsTr("Origem local"),
            "removable": qsTr("Origem removível"),
            "network": qsTr("Origem de rede")
        }
        const kind = labels[String(source.sourceKind)] || qsTr("Origem PS5")
        const relativePath = source.relativePath ? String(source.relativePath) : ""
        return relativePath !== "" ? kind + " • " + relativePath : kind
    }

    function compatibilityColor(state) {
        if (state === "perfect" || state === "compatible")
            return greenColor
        if (state === "playable")
            return amberColor
        if (state === "broken" || state === "failed")
            return redColor
        return mutedColor
    }

    // Os chips seguem o conteúdo declarado pela plataforma: um jogo de NES não
    // exibe contadores de DLC, mods ou updates que a plataforma não tem.
    function gameFeatures(game) {
        const chips = [
            {"content": "saves", "icon": "document-save", "label": game.saveState || qsTr("Save —")},
            {"content": "mods", "icon": "extension", "label": game.modsCount !== undefined
                ? qsTr("Mods %1").arg(game.modsCount) : qsTr("Mods —")},
            {"content": "dlc", "icon": "package-x-generic", "label": game.dlcCount !== undefined
                ? qsTr("DLC %1").arg(game.dlcCount) : qsTr("DLC —")},
            {"content": "updates", "icon": "system-software-update", "label": game.updateVersion
                ? qsTr("Update %1").arg(game.updateVersion) : qsTr("Update —")},
            {"content": "shaders", "icon": "applications-graphics", "label": game.shaderCount !== undefined
                ? qsTr("Shaders %1").arg(game.shaderCount) : qsTr("Shaders —")}
        ]
        return chips.filter(function(chip) { return page.gameContentDeclares(chip.content) })
    }

    function firmwareApplies() {
        const requirements = (selectedPlatform && selectedPlatform.requirements) || {}
        return requirements.firmware !== undefined && requirements.firmware !== null
    }

    function gameEmulatorIndex(game) {
        if (!game)
            return -1
        const emulatorId = pendingEmulatorGameId === game.id
            ? pendingEmulatorId : game.emulatorId
        if (!emulatorId)
            return -1
        return emulators.findIndex(function(emulator) { return emulator.id === emulatorId })
    }

    function gamePlayAction(game) {
        if (game && pendingEmulatorGameId === game.id) {
            return {
                "id": "game.play.pending-emulator",
                "label": qsTr("Confirmar emulador"),
                "enabled": false,
                "reason": qsTr("Aplique ou cancele a troca de emulador antes de jogar.")
            }
        }
        if (game && game.playAction)
            return game.playAction
        return {
            "id": "game.play.unavailable", "label": qsTr("Jogar"), "enabled": false,
            "reason": qsTr("O serviço ainda não publicou um plano de lançamento para este jogo.")
        }
    }

    function steamSelectedCount() {
        return games.filter(function(game) { return game.steamSelected === true }).length
    }

    function steamPublishedCount() {
        return games.filter(function(game) { return game.steamPublished === true }).length
    }

    function coverCount() {
        return games.filter(function(game) {
            return Boolean(game.coverUrl || game.bannerAsset)
        }).length
    }

    function openGameArea(areaId) {
        areaIndex = areaIndexById(areaId)
    }

    function areaDataById(id) {
        const allData = selectedPlatform.areaData || {}
        return allData[id] || {}
    }

    function areaCard(areaId, cardId) {
        const data = areaDataById(areaId)
        const publishedCards = data.cards || []
        for (let index = 0; index < publishedCards.length; index += 1) {
            if (publishedCards[index].id === cardId)
                return publishedCards[index]
        }
        return null
    }

    function installedEmulatorCount() {
        return emulators.filter(function(emulator) {
            return emulator.installState === "installed"
                || emulator.installState === "degraded"
                || emulator.state === "installed" || emulator.state === "ready"
        }).length
    }

    // Contagem da lista global de componentes (gestão geral), não da plataforma.
    function globalEmulatorInstallSummary() {
        const rows = globalManagement.emulators || []
        let installed = 0
        let external = 0
        let missing = 0
        let attention = 0
        for (let i = 0; i < rows.length; i++) {
            const emulator = rows[i]
            const install = String(emulator.installState || "")
            const state = String(emulator.state || "")
            const deployment = String(emulator.deploymentState || "")
            if (deployment === "external-unverified")
                attention += 1
            else if (deployment.startsWith("external-"))
                external += 1
            else if (install === "installed" || state === "ready" || state === "installed")
                installed += 1
            else if (install === "not-installed" && state === "unavailable")
                missing += 1
            else
                attention += 1
        }
        return {
            "total": rows.length,
            "installed": installed,
            "external": external,
            "missing": missing,
            "attention": attention
        }
    }

    // Runtime do card: evita despejar 10+ nomes; mostra os dois primeiros + resto.
    function formatPlatformRuntime(runtime) {
        const raw = String(runtime || "").trim()
        if (raw === "" || raw === "Nenhum runtime declarado")
            return raw === "" ? qsTr("Nenhum runtime declarado") : raw
        const parts = raw.split(",").map(function(part) {
            return String(part || "").trim()
        }).filter(function(part) {
            return part.length > 0
        })
        if (parts.length === 0)
            return qsTr("Nenhum runtime declarado")
        if (parts.length <= 2)
            return parts.join(", ")
        return qsTr("%1 e mais %2").arg(parts.slice(0, 2).join(", ")).arg(parts.length - 2)
    }

    function platformMissingEmulator(card) {
        if (!card)
            return false
        const blocker = String(card.blocker || "").toLowerCase()
        if (blocker === "")
            return false
        return blocker.indexOf("emulador") >= 0
            || blocker.indexOf("não instal") >= 0
            || blocker.indexOf("nao instal") >= 0
            || blocker.indexOf("instal") >= 0
    }

    function scrollGlobalManagementToInstall() {
        const flickable = globalManagementScroll.contentItem
        if (flickable)
            flickable.contentY = 0
        if (globalComponentsPanel)
            globalComponentsPanel.forceActiveFocus(Qt.TabFocusReason)
    }

    function contextTitle() {
        if (scopeId() === "emulator")
            return selectedEmulator.name
        if (scopeId() === "game")
            return selectedGame.name
        if (scopeId() === "handheld")
            return qsTr("Modo portátil")
        if (scopeId() === "dock")
            return qsTr("Modo dock")
        return selectedPlatform.name
    }

    function scopedRuntimeProfile() {
        if (scopeId() !== "handheld" && scopeId() !== "dock")
            return ({
                "resolution": {"width": 0, "height": 0},
                "renderScale": 1,
                "controllers": {"activePlayers": 0, "maximumPlayers": 0}
            })
        return runtimeProfiles[scopeId()] || ({
            "resolution": {"width": 0, "height": 0},
            "renderScale": 1,
            "controllers": {"activePlayers": 0, "maximumPlayers": 0}
        })
    }

    function inheritedValue(field, suffix) {
        const profile = scopedRuntimeProfile()
        const value = profile && profile[field] ? profile[field].value : null
        return value === null || value === undefined
            ? qsTr("herdado (%1)").arg(suffix) : String(value)
    }

    function areaTitle(id) {
        if (id === "overview" && scopeId() === "global")
            return qsTr("Painel da plataforma")
        if (id === "overview" && scopeId() === "emulator")
            return qsTr("Gerenciar emulador")
        const titles = {
            "overview": qsTr("Prontidão da plataforma"),
            "keysFirmware": qsTr("Keys, firmware e compatibilidade"),
            "updatesDlc": qsTr("Updates e conteúdo adicional"),
            "modsCheats": qsTr("Mods e cheats por jogo"),
            "graphicsPerformance": qsTr("Gráficos, fluidez e perfis"),
            "controls": qsTr("Controles e mudança de modo"),
            "saves": qsTr("Saves e migração"),
            "shaderCache": qsTr("Shader cache e anti-stutter"),
            "media": qsTr("Capas, nomes e metadados"),
            "storage": qsTr("Armazenamento compartilhado"),
            "advanced": qsTr("Ferramentas avançadas")
        }
        return titles[id] || selectedArea.label || qsTr("Emulação")
    }

    function areaDescription(id) {
        if (id === "overview" && scopeId() === "global")
            return qsTr("Diagnóstico dos requisitos globais para abrir jogos com segurança.")
        if (id === "overview" && scopeId() === "emulator")
            return qsTr("Instale, abra, atualize ou remova o emulador selecionado.")
        const descriptions = {
            "overview": qsTr("Veja o que já está pronto e a ordem segura para começar a jogar."),
            "keysFirmware": qsTr("Importe arquivos próprios e antecipe incompatibilidades antes de abrir um jogo."),
            "updatesDlc": qsTr("Acompanhe a versão ativa de cada jogo e escolha updates ou DLC sem perder o original."),
            "modsCheats": qsTr("Importe, ative e remova conteúdo local vinculado ao Title ID e ao emulador escolhido."),
            "graphicsPerformance": qsTr("Aplique perfis conhecidos bons, alternância dock/portátil e geração de quadros quando suportada."),
            "controls": qsTr("Configure até quatro jogadores e adapte o layout automaticamente ao modo de uso."),
            "saves": qsTr("Crie backups do destino detectado e restaure somente após confirmação e preview transacional."),
            "shaderCache": qsTr("Catalogue, restaure ou invalide caches somente com raiz e fingerprint compatíveis."),
            "media": qsTr("Gerencie capas, nomes e correspondência por Title ID ou DAT importado pelo usuário."),
            "storage": qsTr("Compartilhe conteúdo compatível e deduplique arquivos entre emuladores."),
            "advanced": qsTr("Converta formatos, inspecione ferramentas e revise operações antes de aplicar.")
        }
        return descriptions[id] || ""
    }

    function defaultCards(id) {
        if (id === "keysFirmware")
            return requirementCards()
        if (id === "updatesDlc") {
            return [
                {"title": qsTr("Update ativo"), "icon": "system-software-update", "state": "unknown", "status": qsTr("Nenhum jogo selecionado"), "detail": qsTr("Instale, alterne e reverta patches fornecidos pelo usuário."), "metric": "—"},
                {"title": qsTr("Conteúdo adicional"), "icon": "package-x-generic", "state": "unknown", "status": qsTr("Nenhum DLC catalogado"), "detail": qsTr("Ativação por título com inventário e origem auditável."), "metric": "0"},
                {"title": qsTr("Versão efetiva"), "icon": "view-refresh", "state": "unknown", "status": qsTr("Aguardando leitura"), "detail": qsTr("Compara jogo base, update escolhido e conteúdo habilitado."), "metric": "—"}
            ]
        }
        if (id === "modsCheats") {
            return [
                {"title": qsTr("Mods locais"), "icon": "extension", "state": "unknown", "status": qsTr("Nenhum mod inventariado"), "detail": qsTr("Pastas e ZIPs são validados e instalados no emulador deste jogo."), "metric": "0"},
                {"title": qsTr("Cheats Atmosphere"), "icon": "applications-development", "state": "unknown", "status": qsTr("Nenhum cheat inventariado"), "detail": qsTr("O nome do arquivo deve ser o Build ID para impedir associação ao jogo errado."), "metric": "0"}
            ]
        }
        if (id === "graphicsPerformance") {
            return [
                {"title": qsTr("Perfil conhecido bom"), "icon": "favorite", "state": "unknown", "status": qsTr("Sem recomendação local"), "detail": qsTr("Ajustes por Title ID, versionados e reversíveis."), "metric": qsTr("Por jogo")},
                {"title": qsTr("Dock ↔ portátil"), "icon": "video-display", "state": "unknown", "status": qsTr("Automação não verificada"), "detail": qsTr("Resolução, escala e modo interno acompanham a conexão física."), "metric": qsTr("Automático")},
                {"title": qsTr("LSFG-VK"), "icon": "speedometer", "state": "unknown", "status": qsTr("Capacidade não verificada"), "detail": qsTr("30→60 FPS somente em hardware e jogo compatíveis, com opt-out."), "metric": "30→60"}
            ]
        }
        if (id === "controls") {
            return [
                {"title": qsTr("Jogadores detectados"), "icon": "input-gaming", "state": "unknown", "status": qsTr("Aguardando controles"), "detail": qsTr("Mapeamento automático e override por jogo para até quatro jogadores."), "metric": "0 / 4"},
                {"title": qsTr("Modo do console"), "icon": "computer-laptop", "state": "unknown", "status": qsTr("Não observado"), "detail": qsTr("Alterna handheld/dock sem substituir preferências explícitas."), "metric": qsTr("Auto")},
                {"title": qsTr("Perfil por emulador"), "icon": "preferences-desktop-peripherals", "state": "unknown", "status": qsTr("Nenhum perfil ativo"), "detail": qsTr("Mostra especialidades e limites do emulador escolhido."), "metric": "—"}
            ]
        }
        if (id === "saves") {
            return [
                {"title": qsTr("Backup mais recente"), "icon": "document-save", "state": "unknown", "status": qsTr("Nenhum backup verificado"), "detail": qsTr("Snapshot por conteúdo antes de qualquer migração."), "metric": "—"},
                {"title": qsTr("Destino do emulador"), "icon": "folder-sync", "state": "unknown", "status": qsTr("Aguardando detecção"), "detail": qsTr("Os controles só aparecem quando existe um único destino real e seguro."), "metric": qsTr("Verificando")},
                {"title": qsTr("Integridade"), "icon": "security-high", "state": "unknown", "status": qsTr("Não verificada"), "detail": qsTr("O save original permanece disponível até a confirmação."), "metric": "—"}
            ]
        }
        if (id === "shaderCache") {
            return [
                {"title": qsTr("Cache do jogo"), "icon": "applications-graphics", "state": "unknown", "status": qsTr("Nenhum jogo selecionado"), "detail": qsTr("Tamanho, driver e versão do emulador associados ao cache."), "metric": "—"},
                {"title": qsTr("Backup e restauração"), "icon": "edit-undo", "state": "unknown", "status": qsTr("Aguardando detecção"), "detail": qsTr("Restore e invalidação exigem raiz confirmada e fingerprint compatível."), "metric": qsTr("Verificando")},
                {"title": qsTr("Compatibilidade do cache"), "icon": "dialog-warning", "state": "unknown", "status": qsTr("Aguardando driver"), "detail": qsTr("Alerta quando mudança de driver ou emulador exige invalidação."), "metric": "—"}
            ]
        }
        if (id === "media") {
            return [
                {"title": qsTr("Identificação"), "icon": "edit-find", "state": "unknown", "status": qsTr("Nenhum título analisado"), "detail": qsTr("Title ID, hash e DAT local ajudam a evitar correspondência errada."), "metric": "—"},
                {"title": qsTr("Capas e metadados"), "icon": "image-x-generic", "state": "unknown", "status": qsTr("Biblioteca sem mídia"), "detail": qsTr("Preview antes de substituir imagem, título ou descrição."), "metric": "0"},
                {"title": qsTr("Provedores"), "icon": "network-server", "state": "unknown", "status": qsTr("Chaves de API"), "detail": qsTr("Configure provedores de scraping como SteamGridDB para buscar mídia automaticamente."), "metric": qsTr("Configurar"), "actions": [{"id": "open-credential-dialog", "label": qsTr("Abrir configuração"), "enabled": true}]},
                {"title": qsTr("Renomeação"), "icon": "edit-rename", "state": "unknown", "status": qsTr("Nenhuma mudança planejada"), "detail": qsTr("Detecta colisões e preserva o caminho original para rollback."), "metric": qsTr("Com preview")}
            ]
        }
        if (id === "storage") {
            return [
                {"title": qsTr("Conteúdo compartilhado"), "icon": "folder-publicshare", "state": "unknown", "status": qsTr("Não indexado"), "detail": qsTr("Keys, firmware, DLC, mods e caches permanecem vinculados à origem."), "metric": "—"},
                {"title": qsTr("Deduplicação"), "icon": "edit-copy", "state": "unknown", "status": qsTr("Nenhum ganho calculado"), "detail": qsTr("Compartilha apenas formatos comprovadamente compatíveis."), "metric": "0 B"},
                {"title": qsTr("Isolamento"), "icon": "security-medium", "state": "unknown", "status": qsTr("Aguardando verificação"), "detail": qsTr("Dados incompatíveis continuam separados por emulador."), "metric": qsTr("Por capacidade")}
            ]
        }
        if (id === "advanced") {
            return [
                {"title": qsTr("Conversão NSZ"), "icon": "document-export", "state": "unknown", "status": qsTr("Ferramenta não verificada"), "detail": qsTr("Conversão local com manifest de ferramenta, espaço pré-checado e rollback."), "metric": "NSZ"},
                {"title": qsTr("DAT local"), "icon": "view-list-details", "state": "unknown", "status": qsTr("Nenhum DAT importado"), "detail": qsTr("Banco fornecido pelo usuário; nenhum conteúdo é redistribuído."), "metric": "0"},
                {"title": qsTr("Operações recentes"), "icon": "view-history", "state": "unknown", "status": qsTr("Nenhuma operação"), "detail": qsTr("Planos, confirmações, verificações e rollbacks auditáveis."), "metric": "0"}
            ]
        }
        return [
            {"title": qsTr("Keys e firmware"), "icon": "document-encrypt", "state": "unknown", "status": qsTr("Aguardando verificação"), "detail": qsTr("Compatibilidade é conferida antes do lançamento."), "metric": "—", "targetArea": "keysFirmware"},
            {"title": qsTr("Emuladores"), "icon": "applications-games", "state": emulators.length > 0 ? "ready" : "missing", "status": emulators.length > 0 ? qsTr("%1 detectado(s)").arg(emulators.length) : qsTr("Nenhum verificado"), "detail": qsTr("Eden, Citron e Ryubing podem expor capacidades diferentes."), "metric": String(emulators.length)},
            {"title": qsTr("Biblioteca"), "icon": "folder-games", "state": games.length > 0 ? "ready" : "empty", "status": games.length > 0 ? qsTr("%1 jogo(s)").arg(games.length) : qsTr("Nenhum jogo detectado"), "detail": qsTr("Title ID orienta firmware, update, saves e perfil."), "metric": String(games.length)},
            {"title": qsTr("Modo atual"), "icon": "computer-laptop", "state": "unknown", "status": selectedPlatform.modeLabel || qsTr("Não observado"), "detail": qsTr("Perfis portátil e dock preservam overrides por jogo."), "metric": selectedPlatform.modeShortLabel || "—"}
        ]
    }

    function providerCategoryLabel(codeOrCategory) {
        const value = String(codeOrCategory || "generic")
        const category = value.indexOf("E-SCRAPE") === 0 || value.indexOf("E-NET") === 0
            ? value : value
        if (category.indexOf("QUOTA") >= 0 || category === "quota")
            return qsTr("quota esgotada")
        if (category.indexOf("RATE-LIMITED") >= 0 || category === "rate-limit")
            return qsTr("limite temporário")
        if (category.indexOf("CREDENTIAL") >= 0 || category === "auth")
            return qsTr("autenticação rejeitada")
        if (category === "unreachable" || category.indexOf("UNREACHABLE") >= 0
                || category.indexOf("OFFLINE") >= 0)
            return qsTr("provider indisponível")
        if (category === "http" || category.indexOf("HTTP") >= 0)
            return qsTr("erro HTTP")
        if (category === "download" || category.indexOf("DOWNLOAD") >= 0)
            return qsTr("falha de download")
        if (category === "corrupt")
            return qsTr("mídia corrompida")
        if (category === "cache")
            return qsTr("cache cheio")
        if (category === "vault")
            return qsTr("cofre de credenciais indisponível")
        return qsTr("falha genérica")
    }

    function cards() {
        if (isGlobalOverview())
            return overviewCards()
        if (selectedArea.id === "modsCheats" && scopeId() === "game")
            return gameExtraCards()
        if (selectedArea.id === "media" && areaData.media) {
            const pipeline = areaData.media.mediaPipeline || {}
            const providerDetails = pipeline.providerDetails || {}
            const names = Object.keys(providerDetails)
            if (names.length > 0) {
                const summaries = names.map(function(name) {
                    const detail = providerDetails[name] || {}
                    return qsTr("%1: %2 (%3 jogo(s))").arg(name)
                        .arg(page.providerCategoryLabel(detail.category || "generic"))
                        .arg(detail.gamesAffected || 0)
                })
                var published = areaData.cards || []
                var mergedMedia = [{
                    "id": "media-provider-health",
                    "title": qsTr("Providers de mídia com erro"),
                    "icon": "network-server",
                    "state": "attention",
                    "statusLabel": qsTr("%1 provider(s) degradado(s)").arg(names.length),
                    "detail": summaries.join("; "),
                    "metric": qsTr("Último erro registrado"),
                    "actions": []
                }]
                for (var mi = 0; mi < published.length; mi++)
                    mergedMedia.push(published[mi])
                return mergedMedia
            }
        }
        if (selectedArea.id === "graphicsPerformance") {
            var merged = []
            if (areaData.cards) {
                for (var ci = 0; ci < areaData.cards.length; ci++)
                    merged.push(areaData.cards[ci])
            }
            if (selectedPlatform.kind === "emulated"
                    && retroExperience.presets && retroExperience.presets.length > 0) {
                var retroCards = retroPresetCards()
                for (var ri = 0; ri < retroCards.length; ri++)
                    merged.push(retroCards[ri])
            }
            if (merged.length > 0)
                return merged
        }
        if (areaData.cards && areaData.cards.length > 0)
            return areaData.cards
        return defaultCards(selectedArea.id)
    }

    function retroPresetCards() {
        return retroExperience.presets.map(function(preset) {
            const ready = preset.differences.filter(function(difference) {
                return difference.readiness === "ready"
            }).length
            return {
                "id": "retro-preset-" + preset.id,
                "presetId": preset.id,
                "title": preset.label,
                "icon": preset.recommended ? "favorite" : "video-display",
                "state": "attention",
                "statusLabel": preset.recommended
                    ? qsTr("Recomendado · declarativo") : qsTr("Declarativo"),
                "detail": preset.summary,
                "metric": qsTr("%1/%2 prontos").arg(ready).arg(preset.differences.length),
                "differences": preset.differences
            }
        })
    }

    function gameExtraCards() {
        const result = []
        const published = areaData.cards || []
        for (let i = 0; i < published.length; ++i)
            result.push(published[i])
        const priorityCapability = selectedGame.modPriorityCapability || ({})
        if (priorityCapability.supported === false) {
            result.push({
                "id": "mod-priority-capability",
                "title": qsTr("Prioridade de mods"),
                "icon": "view-sort-ascending",
                "state": "attention",
                "statusLabel": qsTr("Não suportada pelo emulador"),
                "detail": priorityCapability.reason || qsTr("A ordem efetiva não pode ser verificada."),
                "metric": qsTr("Controles ocultos"),
                "actions": []
            })
        }
        const modCandidates = selectedGame.modCandidates || []
        const cheatCandidates = selectedGame.cheatCandidates || []
        const searchAction = selectedGame.catalogSearchAction || ({
            "id": "extras.catalog.unavailable",
            "label": qsTr("Buscar mods e cheats"),
            "enabled": false,
            "reason": qsTr("O backend ainda não publicou a busca para este jogo."),
            "requiresConfirmation": true
        })
        result.push({
            "id": "extras-catalog-search",
            "title": qsTr("Catálogos remotos"),
            "icon": "edit-find",
            "state": modCandidates.length + cheatCandidates.length > 0
                ? "ready" : "attention",
            "statusLabel": qsTr("%1 mod(s) • %2 cheat(s)")
                .arg(modCandidates.length).arg(cheatCandidates.length),
            "detail": qsTr("Busca por Title ID nos catálogos configurados; resultados ficam em cache para uso offline."),
            "metric": String(modCandidates.length + cheatCandidates.length),
            "actions": [searchAction]
        })
        for (let availableMod = 0; availableMod < modCandidates.length; ++availableMod) {
            const candidate = modCandidates[availableMod]
            result.push({
                "id": "catalog-mod-" + candidate.id,
                "title": candidate.name,
                "icon": "extension",
                "state": candidate.installAction && candidate.installAction.enabled
                    ? "ready" : "attention",
                "statusLabel": candidate.prepared
                    ? qsTr("Pacote inspecionado • %1").arg(candidate.source)
                    : qsTr("Mod disponível • %1").arg(candidate.source),
                "detail": qsTr("Build ID %1 • compatibilidade %2% • %3")
                    .arg(candidate.buildId || qsTr("não publicado"))
                    .arg(Math.round(Number(candidate.matchConfidence || 0) * 100))
                    .arg(candidate.description || qsTr("sem descrição")),
                "metric": candidate.type || qsTr("mod"),
                "actions": [candidate.installAction]
            })
        }
        for (let availableCheat = 0; availableCheat < cheatCandidates.length;
                ++availableCheat) {
            const candidate = cheatCandidates[availableCheat]
            result.push({
                "id": "catalog-cheat-" + candidate.id,
                "title": candidate.name,
                "icon": "applications-development",
                "state": candidate.installAction && candidate.installAction.enabled
                    ? "ready" : "attention",
                "statusLabel": qsTr("Cheat disponível • %1").arg(candidate.source),
                "detail": qsTr("Build ID %1 • %2 código(s) • compatibilidade %3%")
                    .arg(candidate.buildId || qsTr("não publicado"))
                    .arg(candidate.codeCount || 0)
                    .arg(Math.round(Number(candidate.matchConfidence || 0) * 100)),
                "metric": candidate.type || qsTr("cheat"),
                "actions": [candidate.installAction]
            })
        }
        const mods = selectedGame.mods || []
        for (let m = 0; m < mods.length; ++m) {
            const mod = mods[m]
            result.push({
                "id": "installed-mod-" + mod.id,
                "title": mod.name,
                "icon": "extension",
                "state": mod.state === "active" ? "ready" : "attention",
                "statusLabel": mod.state === "active" ? qsTr("Ativo") : qsTr("Inativo"),
                "detail": qsTr("%1 • versão %2 • %3 • %4")
                    .arg(mod.emulatorId || qsTr("emulador não definido"))
                    .arg(mod.version || qsTr("não informada"))
                    .arg(mod.priority === null || mod.priority === undefined
                        ? qsTr("prioridade não suportada") : qsTr("prioridade %1").arg(mod.priority))
                    .arg(mod.compatibility && mod.compatibility.reason
                        ? mod.compatibility.reason : qsTr("compatibilidade não publicada"))
                    + (mod.conflicts && mod.conflicts.length > 0
                        ? qsTr(" • conflito com %1").arg(mod.conflicts.join(", ")) : ""),
                "metric": qsTr("Mod"),
                "actions": [mod.stateAction, mod.removeAction]
            })
        }
        const cheats = selectedGame.cheats || []
        for (let c = 0; c < cheats.length; ++c) {
            const cheat = cheats[c]
            result.push({
                "id": "installed-cheat-" + cheat.id,
                "title": cheat.name,
                "icon": "applications-development",
                "state": cheat.enabled ? "ready" : "attention",
                "statusLabel": cheat.enabled ? qsTr("Ativo") : qsTr("Inativo"),
                "detail": qsTr("Build ID %1 • %2 código(s) • %3")
                    .arg(cheat.buildId || qsTr("não identificado")).arg(cheat.codeCount || 0)
                    .arg(cheat.compatibility && cheat.compatibility.reason
                        ? cheat.compatibility.reason : qsTr("compatibilidade não publicada")),
                "metric": qsTr("Cheat"),
                "actions": [cheat.stateAction, cheat.removeAction]
            })
        }
        return result
    }

    function requirementCards() {
        const requirements = selectedPlatform.requirements || {}
        const titles = {"keys": qsTr("Keys"), "firmware": qsTr("Firmware"), "bios": qsTr("BIOS")}
        const icons = {"keys": "document-encrypt", "firmware": "media-flash", "bios": "media-flash"}
        const labels = {"ok": qsTr("Verificado"), "missing": qsTr("Ausente"),
            "unverified": qsTr("Não verificado"), "unknown": qsTr("Não verificado")}
        return Object.keys(requirements).filter(function(kind) {
            return titles[kind] !== undefined && requirements[kind]
                && requirements[kind].status !== "not-required"
        }).map(function(kind) {
            const requirement = requirements[kind]
            const published = areaCard("keysFirmware", kind) || {}
            const status = String(requirement.status || "unverified")
            const state = status === "ok" ? "ready" : status === "missing" ? "missing"
                : status === "unverified" || status === "unknown" ? "unverified" : "attention"
            const action = requirement.action || published.action
            return {
                "id": kind, "title": titles[kind], "icon": icons[kind], "state": state,
                "statusLabel": status === "unverified" || status === "unknown"
                    ? labels[status] : published.statusLabel || labels[status] || status,
                "detail": requirement.detail || published.detail || qsTr("Verificação pendente"),
                "installed": requirement.installed, "required": requirement.required,
                "actions": action ? [action] : []
            }
        })
    }

    function overviewCards() {
        const publishedLibrary = areaCard("overview", "library")
            || areaCard("overview", "games") || ({
                "state": games.length > 0 ? "ready" : "attention",
                "statusLabel": qsTr("%1 jogo(s)").arg(games.length),
                "detail": qsTr("Nenhum diretório monitorado.")
            })
        const overviewData = areaDataById("overview")
        const scanAction = overviewData.primaryAction || ({
            "id": "library.scan", "label": qsTr("Varrer"), "enabled": false,
            "reason": qsTr("A varredura ainda não foi publicada pelo serviço.")
        })
        const installed = installedEmulatorCount()
        const primary = selectedPlatform.primaryEmulator || ({})
        const primaryName = primary.name || (selectedEmulator.id
            ? selectedEmulator.name : qsTr("Nenhum selecionado"))
        const primaryReady = primary.state === "ready" || primary.state === "installed"
        const primaryDetail = primary.source === "configured"
            ? qsTr("Preferência configurada e usada pelo Play. %1 emulador(es) instalado(s).")
                .arg(installed)
            : primary.source === "configured-unavailable"
                ? qsTr("Preferência configurada, mas indisponível. Instale ou escolha outro emulador.")
                : primary.source === "precedence"
                    ? qsTr("Escolhido automaticamente pela precedência dos emuladores instalados.")
                    : qsTr("Instale um emulador ou defina uma preferência para o Play.")
        return requirementCards().map(function(card) {
            return Object.assign({}, card, {"id": "health-" + card.id})
        }).concat([
            {
                "id": "health-library", "title": qsTr("Biblioteca e ROMs"),
                "icon": "folder-games", "state": publishedLibrary.state,
                "statusLabel": publishedLibrary.statusLabel || publishedLibrary.status,
                "detail": publishedLibrary.detail,
                "metric": String(games.length),
                "actions": [
                    publishedLibrary.action || ({
                        "label": qsTr("Adicionar pasta"), "targetArea": "media",
                        "enabled": true
                    }),
                    {
                        "id": "library.file.add", "label": qsTr("Adicionar arquivo"),
                        "enabled": !!selectedPlatform.id, "requiresConfirmation": true,
                        "reason": selectedPlatform.id ? ""
                            : qsTr("Escolha uma plataforma para adicionar um arquivo.")
                    },
                    scanAction,
                    {"label": qsTr("Revisar nomes"), "targetArea": "media", "enabled": true}
                ]
            },
            {
                "id": "health-emulator", "title": qsTr("Emulador principal"),
                "icon": "applications-games",
                "state": primary.id ? (primaryReady ? "ready" : "attention") : "missing",
                "statusLabel": primary.id
                    ? qsTr("%1 · %2").arg(primaryName)
                        .arg(primary.statusLabel || qsTr("Estado não observado"))
                    : qsTr("Nenhum emulador definido"),
                "detail": primaryDetail,
                "metric": String(installed),
                "actions": [{
                    "label": qsTr("Escolher e gerenciar"), "targetScope": "emulator",
                    "enabled": emulators.length > 0,
                    "reason": emulators.length > 0 ? "" : qsTr("Nenhum emulador foi publicado.")
                }]
            }
        ])
    }

    function cardActions(card) {
        if (card.actions && card.actions.length > 0)
            return card.actions
        if (card.action)
            return [card.action]
        if (card.targetArea)
            return [{"label": qsTr("Abrir área"), "targetArea": card.targetArea, "enabled": true}]
        return []
    }

    function setActionMessage(actionId, message) {
        const next = Object.assign({}, localActionMessages)
        if (message)
            next[actionId] = String(message)
        else
            delete next[actionId]
        localActionMessages = next
    }

    function cardActionMessage(card) {
        const actions = cardActions(card)
        for (let index = 0; index < actions.length; index++) {
            const message = localActionMessages[actions[index].id]
            if (message)
                return message
        }
        return ""
    }

    function dispatchCardAction(action) {
        if (!action)
            return
        if (action.targetScope) {
            const target = scopes.findIndex(function(scope) { return scope.id === action.targetScope })
            if (target >= 0) {
                scopeIndex = target
                areaIndex = areaIndexById("overview")
            }
            return
        }
        if (action.targetArea) {
            areaIndex = areaIndexById(action.targetArea)
            return
        }
        dispatchAction(action)
    }

    function primaryAction() {
        if (isEmulatorOverview() && selectedEmulator.action)
            return selectedEmulator.action
        if (areaData.primaryAction)
            return areaData.primaryAction
        return {
            "id": "unavailable",
            "label": qsTr("Aguardando backend"),
            "enabled": false,
            "reason": qsTr("A ação será liberada quando a bridge confirmar a capacidade e publicar um plano seguro."),
            "requiresConfirmation": true
        }
    }

    function areaIndexById(id) {
        const index = areas.findIndex(function(area) { return area.id === id })
        return index >= 0 ? index : 0
    }

    // Conteúdo de jogo vem do manifesto da plataforma: NES gerencia patches,
    // cheats, saves, conquistas e HD packs; o bloco de updates/DLC/mods só
    // aparece onde a plataforma o declara.
    function gameContentItems() {
        return (selectedPlatform && selectedPlatform.gameContent) || []
    }

    function gameContentDeclares(contentId) {
        return gameContentItems().some(function(item) { return item.id === contentId })
    }

    function gameContentRows() {
        const hasModActions = gameContentDeclares("mods")
        return gameContentItems().filter(function(item) {
            if (item.id === "hdPacks" && selectedGame?.mesenHdPack)
                return false
            return !(hasModActions && ["updates", "dlc", "mods", "cheats"].indexOf(item.id) >= 0)
        })
    }

    // Só arquivo NSP converte para NSZ; um ZIP de NES não ganha o botão.
    function canConvertToNsz(game) {
        return String((game && game.format) || "").toLowerCase() === "nsp"
    }

    // A linha selecionada era um azul-escuro fixo sob o texto do tema; no tema
    // claro o nome do jogo sumia. A tinta parte da própria superfície do tema.
    function selectedRowColor() {
        return Qt.tint(surfaceColor, Qt.rgba(cyanColor.r, cyanColor.g, cyanColor.b, 0.16))
    }

    function gameContentStateLabel(state) {
        if (state === "ready")
            return qsTr("Disponível")
        if (state === "unavailable")
            return qsTr("Indisponível")
        return qsTr("Planejado")
    }

    function gameMetadata() {
        const metadata = selectedGame && selectedGame.metadata
        return metadata && metadata.fields ? metadata : {"state": "empty", "fields": {}, "sources": {}}
    }

    // Uma linha por campo descritivo presente, com a origem que o backend
    // registrou; campo ausente não vira linha vazia nem valor inventado.
    function gameMetadataRows() {
        const metadata = gameMetadata()
        const fields = metadata.fields
        const sources = metadata.sources || {}
        const rows = []
        const add = function(key, label, value) {
            if (value)
                rows.push({"key": key, "label": label, "value": value, "source": sources[key] || ""})
        }
        add("releaseDate", qsTr("Ano"), fields.releaseDate ? String(fields.releaseDate).slice(0, 4) : "")
        add("genres", qsTr("Gênero"), (fields.genres || []).join(" · "))
        add("developer", qsTr("Desenvolvedor"), fields.developer || "")
        add("publisher", qsTr("Publicadora"), fields.publisher || "")
        add("description", qsTr("Descrição"), fields.description || "")
        return rows
    }

    function openLibraryFolder() {
        dispatchAction({"id": "library.root.add", "label": qsTr("Adicionar pasta"),
                        "enabled": true, "requiresConfirmation": true})
    }

    function dispatchAction(action) {
        if (!action || action.enabled !== true) {
            page.actionRequested(action)
            return
        }
        pendingAction = action
        if (["content.update.import", "content.dlc.import",
             "content.save.import", "content.shader.import", "mod.import", "cheat.import"].indexOf(action.id) >= 0
                && !(selectedGame.titleId || "")) {
            page.actionRequested({
                "id": action.id,
                "label": action.label,
                "enabled": false,
                "reason": qsTr("Este arquivo foi reconhecido como jogo, mas o Title ID ainda não foi identificado. Renomeie o arquivo ou uma pasta-pai incluindo o Title ID de 16 dígitos e faça uma nova varredura."),
                "requiresConfirmation": true
            })
            pendingAction = null
            return
        }
        if (action.id === "library.root.add") {
            sourceFolderDialog.open()
        } else if (action.id === "keys.import" || action.id === "firmware.import"
                || action.id === "mod.import") {
            sourceChoiceDialog.open()
        } else if (["content.update.import", "content.dlc.import",
                    "content.save.import", "content.shader.import", "nsz.convert",
                    "cheat.import", "library.file.add"].indexOf(action.id) >= 0) {
            sourceFileDialog.open()
        } else if (String(action.id).startsWith("game.media.import:")) {
            mediaFileDialog.open()
        } else {
            page.actionRequested(action)
        }
    }

    function submitSelectedSource(version) {
        if (!pendingAction || pendingPath === "")
            return
        const request = {
            "id": pendingAction.id,
            "label": pendingAction.label,
            "enabled": true,
            "reason": null,
            "requiresConfirmation": true,
            "path": pendingPath,
            "titleId": selectedGame.titleId || "",
            "emulatorId": selectedGame.emulatorId || "",
            "gameId": selectedGame.id || ""
        }
        // The file keeps its location; the page's platform tells the catalog what it is.
        if (pendingAction.id === "library.file.add")
            request.platformId = String(selectedPlatform.id || "")
        if (version !== undefined && version !== null && String(version).trim() !== "")
            request.version = String(version).trim()
        page.actionRequested(request)
        pendingAction = null
        pendingPath = ""
    }

    function localPath(url) {
        const value = String(url || "")
        if (!value.startsWith("file://"))
            return ""
        return decodeURIComponent(value.replace(/^file:\/\/(?:localhost)?/, ""))
    }

    Dialog {
        id: sourceChoiceDialog
        width: Math.min(560, Math.max(320, page.width - 48))
        title: qsTr("Escolher origem local")
        modal: true
        anchors.centerIn: parent
        standardButtons: Dialog.NoButton
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: qsTr("Selecione um arquivo real, um ZIP ou uma pasta. O conteúdo será validado antes da importação.")
                color: page.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Arquivo ou ZIP")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        sourceChoiceDialog.close()
                        sourceFileDialog.open()
                    }
                }
                Button {
                    text: qsTr("Pasta")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        sourceChoiceDialog.close()
                        sourceFolderDialog.open()
                    }
                }
            }
            Button {
                text: qsTr("Cancelar")
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                onClicked: sourceChoiceDialog.close()
            }
        }
    }

    FileDialog {
        id: sourceFileDialog
        title: pendingAction && pendingAction.id === "library.file.add"
            ? qsTr("Adicionar jogo de %1").arg(selectedPlatform.shortName || selectedPlatform.name || "")
            : qsTr("Selecionar conteúdo local")
        fileMode: FileDialog.OpenFile
        nameFilters: pendingAction && pendingAction.id === "keys.import"
            ? [qsTr("Keys e arquivos compactados (*.keys *.zip)"), qsTr("Todos os arquivos (*)")]
            : pendingAction && pendingAction.id === "firmware.import"
                ? [qsTr("Firmware PS3/Sony (*.pup *.nca *.zip)"), qsTr("Todos os arquivos (*)")]
                : pendingAction && pendingAction.id === "mod.import"
                    ? [qsTr("Pacotes de mod (*.zip)"), qsTr("Todos os arquivos (*)")]
                    : pendingAction && pendingAction.id === "cheat.import"
                        ? [qsTr("Cheats Atmosphere (*.txt)"), qsTr("Todos os arquivos (*)")]
                : page.platformContentFilters()
        onAccepted: {
            pendingPath = page.localPath(selectedFile)
            if (pendingAction && (pendingAction.id === "firmware.import"
                    || pendingAction.id === "content.update.import"))
                versionDialog.open()
            else
                submitSelectedSource("")
        }
    }

    FolderDialog {
        id: sourceFolderDialog
        title: qsTr("Selecionar pasta local")
        onAccepted: {
            pendingPath = page.localPath(selectedFolder)
            if (pendingAction && pendingAction.id === "firmware.import")
                versionDialog.open()
            else
                submitSelectedSource("")
        }
    }

    FileDialog {
        id: mediaFileDialog
        title: qsTr("Selecionar imagem para capa")
        fileMode: FileDialog.OpenFile
        nameFilters: [
            qsTr("Imagens (*.jpg *.jpeg *.png *.webp)"),
            qsTr("Todos os arquivos (*)"),
        ]
        onAccepted: {
            const request = {
                "id": pendingAction ? pendingAction.id : "",
                "label": qsTr("Importar mídia personalizada"),
                "enabled": true,
                "requiresConfirmation": true,
                "path": page.localPath(selectedFile),
                "gameId": page.selectedGame.id,
            }
            page.actionRequested(request)
            pendingAction = null
        }
    }

    Dialog {
        id: versionDialog
        title: pendingAction && pendingAction.id === "firmware.import"
            ? qsTr("Versão do firmware") : qsTr("Versão do update")
        modal: true
        anchors.centerIn: parent
        standardButtons: Dialog.NoButton
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: pendingAction && pendingAction.id === "firmware.import"
                    ? qsTr("Informe a versão exibida pela origem do seu firmware, por exemplo 18.1.0.")
                    : qsTr("Informe a versão do update para que ela apareça no inventário.")
                color: page.textColor
                wrapMode: Text.WordWrap
                Layout.preferredWidth: 440
            }
            TextField {
                id: versionField
                placeholderText: qsTr("Ex.: 18.1.0")
                color: page.textColor
                Layout.fillWidth: true
                Accessible.name: qsTr("Versão do conteúdo")
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: versionDialog.close()
                }
                Button {
                    text: qsTr("Continuar")
                    enabled: versionField.text.trim().length > 0
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        versionDialog.close()
                        submitSelectedSource(versionField.text)
                        versionField.text = ""
                    }
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: page.compactLayout ? 104 : 142
            color: page.backgroundColor

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: page.compactLayout ? 14 : 26
                anchors.rightMargin: page.compactLayout ? 14 : 24
                anchors.topMargin: page.compactLayout ? 10 : 18
                anchors.bottomMargin: page.compactLayout ? 10 : 14
                spacing: page.compactLayout ? 12 : 18

                Rectangle {
                    Layout.preferredWidth: page.compactLayout ? 60 : 84
                    Layout.preferredHeight: page.compactLayout ? 60 : 84
                    radius: page.compactLayout ? 13 : 18
                    color: page.raisedColor
                    border.color: page.headerContext.state === "ready"
                        ? page.greenColor : page.cyanColor
                    border.width: 2

                    ModernIcon {
                        anchors.centerIn: parent
                        width: page.compactLayout ? 34 : 44
                        height: page.compactLayout ? 34 : 44
                        iconName: page.headerContext.iconKey || "applications-games"
                        iconColor: page.cyanColor
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3

                    Label {
                        text: qsTr("Emulação")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(page.compactLayout ? 10 : 12)
                        font.bold: true
                        font.letterSpacing: 1.2
                    }
                    Label {
                        text: page.headerContext.name || qsTr("Plataforma")
                        color: page.textColor
                        font.pixelSize: page.scaledTextSize(page.compactLayout ? 23 : 29)
                        font.bold: true
                    }
                    Label {
                        visible: !page.compactLayout
                        text: qsTr("Uma central para preparar, jogar e preservar sua biblioteca com segurança.")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(14)
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Label {
                        visible: !page.compactLayout
                        text: page.servicePlatformActive
                            ? (page.selectedService.detail || "")
                            : page.globalManagementActive
                            ? qsTr("Recursos, diretórios e componentes compartilhados")
                            // contextLabel do payload descreve só a plataforma padrão; o contexto segue a seleção.
                            : page.headerContext && page.headerContext.name && page.scopes[page.scopeIndex]
                            ? qsTr("%1 · %2").arg(page.headerContext.name).arg(page.scopes[page.scopeIndex].label)
                            : qsTr("Dados locais • sem downloads automáticos de conteúdo")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(11)
                    }
                }

                ColumnLayout {
                    spacing: 5
                    Label {
                        text: qsTr("Plataforma")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(11)
                    }
                    SteamComboBox {
                        id: platformPicker
                        model: page.platformChoices
                        textRole: "name"
                        currentIndex: page.platformPickerIndex()
                        enabled: page.platformChoices.length > 1
                        Accessible.description: enabled ? ""
                            : qsTr("Nenhuma plataforma de emulação publicada além da "
                                + "gestão geral.")
                        ToolTip.visible: hovered && !enabled
                        ToolTip.text: Accessible.description
                        palette.button: page.raisedColor
                        palette.buttonText: page.textColor
                        palette.base: page.raisedColor
                        palette.text: page.textColor
                        palette.highlight: page.cyanDarkColor
                        palette.highlightedText: page.textColor
                        Layout.preferredWidth: page.compactLayout ? 180 : 220
                        Layout.minimumHeight: page.minimumTouchTarget
                        Accessible.name: qsTr("Selecionar plataforma de emulação")
                        objectName: "platformPicker"
                        // A escolha do usuário atribui currentIndex e desfaz o binding, e
                        // a troca do modelo zera o índice; sem ressincronizar, o refresh
                        // após uma ação voltava o seletor a "Gestão geral" com a página
                        // ainda na plataforma escolhida.
                        function restoreSelectionBinding() {
                            currentIndex = Qt.binding(function() {
                                return page.platformPickerIndex()
                            })
                        }
                        // Trocar o modelo também zera o índice por dentro do ComboBox.
                        onModelChanged: restoreSelectionBinding()
                        onCountChanged: restoreSelectionBinding()
                        onActivated: {
                            if (currentIndex === 0) {
                                page.servicePlatformId = ""
                                page.globalManagementActive = true
                                restoreSelectionBinding()
                                return
                            }
                            if (currentIndex <= page.platforms.length) {
                                page.servicePlatformId = ""
                                page.platformIndex = currentIndex - 1
                                page.globalManagementActive = false
                                page.resetContext()
                                restoreSelectionBinding()
                                return
                            }
                            const service = page.servicePlatforms[
                                currentIndex - page.platforms.length - 1]
                            page.openServicePlatform(service ? service.id : "")
                            restoreSelectionBinding()
                        }
                    }
                }

                Rectangle {
                    Layout.preferredWidth: page.compactLayout ? 112 : 150
                    Layout.preferredHeight: page.compactLayout ? 62 : 72
                    radius: 10
                    color: page.technicalPlatformActive ? page.readinessSurface() : page.raisedColor
                    border.color: page.technicalPlatformActive ? page.readinessColor() : page.cyanColor

                    Column {
                        anchors.centerIn: parent
                        spacing: 2
                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: page.servicePlatformActive
                                ? qsTr("jogo")
                                : page.globalManagementActive
                                ? page.globalManagement.technicalPlatformCount
                                : page.readinessValueText()
                            color: page.technicalPlatformActive
                                ? page._readableOn(page.readinessColor(), page.readinessSurface())
                                : page.cyanColor
                            font.pixelSize: page.scaledTextSize(page.compactLayout ? 20 : 24)
                            font.bold: true
                        }
                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: page.servicePlatformActive
                                ? qsTr("direto")
                                : page.globalManagementActive ? qsTr("técnicas") : qsTr("prontidão")
                            color: page.technicalPlatformActive
                                ? page._contrastTextColor(page.readinessSurface())
                                : page.mutedColor
                            font.pixelSize: page.scaledTextSize(11)
                        }
                    }
                }
            }
        }

        Rectangle { color: page.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

        Rectangle {
            visible: page.technicalPlatformActive
            Layout.fillWidth: true
            Layout.preferredHeight: page.compactLayout ? 58 : 68
            color: page.surfaceColor

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: page.compactLayout ? 12 : 24
                anchors.rightMargin: page.compactLayout ? 12 : 24
                spacing: page.compactLayout ? 6 : 10

                Label {
                    text: qsTr("Escopo")
                    color: page.mutedColor
                    font.bold: true
                    Layout.rightMargin: page.compactLayout ? 0 : 4
                }

                Repeater {
                    id: scopeRepeater
                    model: page.scopes
                    delegate: Button {
                        required property int index
                        required property var modelData
                        text: modelData.label
                        icon.name: modelData.icon || "applications-games"
                        icon.color: checked ? page.cyanColor : page.mutedColor
                        checkable: true
                        checked: page.scopeIndex === index
                        enabled: modelData.enabled !== false
                        Layout.fillWidth: page.compactLayout
                        Layout.preferredWidth: page.compactLayout ? -1
                            : Math.max(112, implicitWidth + 12)
                        Layout.minimumHeight: page.minimumTouchTarget
                        Accessible.name: qsTr("Aplicar no escopo %1").arg(text)
                        Accessible.description: modelData.reason || ""
                        onClicked: page.selectScope(index, this)
                        background: Rectangle {
                            color: parent.checked ? page.cyanDarkColor : page.backgroundColor
                            border.color: parent.checked || parent.activeFocus
                                ? page.cyanColor : page.borderColor
                            border.width: parent.checked || parent.activeFocus ? 2 : 1
                            radius: 7
                        }
                        contentItem: RowLayout {
                            spacing: page.compactLayout ? 4 : 8
                            ModernIcon {
                                iconName: page.visualIcon(modelData.icon || modelData.iconKey)
                                iconColor: parent.parent.checked ? page.cyanColor : page.mutedColor
                                Layout.preferredWidth: page.compactLayout ? 17 : 19
                                Layout.preferredHeight: page.compactLayout ? 17 : 19
                            }
                            Label {
                                text: modelData.label
                                color: parent.parent.checked
                                    ? page._contrastTextColor(page.cyanDarkColor) : page.textColor
                                font.bold: parent.parent.checked
                                horizontalAlignment: Text.AlignHCenter
                                Layout.fillWidth: true
                            }
                        }
                    }
                }

                Item { Layout.fillWidth: true }

                SteamComboBox {
                    visible: page.scopeId() === "emulator" && page.width >= 1250
                    model: page.emulators
                    textRole: "name"
                    currentIndex: page.emulatorIndex
                    enabled: page.emulators.length > 0
                    palette.button: page.raisedColor
                    palette.buttonText: page.textColor
                    palette.base: page.raisedColor
                    palette.text: page.textColor
                    Layout.preferredWidth: 220
                    Layout.minimumHeight: 48
                    Accessible.name: qsTr("Selecionar emulador")
                    onActivated: {
                        page.selectEmulator(currentIndex)
                    }
                }

            }
        }

        Rectangle {
            visible: page.technicalPlatformActive
            color: page.borderColor
            Layout.fillWidth: true
            Layout.preferredHeight: 1
        }

        RowLayout {
            visible: page.technicalPlatformActive && page.compactLayout && !page.isGameLibrary()
            Layout.fillWidth: true
            Layout.leftMargin: 12
            Layout.rightMargin: 12
            Layout.topMargin: 7
            Layout.bottomMargin: 7
            spacing: 8
            Label {
                text: qsTr("Área")
                color: page.mutedColor
                font.bold: true
            }
            SteamComboBox {
                id: compactAreaPicker
                model: page.areas
                textRole: "label"
                currentIndex: page.areaIndex
                Layout.fillWidth: true
                Layout.minimumHeight: page.minimumTouchTarget
                Accessible.name: qsTr("Selecionar área de emulação")
                onActivated: page.areaIndex = currentIndex
            }
            Label {
                text: page.contextTitle()
                color: page.cyanColor
                font.bold: true
                elide: Text.ElideRight
                Layout.maximumWidth: 220
            }
        }

        Rectangle {
            visible: page.technicalPlatformActive && page.compactLayout && !page.isGameLibrary()
            color: page.borderColor
            Layout.fillWidth: true
            Layout.preferredHeight: 1
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            Rectangle {
                visible: page.showAreaSidebar
                Layout.preferredWidth: page.width < 1180 ? 184 : 216
                Layout.fillHeight: true
                color: page.sidebarColor || page.surfaceColor
                border.color: page.borderColor

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 8

                    Label {
                        text: qsTr("ÁREAS")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(10)
                        font.bold: true
                        font.letterSpacing: 1.0
                        Layout.leftMargin: 8
                        Layout.topMargin: 5
                    }

                    ListView {
                        id: areaList
                        model: page.areas
                        clip: true
                        spacing: 4
                        currentIndex: page.areaIndex
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        delegate: Button {
                            required property int index
                            required property var modelData
                            width: ListView.view.width
                            height: 48
                            text: modelData.label
                            icon.name: page.visualIcon(modelData.icon || modelData.iconKey)
                            icon.color: checked ? page.cyanColor : page.mutedColor
                            display: AbstractButton.TextBesideIcon
                            checkable: true
                            checked: page.areaIndex === index
                            leftPadding: 12
                            rightPadding: 8
                            spacing: 10
                            Accessible.name: qsTr("Abrir área %1").arg(text)
                            onClicked: page.areaIndex = index
                            background: Rectangle {
                                color: parent.checked ? "#122b3d" : "transparent"
                                border.color: parent.checked || parent.activeFocus
                                    ? page.cyanColor : "transparent"
                                border.width: parent.checked || parent.activeFocus ? 2 : 0
                                radius: 7
                            }
                            contentItem: RowLayout {
                                spacing: 10
                                ModernIcon {
                                    iconName: page.visualIcon(modelData.icon || modelData.iconKey)
                                    iconColor: parent.parent.checked ? page.cyanColor : page.mutedColor
                                    Layout.preferredWidth: 20
                                    Layout.preferredHeight: 20
                                }
                                Label {
                                    text: modelData.label
                                    color: parent.parent.checked ? page._contrastTextColor("#122b3d")
                                        : page._contrastTextColor(page.sidebarColor || page.surfaceColor)
                                    font.bold: parent.parent.checked
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }
                }
            }

            ScrollView {
                id: globalManagementScroll
                visible: page.globalManagementActive
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth
                background: Rectangle { color: page.backgroundColor }

                ColumnLayout {
                    width: Math.min(globalManagementScroll.availableWidth, page.contentMaxWidth)
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 16

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        Layout.topMargin: page.responsiveGutter
                        spacing: 4

                        Label {
                            text: qsTr("Gestão de emulação")
                            color: page.textColor
                            font.pixelSize: page.scaledTextSize(page.compactLayout ? 22 : 28)
                            font.bold: true
                        }
                        Label {
                            text: qsTr("%1 plataformas técnicas • %2 destinos editoriais • %3 experiências históricas")
                                .arg(page.globalManagement.technicalPlatformCount || 0)
                                .arg(page.globalManagement.editorialDestinationCount || 0)
                                .arg(page.globalManagement.editorialExperienceCount || 0)
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        Label {
                            text: page.globalManagement.editorialSource
                                ? page.globalManagement.editorialSource.detail : ""
                            color: page.mutedColor
                            font.pixelSize: page.scaledTextSize(11)
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    // Primeiro fold: instalar/reparar emuladores (antes dos cards de plataforma).
                    Rectangle {
                        id: globalComponentsPanel
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        Layout.preferredHeight: globalComponents.implicitHeight + 24
                        color: page.surfaceColor
                        border.color: page.cyanColor
                        border.width: 1
                        radius: 10
                        activeFocusOnTab: true
                        Accessible.name: qsTr("Instalar e reparar emuladores")
                        ColumnLayout {
                            id: globalComponents
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            Label {
                                readonly property var summary: page.globalEmulatorInstallSummary()
                                text: summary.total > 0
                                    ? qsTr("Emuladores · %1 gerenciados · %2 externos · %3 ausentes%4")
                                        .arg(summary.installed)
                                        .arg(summary.external)
                                        .arg(summary.missing)
                                        .arg(summary.attention > 0
                                            ? qsTr(" · %1 com atenção").arg(summary.attention) : "")
                                    : qsTr("Emuladores")
                                color: page.textColor
                                font.bold: true
                                font.pixelSize: page.scaledTextSize(16)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Label {
                                text: qsTr("Use Abrir existente para reaproveitar um emulador externo. Instalação e reparo seguem o plano da Central.")
                                color: page.mutedColor
                                font.pixelSize: page.scaledTextSize(11)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Repeater {
                                model: page.globalManagement.emulators || []
                                delegate: ColumnLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 3
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label {
                                            text: modelData.name
                                            color: page.textColor
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                        }
                                        Label {
                                            text: modelData.statusLabel
                                            color: page.stateColor(modelData.state)
                                            font.pixelSize: page.scaledTextSize(11)
                                        }
                                    }
                                    RowLayout {
                                        visible: !!modelData.action
                                        Layout.fillWidth: true
                                        Label {
                                            text: modelData.action && modelData.action.reason
                                                ? modelData.action.reason : ""
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Button {
                                            text: modelData.action ? modelData.action.label : ""
                                            objectName: "emulation.emulator."
                                                + modelData.id + ".action"
                                            Accessible.name: modelData.action
                                                ? qsTr("%1: %2")
                                                    .arg(modelData.displayName || modelData.id)
                                                    .arg(modelData.action.label) : ""
                                            enabled: modelData.action && modelData.action.enabled !== false
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.description: modelData.action
                                                ? modelData.action.reason || "" : ""
                                            onClicked: page.componentActionRequested(modelData)
                                        }
                                    }
                                }
                            }
                            Label {
                                visible: (page.globalManagement.emulators || []).length === 0
                                text: qsTr("Nenhum componente verificado ainda.")
                                color: page.mutedColor
                            }
                        }
                    }

                    Label {
                        text: qsTr("Launchers")
                        color: page.textColor
                        font.bold: true
                        font.pixelSize: page.scaledTextSize(16)
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        spacing: 12
                        Button {
                            objectName: "emulation.platform.minecraft.open"
                            text: qsTr("Minecraft")
                            Layout.fillWidth: true
                            Layout.minimumHeight: page.minimumTouchTarget
                            Accessible.name: qsTr("Abrir Minecraft")
                            Accessible.description: qsTr("Contas, controles e diagnóstico")
                            onClicked: page.openServicePlatform("minecraft")
                        }
                        Button {
                            objectName: "emulation.platform.roblox.open"
                            text: qsTr("Roblox")
                            Layout.fillWidth: true
                            Layout.minimumHeight: page.minimumTouchTarget
                            Accessible.name: qsTr("Abrir Roblox")
                            Accessible.description: qsTr("Favoritos e abertura da experiência")
                            onClicked: page.openServicePlatform("roblox")
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        columns: page.width >= 1900 ? 3 : page.width >= 1050 ? 2 : 1
                        columnSpacing: 12
                        rowSpacing: 12

                        Repeater {
                            model: page.globalManagement.platformCards || []
                            delegate: Rectangle {
                                required property var modelData
                                Layout.fillWidth: true
                                Layout.preferredHeight: globalCardContent.implicitHeight + 24
                                color: page.surfaceColor
                                border.color: page.stateColor(modelData.state)
                                border.width: 1
                                radius: 10

                                ColumnLayout {
                                    id: globalCardContent
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 7

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label {
                                            text: modelData.name
                                            color: page.textColor
                                            font.bold: true
                                            font.pixelSize: page.scaledTextSize(16)
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: Readiness.percentText(modelData.readiness, "—")
                                            color: page.stateColor(modelData.state)
                                            font.bold: true
                                        }
                                    }
                                    Label {
                                        text: qsTr("%1 • %2 jogo(s) reais").arg(modelData.identity).arg(modelData.gameCount)
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(11)
                                    }
                                    Label {
                                        text: qsTr("Runtime: %1").arg(page.formatPlatformRuntime(modelData.runtime))
                                        color: page.textColor
                                        font.pixelSize: page.scaledTextSize(12)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        text: modelData.coreRequired.length > 0
                                            ? qsTr("Core: %1").arg(modelData.coreRequired.join(", "))
                                            : qsTr("Core: não requerido")
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(11)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        text: qsTr("Keys: %1 • Firmware: %2 • BIOS: %3")
                                            .arg(modelData.keysStatus.status || qsTr("não aplicável"))
                                            .arg(modelData.firmwareStatus.status || qsTr("não aplicável"))
                                            .arg(modelData.biosStatus ? modelData.biosStatus.status : qsTr("não requerida"))
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(11)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        visible: !!modelData.blocker
                                        text: qsTr("Bloqueador: %1").arg(modelData.blocker || "")
                                        color: page.amberColor
                                        font.pixelSize: page.scaledTextSize(11)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        // A ação primária vem do payload e passa pelo
                                        // despachante real. Quando a plataforma está
                                        // travada por emulador ausente e instalável, o
                                        // workspace publica "Instalar <emulador>" aqui —
                                        // abrir a plataforma não resolveria o bloqueador.
                                        Button {
                                            text: modelData.action.label
                                            enabled: modelData.action.enabled !== false
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            // "Instalar" sozinho nao diz instalar o que:
                                            // 36 cards repetem o mesmo rotulo.
                                            objectName: "emulation.platform."
                                                + modelData.id + ".primary"
                                            Accessible.name: qsTr("%1: %2")
                                                .arg(modelData.name).arg(modelData.action.label)
                                            Accessible.description: modelData.action.reason || modelData.blocker || ""
                                            onClicked: page.actionRequested(modelData.action)
                                        }
                                        Button {
                                            visible: !!modelData.secondaryAction
                                            text: modelData.secondaryAction
                                                ? modelData.secondaryAction.label : ""
                                            enabled: !!modelData.secondaryAction
                                                && modelData.secondaryAction.enabled !== false
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            objectName: "emulation.platform."
                                                + modelData.id + ".secondary"
                                            Accessible.name: modelData.secondaryAction
                                                ? qsTr("%1: %2").arg(modelData.name)
                                                    .arg(modelData.secondaryAction.label) : ""
                                            Accessible.description: modelData.secondaryAction
                                                ? (modelData.secondaryAction.reason || "") : ""
                                            onClicked: page.actionRequested(modelData.secondaryAction)
                                        }
                                        Button {
                                            visible: page.platformMissingEmulator(modelData)
                                                && !modelData.secondaryAction
                                            text: qsTr("Ver emuladores")
                                            Accessible.name: text
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.description: qsTr("Rola até a lista de instalação e reparo")
                                            onClicked: page.scrollGlobalManagementToInstall()
                                        }
                                    }
                                }
                            }
                        }
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        columns: page.width >= 1300 ? 2 : 1
                        columnSpacing: 12
                        rowSpacing: 12

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: globalDirectories.implicitHeight + 24
                            color: page.surfaceColor
                            border.color: page.borderColor
                            radius: 10
                            ColumnLayout {
                                id: globalDirectories
                                anchors.fill: parent
                                anchors.margins: 12
                                Label { text: qsTr("Diretórios monitorados"); color: page.textColor; font.bold: true }
                                Repeater {
                                    model: page.globalManagement.directories || []
                                    delegate: Label {
                                        required property var modelData
                                        text: modelData.path || modelData.label || qsTr("Diretório sem caminho publicado")
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(11)
                                        wrapMode: Text.WrapAnywhere
                                        Layout.fillWidth: true
                                    }
                                }
                                Label {
                                    visible: (page.globalManagement.directories || []).length === 0
                                    text: qsTr("Nenhum diretório monitorado.")
                                    color: page.mutedColor
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: globalProviders.implicitHeight + 24
                            color: page.surfaceColor
                            border.color: page.borderColor
                            radius: 10
                            ColumnLayout {
                                id: globalProviders
                                anchors.fill: parent
                                anchors.margins: 12
                                Label { text: qsTr("Mídia e credenciais"); color: page.textColor; font.bold: true }
                                Repeater {
                                    model: page.globalManagement.mediaProviders || []
                                    delegate: RowLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        Label { text: modelData.name || modelData.id; color: page.textColor; Layout.fillWidth: true }
                                        Label { text: modelData.healthStatus || modelData.credentialState || qsTr("desconhecido"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(11) }
                                    }
                                }
                                Label {
                                    visible: (page.globalManagement.mediaProviders || []).length === 0
                                    text: qsTr("A saúde dos provedores será exibida após a verificação.")
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }
                    Item { Layout.preferredHeight: page.bottomSafeInset }
                }
            }

            ScrollView {
                id: servicePlatformScroll
                objectName: "servicePlatformScroll"
                visible: page.servicePlatformActive
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth
                background: Rectangle { color: page.backgroundColor }
                ColumnLayout {
                    width: Math.min(servicePlatformScroll.availableWidth, page.contentMaxWidth)
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 16

                    ColumnLayout {
                        visible: page.servicePlatformId === "minecraft"
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        Layout.topMargin: page.responsiveGutter
                        spacing: 12
                        Label {
                            text: qsTr("Minecraft")
                            color: page.textColor
                            font.pixelSize: page.scaledTextSize(page.compactLayout ? 22 : 28)
                            font.bold: true
                        }
                        Label {
                            text: qsTr("Prepare o launcher, escolha a conta e ajuste os controles. Java usa o Prism Launcher; Bedrock usa o cliente Android.")
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        MinecraftComponentRows {
                            id: minecraftServiceRows
                            rows: page.minecraftComponents
                            textColor: page.textColor
                            mutedColor: page.mutedColor
                            Layout.fillWidth: true
                            onComponentAction: function(row) {
                                page.minecraftComponentActionRequested(row)
                            }
                            onAddProfile: function(componentId) {
                                page.minecraftAddProfile(componentId)
                            }
                            onOpenProfile: function(componentId, profileId) {
                                page.minecraftOpenProfile(componentId, profileId)
                            }
                            onPollPreparation: function(componentId, jobId, retryOpening) {
                                page.minecraftPollPreparation(componentId, jobId, retryOpening)
                            }
                            onLoadControls: function(componentId, profileId, profileName) {
                                page.minecraftLoadControls(componentId, profileId, profileName)
                            }
                            onLoadMatchDiagnostics: function(requestId) {
                                page.minecraftLoadMatchDiagnostics(requestId)
                            }
                            onSaveControls: function(componentId, profileId, controls) {
                                page.minecraftSaveControls(componentId, profileId, controls)
                            }
                        }
                    }

                    ColumnLayout {
                        visible: page.servicePlatformId === "roblox"
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        Layout.topMargin: page.responsiveGutter
                        spacing: 12
                        Label {
                            text: qsTr("Roblox")
                            color: page.textColor
                            font.pixelSize: page.scaledTextSize(page.compactLayout ? 22 : 28)
                            font.bold: true
                        }
                        Label {
                            text: qsTr("Salve um link público de experiência. A página abre no navegador; o cliente só é oferecido quando há instalação detectada.")
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            TextField {
                                objectName: "roblox-favorite-link"
                                placeholderText: qsTr("https://www.roblox.com/games/…")
                                text: page.robloxLinkDraft
                                onTextChanged: page.robloxLinkDraft = text
                                selectByMouse: true
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Link público do Roblox")
                            }
                            Button {
                                objectName: "roblox-save-favorite"
                                text: qsTr("Salvar favorito")
                                enabled: page.robloxLinkDraft.trim() !== "" && !page.robloxPending
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: text
                                onClicked: page.robloxRequested("roblox.favorite.save", {
                                    "url": page.robloxLinkDraft.trim()
                                })
                            }
                        }
                        Label {
                            visible: page.robloxPending || Boolean(page.robloxView.pendingOpening)
                            text: page.robloxPending
                                ? qsTr("Consultando favoritos…")
                                : page.robloxView.openingReady
                                ? qsTr("A experiência abriu sem passar pelo seletor?")
                                : qsTr("Aguardando a sessão do cliente para confirmar a abertura.")
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        RowLayout {
                            visible: Boolean(page.robloxView.pendingOpening) && !page.robloxPending
                            Button {
                                objectName: "roblox-confirm-direct"
                                text: qsTr("Abriu direto")
                                enabled: page.robloxView.openingReady === true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: text
                                onClicked: page.robloxRequested("roblox.favorite.record-opening", {
                                    "id": page.robloxView.pendingOpening.id,
                                    "attemptId": page.robloxView.pendingOpening.attemptId,
                                    "opened": true
                                })
                            }
                            Button {
                                objectName: "roblox-deny-direct"
                                text: qsTr("Não abriu direto")
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: text
                                onClicked: page.robloxRequested("roblox.favorite.record-opening", {
                                    "id": page.robloxView.pendingOpening.id,
                                    "attemptId": page.robloxView.pendingOpening.attemptId,
                                    "opened": false
                                })
                            }
                        }
                        Repeater {
                            model: page.robloxView.favorites || []
                            delegate: RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                Label {
                                    text: modelData.label
                                    color: page.textColor
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Button {
                                    objectName: "roblox-open-page"
                                    text: qsTr("Abrir página")
                                    enabled: page.robloxView.canOpenPage === true && !page.robloxPending
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Abrir página de %1").arg(modelData.label)
                                    onClicked: page.robloxRequested("roblox.favorite.page", {
                                        "id": modelData.id
                                    })
                                }
                                Button {
                                    objectName: "roblox-open-client"
                                    text: modelData.opensDirectly ? qsTr("Abre direto") : qsTr("Tentar no cliente")
                                    visible: modelData.canOpenClient === true
                                    enabled: !page.robloxPending
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Abrir %1 no cliente").arg(modelData.label)
                                    onClicked: page.robloxRequested("roblox.favorite.client", {
                                        "id": modelData.id
                                    })
                                }
                                Button {
                                    objectName: "roblox-remove-favorite"
                                    text: qsTr("Remover")
                                    enabled: !page.robloxPending
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Remover %1").arg(modelData.label)
                                    onClicked: page.robloxRequested("roblox.favorite.remove", {
                                        "id": modelData.id
                                    })
                                }
                            }
                        }
                        Label {
                            visible: (page.robloxView.favorites || []).length === 0 && !page.robloxPending
                            text: qsTr("Nenhum favorito salvo.")
                            color: page.mutedColor
                        }
                    }
                    Item { Layout.preferredHeight: page.bottomSafeInset }
                }
            }

            ScrollView {
                id: contentScroll
                visible: page.technicalPlatformActive && !(page.compactLayout && page.isGameLibrary()
                    && page.gameDetailsOpen)
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth
                background: Rectangle { color: page.backgroundColor }
                Connections {
                    target: contentScroll.contentItem
                    function onContentYChanged() {
                        const flickable = contentScroll.contentItem
                        if (flickable.contentY + flickable.height
                                >= flickable.contentHeight - 240)
                            page.growGameWindow()
                    }
                }

                ColumnLayout {
                    width: Math.min(contentScroll.availableWidth, page.contentMaxWidth)
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 16

                    Rectangle {
                        visible: page.compactLayout && !page.isGameLibrary()
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 8
                        implicitHeight: compactActionContent.implicitHeight + 20
                        color: page.surfaceColor
                        border.color: page.borderColor
                        radius: 8

                        RowLayout {
                            id: compactActionContent
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 10
                            Label {
                                text: page.primaryAction().reason || page.areaDescription(page.selectedArea.id)
                                color: page.primaryAction().enabled === false
                                    ? page.mutedColor : page.cyanColor
                                font.pixelSize: page.scaledTextSize(11)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            DarkButton {
                                id: compactPrimaryAction
                                text: page.primaryAction().label
                                enabled: page.primaryAction().enabled !== false
                                // CTA sobre ciano escuro: cor de texto com contraste em ambos os temas.
                                palette.buttonText: page._contrastTextColor(page.cyanDarkColor)
                                Layout.preferredWidth: Math.min(250, contentScroll.width * 0.34)
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: text
                                Accessible.description: page.primaryAction().reason || ""
                                onClicked: page.dispatchAction(page.primaryAction())
                                background: Rectangle {
                                    color: parent.enabled ? page.cyanDarkColor : page.raisedColor
                                    border.color: parent.activeFocus ? page.textColor : page.cyanColor
                                    border.width: parent.activeFocus ? 2 : 1
                                    radius: 7
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        visible: page.isGameLibrary()
                        Layout.fillWidth: true
                        Layout.leftMargin: page.compactLayout ? 12 : 18
                        Layout.rightMargin: page.compactLayout ? 12 : 18
                        Layout.topMargin: page.compactLayout ? 10 : 16
                        spacing: 10

                        RowLayout {
                            visible: !page.compactLayout
                            Layout.fillWidth: true
                            spacing: 12
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    text: qsTr("Biblioteca por jogo")
                                    color: page.textColor
                                    font.pixelSize: page.scaledTextSize(24)
                                    font.bold: true
                                }
                                Label {
                                    text: qsTr("%1 de %2 jogo(s) • %3 capa(s) reais • selecione uma linha para abrir os ajustes")
                                        .arg(page.filteredGameRows.length).arg(page.games.length)
                                        .arg(page.coverCount())
                                    color: page.mutedColor
                                    font.pixelSize: page.scaledTextSize(12)
                                }
                            }
                            TextField {
                                id: gameSearchField
                                placeholderText: qsTr("Buscar por nome ou Title ID")
                                text: page.gameSearchText
                                color: page.textColor
                                placeholderTextColor: page.mutedColor
                                selectByMouse: true
                                Layout.preferredWidth: Math.min(360, contentScroll.width * 0.38)
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Buscar jogos")
                                activeFocusOnTab: true
                                inputMethodHints: Qt.ImhNoPredictiveText
                                onTextChanged: page.gameSearchText = text
                                onActiveFocusChanged: {
                                    if (activeFocus && enabled && !readOnly)
                                        Qt.inputMethod.show()
                                }
                                Keys.onReturnPressed: function(event) {
                                    gameSearchField.forceActiveFocus(Qt.ShortcutFocusReason)
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: function(event) {
                                    gameSearchField.forceActiveFocus(Qt.ShortcutFocusReason)
                                    event.accepted = true
                                }
                                background: Rectangle {
                                    color: page.surfaceColor
                                    border.color: gameSearchField.activeFocus
                                        ? page.cyanColor : page.borderColor
                                    border.width: gameSearchField.activeFocus ? 2 : 1
                                    radius: 7
                                }
                            }
                            Button {
                                text: qsTr("Sincronizar Steam (%1)").arg(page.steamSelectedCount())
                                icon.name: "steam"
                                enabled: page.steamSelectedCount() > 0
                                    || page.steamPublishedCount() > 0
                                palette.button: enabled ? page.cyanDarkColor : page.raisedColor
                                palette.buttonText: enabled ? page.textColor : page.mutedColor
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.description: qsTr("A Steam deve estar fechada; somente jogos marcados serão sincronizados.")
                                onClicked: page.dispatchAction({
                                    "id": "steam.shortcuts.sync",
                                    "label": text,
                                    "enabled": true,
                                    "requiresConfirmation": true
                                })
                            }
                            Button {
                                text: qsTr("Varrer")
                                icon.name: "view-refresh"
                                palette.button: page.raisedColor
                                palette.buttonText: page.textColor
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Varrer biblioteca novamente")
                                onClicked: page.dispatchAction({
                                    "id": "library.scan", "label": text, "enabled": true
                                })
                            }
                        }

                        ColumnLayout {
                            visible: page.compactLayout
                            Layout.fillWidth: true
                            spacing: 8

                            Label {
                                text: qsTr("Biblioteca por jogo")
                                color: page.textColor
                                font.pixelSize: page.scaledTextSize(21)
                                font.bold: true
                                Layout.fillWidth: true
                            }
                            Label {
                                text: qsTr("%1 de %2 jogo(s) • %3 capa(s)")
                                    .arg(page.filteredGameRows.length).arg(page.games.length)
                                    .arg(page.coverCount())
                                color: page.mutedColor
                                font.pixelSize: page.scaledTextSize(12)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            TextField {
                                id: compactGameSearchField
                                placeholderText: qsTr("Buscar por nome ou Title ID")
                                text: page.gameSearchText
                                color: page.textColor
                                placeholderTextColor: page.mutedColor
                                selectByMouse: true
                                activeFocusOnTab: true
                                inputMethodHints: Qt.ImhNoPredictiveText
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Buscar jogos")
                                onTextChanged: page.gameSearchText = text
                                onActiveFocusChanged: {
                                    if (activeFocus && enabled && !readOnly)
                                        Qt.inputMethod.show()
                                }
                                Keys.onReturnPressed: function(event) {
                                    compactGameSearchField.forceActiveFocus(
                                        Qt.ShortcutFocusReason)
                                    event.accepted = true
                                }
                                Keys.onEnterPressed: function(event) {
                                    compactGameSearchField.forceActiveFocus(
                                        Qt.ShortcutFocusReason)
                                    event.accepted = true
                                }
                                background: Rectangle {
                                    color: page.surfaceColor
                                    border.color: compactGameSearchField.activeFocus
                                        ? page.cyanColor : page.borderColor
                                    border.width: compactGameSearchField.activeFocus ? 2 : 1
                                    radius: 7
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Button {
                                    text: qsTr("Sincronizar (%1)")
                                        .arg(page.steamSelectedCount())
                                    icon.name: "steam"
                                    enabled: page.steamSelectedCount() > 0
                                        || page.steamPublishedCount() > 0
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Sincronizar jogos selecionados com a Steam")
                                    Accessible.description: qsTr("A Steam deve estar fechada; somente jogos marcados serão sincronizados.")
                                    onClicked: page.dispatchAction({
                                        "id": "steam.shortcuts.sync",
                                        "label": text,
                                        "enabled": true,
                                        "requiresConfirmation": true
                                    })
                                }
                                Button {
                                    text: qsTr("Varrer")
                                    icon.name: "view-refresh"
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Varrer biblioteca novamente")
                                    onClicked: page.dispatchAction({
                                        "id": "library.scan",
                                        "label": text,
                                        "enabled": true
                                    })
                                }
                            }
                        }

                        RowLayout {
                            visible: !page.compactLayout
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: qsTr("Ordenar por")
                                color: page.mutedColor
                                font.bold: true
                                Layout.rightMargin: 4
                            }
                            Repeater {
                                model: [
                                    {"key": "name", "label": qsTr("Nome")},
                                    {"key": "titleId", "label": qsTr("Title ID")},
                                    {"key": "size", "label": qsTr("Tamanho")},
                                    {"key": "format", "label": qsTr("Formato")},
                                    {"key": "state", "label": qsTr("Estado")}
                                ]
                                delegate: Button {
                                    required property var modelData
                                    text: modelData.label + (page.gameSortKey === modelData.key
                                        ? (page.gameSortAscending ? "  ↑" : "  ↓") : "")
                                    checkable: true
                                    checked: page.gameSortKey === modelData.key
                                    palette.button: checked ? page.cyanDarkColor : page.raisedColor
                                    palette.buttonText: page.textColor
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.name: qsTr("Ordenar por %1").arg(modelData.label)
                                    onClicked: page.setGameSort(modelData.key)
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Label {
                                text: qsTr("Metadados ausentes ficam marcados para nova varredura")
                                color: page.mutedColor
                                font.pixelSize: page.scaledTextSize(11)
                            }
                        }

                        RowLayout {
                            visible: page.compactLayout
                            Layout.fillWidth: true
                            spacing: 8
                            Label {
                                text: qsTr("Ordenar")
                                color: page.mutedColor
                                font.bold: true
                            }
                            SteamComboBox {
                                id: compactSortPicker
                                model: [
                                    {"key": "name", "label": qsTr("Nome")},
                                    {"key": "titleId", "label": qsTr("Title ID")},
                                    {"key": "size", "label": qsTr("Tamanho")},
                                    {"key": "format", "label": qsTr("Formato")},
                                    {"key": "state", "label": qsTr("Estado")}
                                ]
                                textRole: "label"
                                currentIndex: {
                                    const keys = ["name", "titleId", "size", "format", "state"]
                                    return Math.max(0, keys.indexOf(page.gameSortKey))
                                }
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Ordenar biblioteca")
                                onActivated: {
                                    page.gameSortKey = model[currentIndex].key
                                    page.gameSortAscending = true
                                }
                            }
                            Button {
                                text: page.gameSortAscending ? "↑" : "↓"
                                Layout.preferredWidth: page.minimumTouchTarget
                                Layout.minimumWidth: page.minimumTouchTarget
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: page.gameSortAscending
                                    ? qsTr("Ordem crescente") : qsTr("Ordem decrescente")
                                onClicked: page.gameSortAscending = !page.gameSortAscending
                            }
                        }

                        Rectangle {
                            visible: !page.compactLayout
                            Layout.fillWidth: true
                            Layout.preferredHeight: 34
                            color: page.surfaceColor
                            border.color: page.borderColor
                            radius: 6
                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                spacing: 10
                                Label { text: qsTr("CAPA"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(10); font.bold: true; Layout.preferredWidth: 86 }
                                Label { text: qsTr("JOGO • COMPATIBILIDADE • COMPLEMENTOS"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(10); font.bold: true; Layout.fillWidth: true }
                                Label { visible: contentScroll.width >= 760; text: qsTr("REQUISITOS"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(10); font.bold: true; horizontalAlignment: Text.AlignLeft; Layout.preferredWidth: 118 }
                                Label { visible: contentScroll.width >= 760; text: qsTr("EMULADOR"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(10); font.bold: true; Layout.preferredWidth: 126 }
                                Label { text: qsTr("AÇÃO"); color: page.mutedColor; font.pixelSize: page.scaledTextSize(10); font.bold: true; Layout.preferredWidth: 112 }
                            }
                        }

                        Rectangle {
                            visible: page.filteredGameRows.length === 0
                            Layout.fillWidth: true
                            Layout.minimumHeight: 120
                            color: page.surfaceColor
                            border.color: page.borderColor
                            radius: 8
                            Column {
                                anchors.centerIn: parent
                                spacing: 6
                                ModernIcon {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    width: 28
                                    height: 28
                                    iconName: "edit-find"
                                    iconColor: page.mutedColor
                                }
                                Label {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: page.games.length === 0
                                        ? qsTr("Nenhum jogo base foi encontrado")
                                        : qsTr("Nenhum jogo corresponde à busca")
                                    color: page.textColor
                                    font.bold: true
                                }
                                Label {
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: page.games.length === 0
                                        ? qsTr("Adicione uma pasta ou faça uma nova varredura.")
                                        : qsTr("Tente outro nome ou Title ID.")
                                    color: page.mutedColor
                                }
                            }
                        }

                        Repeater {
                            id: compactGameRepeater
                            model: page.compactLayout ? page.visibleGameRows : []
                            delegate: Rectangle {
                                id: compactGameCard
                                required property var modelData
                                property alias adjustControl: compactAdjustButton
                                property alias playControl: compactPlayButton
                                property alias titleControl: compactGameTitle
                                property alias emulatorControl: compactGameEmulator
                                readonly property bool selected: page.selectedGame.id
                                    === modelData.id
                                    && page.selectedGame.path === modelData.path
                                readonly property int emulatorSelection:
                                    page.gameEmulatorIndex(modelData)
                                readonly property var playAction:
                                    page.gamePlayAction(modelData)
                                Layout.fillWidth: true
                                Layout.minimumHeight: compactGameCardContent.implicitHeight + 20
                                color: selected ? page.selectedRowColor() : page.surfaceColor
                                border.color: selected ? page.cyanColor : page.borderColor
                                border.width: selected ? 2 : 1
                                radius: 8

                                ColumnLayout {
                                    id: compactGameCardContent
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: 10
                                    spacing: 8

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Rectangle {
                                            Layout.preferredWidth: 82
                                            Layout.preferredHeight: 60
                                            color: page.raisedColor
                                            border.color: page.borderColor
                                            radius: 6
                                            clip: true
                                            Image {
                                                id: compactGameBanner
                                                anchors.fill: parent
                                                source: page.gameArtwork(
                                                    compactGameCard.modelData)
                                                fillMode: Image.PreserveAspectCrop
                                                asynchronous: true
                                                visible: String(source) !== ""
                                                    && status === Image.Ready
                                            }
                                            ModernIcon {
                                                anchors.centerIn: parent
                                                width: 42
                                                height: 42
                                                visible: !compactGameBanner.visible
                                                iconName: page.selectedPlatform.iconKey
                                                    || "applications-games"
                                                iconColor: page.cyanColor
                                            }
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Label {
                                                id: compactGameTitle
                                                text: compactGameCard.modelData.name
                                                    || qsTr("Jogo sem nome")
                                                color: page.textColor
                                                font.pixelSize: page.scaledTextSize(16)
                                                font.bold: true
                                                elide: Text.ElideRight
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                text: qsTr("Title ID: %1")
                                                    .arg(compactGameCard.modelData.titleId
                                                        || qsTr("não identificado"))
                                                color: compactGameCard.modelData.identityVerified
                                                    === false
                                                    ? page.amberColor : page.mutedColor
                                                font.pixelSize: page.scaledTextSize(11)
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                            }
                                            Label {
                                                visible: page.contentDetail(compactGameCard.modelData) !== ""
                                                text: page.contentDetail(compactGameCard.modelData)
                                                color: page.amberColor
                                                font.pixelSize: page.scaledTextSize(10)
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                visible: page.sourceDetail(compactGameCard.modelData) !== ""
                                                text: page.sourceDetail(compactGameCard.modelData)
                                                color: page.mutedColor
                                                font.pixelSize: page.scaledTextSize(10)
                                                elide: Text.ElideMiddle
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                text: "%1 • %2".arg(
                                                    String(compactGameCard.modelData.format
                                                        || "—").toUpperCase()).arg(
                                                    page.formatBytes(
                                                        compactGameCard.modelData.size))
                                                color: page.mutedColor
                                                font.pixelSize: page.scaledTextSize(11)
                                                elide: Text.ElideRight
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }

                                    GridLayout {
                                        Layout.fillWidth: true
                                        columns: 2
                                        columnSpacing: 10
                                        rowSpacing: 3
                                        Label {
                                            text: qsTr("Emulador")
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                        }
                                        Label {
                                            id: compactGameEmulator
                                            text: compactGameCard.emulatorSelection >= 0
                                                ? page.emulators[
                                                    compactGameCard.emulatorSelection].name
                                                : qsTr("Não definido")
                                            color: compactGameCard.emulatorSelection >= 0
                                                ? page.textColor : page.amberColor
                                            font.bold: true
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: qsTr("Requisitos")
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                        }
                                        Label {
                                            text: compactGameCard.modelData.requiresFirmware
                                                && compactGameCard.modelData.requiresFirmware.required
                                                ? qsTr("Firmware ≥ %1 • %2").arg(
                                                    compactGameCard.modelData.requiresFirmware.required
                                                ).arg(compactGameCard.modelData.region
                                                    || qsTr("região em análise"))
                                                : qsTr("Firmware e região em análise")
                                            color: compactGameCard.modelData.requiresFirmware
                                                && compactGameCard.modelData.requiresFirmware.required
                                                ? page.textColor : page.amberColor
                                            font.pixelSize: page.scaledTextSize(11)
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                    }

                                    CheckBox {
                                        text: compactGameCard.modelData.steamPublished
                                            ? qsTr("Publicado na Steam")
                                            : qsTr("Incluir na Steam")
                                        checked: compactGameCard.modelData.steamSelected === true
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        Accessible.description: qsTr("Marca este jogo para a próxima sincronização da biblioteca Steam.")
                                        onClicked: {
                                            page.selectGame(
                                                compactGameCard.modelData, this)
                                            page.dispatchAction({
                                                "id": "game.steam.set",
                                                "label": checked
                                                    ? qsTr("Marcar para Steam")
                                                    : qsTr("Desmarcar da Steam"),
                                                "enabled": true,
                                                "requiresConfirmation": true,
                                                "gameId": compactGameCard.modelData.id,
                                                "selected": checked
                                            })
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Button {
                                            id: compactPlayButton
                                            text: compactGameCard.playAction.label
                                            icon.name: "media-playback-start"
                                            enabled: compactGameCard.playAction.enabled === true
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.description:
                                                compactGameCard.playAction.reason || ""
                                            onClicked: {
                                                page.selectGame(
                                                    compactGameCard.modelData, this)
                                                page.dispatchAction(
                                                    compactGameCard.playAction)
                                            }
                                        }
                                        Button {
                                            id: compactAdjustButton
                                            text: qsTr("Ajustes")
                                            icon.name: "configure"
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.name: qsTr("Ajustes de %1")
                                                .arg(compactGameCard.modelData.name)
                                            onClicked: page.selectGame(
                                                compactGameCard.modelData, this)
                                        }
                                    }
                                }
                            }
                        }

                        Repeater {
                            id: desktopGameRepeater
                            model: page.compactLayout ? [] : page.visibleGameRows
                            delegate: Rectangle {
                                id: gameRow
                                required property var modelData
                                readonly property bool selected: page.selectedGame.id === modelData.id
                                    && page.selectedGame.path === modelData.path
                                Layout.fillWidth: true
                                Layout.preferredHeight: 150
                                color: selected ? page.selectedRowColor() : page.surfaceColor
                                border.color: selected ? page.cyanColor : page.borderColor
                                border.width: selected ? 2 : 1
                                radius: 8

                                TapHandler {
                                    acceptedButtons: Qt.LeftButton
                                    onTapped: page.selectGame(gameRow.modelData)
                                }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    spacing: 10

                                    Rectangle {
                                        Layout.preferredWidth: 86
                                        Layout.preferredHeight: 66
                                        color: page.raisedColor
                                        border.color: page.borderColor
                                        radius: 6
                                        clip: true
                                        Image {
                                            id: gameBanner
                                            anchors.fill: parent
                                            source: page.gameArtwork(gameRow.modelData)
                                            fillMode: Image.PreserveAspectCrop
                                            asynchronous: true
                                            visible: String(source) !== "" && status === Image.Ready
                                        }
                                        ModernIcon {
                                            anchors.centerIn: parent
                                            width: 42
                                            height: 42
                                            visible: !gameBanner.visible
                                            iconName: page.selectedPlatform.iconKey
                                                || "applications-games"
                                            iconColor: page.cyanColor
                                        }
                                        Label {
                                            anchors.right: parent.right
                                            anchors.bottom: parent.bottom
                                            rightPadding: 4
                                            bottomPadding: 2
                                            text: String(gameRow.modelData.format || "—").toUpperCase()
                                            color: page.textColor
                                            font.pixelSize: page.scaledTextSize(9)
                                            font.bold: true
                                            background: Rectangle { color: "#aa071019"; radius: 3 }
                                        }
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 260
                                        spacing: 4
                                        Label {
                                            text: gameRow.modelData.name || qsTr("Jogo sem nome")
                                            color: page.textColor
                                            font.pixelSize: page.scaledTextSize(15)
                                            font.bold: true
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: qsTr("Title ID: %1%2")
                                                .arg(gameRow.modelData.titleId || qsTr("não identificado"))
                                                .arg(gameRow.modelData.version
                                                    ? qsTr(" • versão %1").arg(gameRow.modelData.version) : "")
                                            color: gameRow.modelData.identityVerified === false
                                                ? page.amberColor : page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            visible: page.contentDetail(gameRow.modelData) !== ""
                                            text: page.contentDetail(gameRow.modelData)
                                            color: page.amberColor
                                            font.pixelSize: page.scaledTextSize(10)
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            visible: page.sourceDetail(gameRow.modelData) !== ""
                                            text: page.sourceDetail(gameRow.modelData)
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(10)
                                            elide: Text.ElideMiddle
                                            Layout.fillWidth: true
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 5
                                            Repeater {
                                                model: page.emulators
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    readonly property string compatibility: page.compatibilityState(
                                                        gameRow.modelData, modelData.id)
                                                    Layout.preferredWidth: compatibilityText.implicitWidth + 14
                                                    Layout.preferredHeight: 22
                                                    color: "transparent"
                                                    border.color: page.compatibilityColor(compatibility)
                                                    radius: 10
                                                    Label {
                                                        id: compatibilityText
                                                        anchors.centerIn: parent
                                                        text: "● " + modelData.name
                                                        color: page.compatibilityColor(parent.compatibility)
                                                        font.pixelSize: page.scaledTextSize(9)
                                                        font.bold: true
                                                    }
                                                    ToolTip.visible: compatibilityHover.hovered
                                                    ToolTip.text: page.compatibilityDetail(
                                                        gameRow.modelData, modelData.id, modelData.name)
                                                    HoverHandler { id: compatibilityHover }
                                                }
                                            }
                                            Item { Layout.fillWidth: true }
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: childrenRect.height
                                            spacing: 5
                                            Repeater {
                                                model: page.gameFeatures(gameRow.modelData)
                                                delegate: Rectangle {
                                                    required property var modelData
                                                    width: featureRow.implicitWidth + 12
                                                    height: 22
                                                    color: page.backgroundColor
                                                    border.color: page.borderColor
                                                    radius: 5
                                                    Row {
                                                        id: featureRow
                                                        anchors.centerIn: parent
                                                        spacing: 4
                                                        ModernIcon { width: 13; height: 13; iconName: modelData.icon; iconColor: page.mutedColor }
                                                        Label { text: modelData.label; color: page.mutedColor; font.pixelSize: page.scaledTextSize(9) }
                                                    }
                                                }
                                            }
                                        }
                                        CheckBox {
                                            text: gameRow.modelData.steamPublished
                                                ? qsTr("Publicado na Steam") : qsTr("Incluir na Steam")
                                            checked: gameRow.modelData.steamSelected === true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            palette.windowText: checked ? page.cyanColor : page.mutedColor
                                            Accessible.description: qsTr("Marca este jogo para a próxima sincronização da biblioteca Steam.")
                                            onClicked: {
                                                page.selectGame(gameRow.modelData)
                                                page.dispatchAction({
                                                    "id": "game.steam.set",
                                                    "label": checked ? qsTr("Marcar para Steam") : qsTr("Desmarcar da Steam"),
                                                    "enabled": true,
                                                    "requiresConfirmation": true,
                                                    "gameId": gameRow.modelData.id,
                                                    "selected": checked
                                                })
                                            }
                                        }
                                    }

                                    ColumnLayout {
                                        visible: contentScroll.width >= 760
                                        Layout.preferredWidth: 118
                                        spacing: 4
                                        Label { text: page.formatBytes(gameRow.modelData.size); color: page.textColor; font.bold: true }
                                        Label { text: String(gameRow.modelData.format || "—").toUpperCase(); color: page.mutedColor; font.pixelSize: page.scaledTextSize(11) }
                                        Label {
                                            visible: page.firmwareApplies()
                                            text: gameRow.modelData.requiresFirmware
                                                && gameRow.modelData.requiresFirmware.required
                                                ? qsTr("FW ≥ %1").arg(gameRow.modelData.requiresFirmware.required)
                                                : qsTr("FW em análise")
                                            color: gameRow.modelData.requiresFirmware
                                                && gameRow.modelData.requiresFirmware.required
                                                ? page.mutedColor : page.amberColor
                                            font.pixelSize: page.scaledTextSize(10)
                                        }
                                        Label {
                                            text: gameRow.modelData.region || qsTr("Região em análise")
                                            color: gameRow.modelData.region
                                                ? page.mutedColor : page.amberColor
                                            font.pixelSize: page.scaledTextSize(10)
                                        }
                                    }

                                    SteamComboBox {
                                        visible: contentScroll.width >= 760
                                        model: page.emulators
                                        textRole: "name"
                                        currentIndex: page.gameEmulatorIndex(gameRow.modelData)
                                        displayText: currentIndex >= 0 ? currentText : qsTr("Não definido")
                                        enabled: page.emulators.length > 0
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        palette.base: page.raisedColor
                                        palette.text: page.textColor
                                        Layout.preferredWidth: 126
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        Accessible.name: qsTr("Emulador padrão de %1").arg(gameRow.modelData.name)
                                        Accessible.description: qsTr("Define qual emulador será usado pelo botão Jogar e pelo atalho da Steam.")
                                        onActivated: {
                                            page.selectGame(gameRow.modelData)
                                            page.pendingEmulatorGameId = gameRow.modelData.id
                                            page.pendingEmulatorId = page.emulators[currentIndex].id
                                            page.dispatchAction({
                                                "id": "game.emulator.set",
                                                "label": qsTr("Definir emulador do jogo"),
                                                "enabled": true,
                                                "requiresConfirmation": true,
                                                "gameId": gameRow.modelData.id,
                                                "emulatorId": page.emulators[currentIndex].id
                                            })
                                        }
                                    }

                                    ColumnLayout {
                                        Layout.preferredWidth: 112
                                        spacing: 5
                                        Button {
                                            readonly property var playAction: page.gamePlayAction(gameRow.modelData)
                                            text: playAction.label
                                            icon.name: "media-playback-start"
                                            enabled: playAction.enabled === true
                                            palette.button: enabled ? page.cyanDarkColor : page.raisedColor
                                            palette.buttonText: enabled ? page.textColor : page.mutedColor
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.description: playAction.reason || ""
                                            onClicked: {
                                                page.selectGame(gameRow.modelData)
                                                page.dispatchAction(playAction)
                                            }
                                        }
                                        Button {
                                            text: qsTr("Ajustes")
                                            icon.name: "configure"
                                            palette.button: page.raisedColor
                                            palette.buttonText: page.textColor
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            onClicked: page.selectGame(gameRow.modelData, this)
                                        }
                                    }
                                }
                            }
                        }

                        Button {
                            visible: page.gameWindowSize < page.filteredGameRows.length
                            text: qsTr("Carregar mais (%1 restantes)").arg(
                                page.filteredGameRows.length - page.gameWindowSize)
                            icon.name: "go-down"
                            Layout.alignment: Qt.AlignHCenter
                            Layout.minimumWidth: 240
                            Layout.minimumHeight: page.minimumTouchTarget
                            Accessible.description: qsTr(
                                "Amplia a janela da biblioteca sem carregar todos os jogos de uma vez.")
                            onClicked: page.growGameWindow()
                        }

                        Item { Layout.preferredHeight: 8 }
                    }

                    ColumnLayout {
                        visible: !page.isGameLibrary()
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        Layout.topMargin: page.compactLayout ? 12 : 20
                        spacing: 5

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                text: page.areaTitle(page.selectedArea.id)
                                color: page.textColor
                                font.pixelSize: page.scaledTextSize(page.compactLayout ? 21 : 24)
                                font.bold: true
                                Layout.fillWidth: true
                            }
                            Label {
                                text: page.contextTitle()
                                visible: !page.compactLayout && (page.width >= 1250
                                    || (page.scopeId() !== "emulator" && page.scopeId() !== "game"))
                                color: page._contrastTextColor(page.cyanDarkColor)
                                font.bold: true
                                leftPadding: 10
                                rightPadding: 10
                                topPadding: 6
                                bottomPadding: 6
                                background: Rectangle {
                                    color: page.cyanDarkColor
                                    radius: 12
                                    border.color: page.cyanColor
                                }
                            }
                            SteamComboBox {
                                visible: page.width < 1250 && page.scopeId() === "emulator"
                                model: page.emulators
                                textRole: "name"
                                currentIndex: page.emulatorIndex
                                enabled: page.emulators.length > 0
                                palette.button: page.raisedColor
                                palette.buttonText: page.textColor
                                palette.base: page.raisedColor
                                palette.text: page.textColor
                                Layout.preferredWidth: 210
                                Layout.minimumHeight: 48
                                Accessible.name: qsTr("Selecionar emulador")
                                onActivated: {
                                    page.selectEmulator(currentIndex)
                                }
                            }
                            SteamComboBox {
                                visible: page.width < 1250 && page.scopeId() === "game"
                                model: page.games
                                textRole: "name"
                                currentIndex: page.gameIndex
                                enabled: page.games.length > 0
                                palette.button: page.raisedColor
                                palette.buttonText: page.textColor
                                palette.base: page.raisedColor
                                palette.text: page.textColor
                                Layout.preferredWidth: 230
                                Layout.minimumHeight: 48
                                Accessible.name: qsTr("Selecionar jogo")
                                onActivated: page.gameIndex = currentIndex
                            }
                        }
                        Label {
                            text: page.areaDescription(page.selectedArea.id)
                            color: page.mutedColor
                            font.pixelSize: page.scaledTextSize(13)
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Rectangle {
                        visible: !page.isGameLibrary() && page.scopedRuntimeProfile() !== null
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        implicitHeight: runtimeProfileContent.implicitHeight + 24
                        color: page.surfaceColor
                        border.color: page.runtimeProfiles.activeScope === page.scopeId()
                            ? page.cyanColor : page.borderColor
                        radius: 10

                        ColumnLayout {
                            id: runtimeProfileContent
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    text: page.scopeId() === "dock"
                                        ? qsTr("Perfil Dock") : qsTr("Perfil Portátil")
                                    color: page.textColor
                                    font.bold: true
                                    font.pixelSize: page.scaledTextSize(16)
                                    Layout.fillWidth: true
                                }
                                Label {
                                    text: page.runtimeProfiles.activeScope === page.scopeId()
                                        ? qsTr("Observado agora") : qsTr("Inativo")
                                    color: page.runtimeProfiles.activeScope === page.scopeId()
                                        ? page.cyanColor : page.mutedColor
                                    font.bold: true
                                }
                            }
                            Flow {
                                Layout.fillWidth: true
                                spacing: 12
                                Label {
                                    text: qsTr("Resolução %1×%2")
                                        .arg(page.scopedRuntimeProfile().resolution.width)
                                        .arg(page.scopedRuntimeProfile().resolution.height)
                                    color: page.textColor
                                }
                                Label {
                                    text: qsTr("Escala %1×").arg(
                                        Number(page.scopedRuntimeProfile().renderScale).toFixed(2))
                                    color: page.textColor
                                }
                                Label {
                                    text: qsTr("TDP %1").arg(page.inheritedValue("tdp", qsTr("perfil Steam/jogo")))
                                    color: page.mutedColor
                                }
                                Label {
                                    text: qsTr("FPS %1").arg(page.inheritedValue("fps", qsTr("perfil Steam/jogo")))
                                    color: page.mutedColor
                                }
                                Label {
                                    text: qsTr("Controles %1/%2")
                                        .arg(page.scopedRuntimeProfile().controllers.activePlayers)
                                        .arg(page.scopedRuntimeProfile().controllers.maximumPlayers)
                                    color: page.mutedColor
                                }
                                Label { text: qsTr("Áudio herdado do sistema"); color: page.mutedColor }
                            }
                            Label {
                                visible: Boolean(page.runtimeProfiles.autoTransition)
                                    && page.runtimeProfiles.autoTransition.supported !== true
                                text: page.runtimeProfiles.autoTransition
                                    ? page.runtimeProfiles.autoTransition.reason : ""
                                color: page.amberColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                    }

                    Rectangle {
                        visible: !page.isGameLibrary()
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        // A altura acompanha o conteúdo: a linha de ação e a legenda da
                        // dimensão aparecem e somam conforme o contrato publicado, e um
                        // valor fixo cortaria a última.
                        Layout.preferredHeight: Math.max(page.compactLayout ? 56 : 64,
                            readinessRow.implicitHeight + 20)
                        Layout.minimumHeight: Layout.preferredHeight
                        color: page.readinessSurface()
                        border.color: page.readinessColor()
                        radius: 10

                        RowLayout {
                            id: readinessRow
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            anchors.margins: 10
                            spacing: 10

                            ModernIcon {
                                iconName: page.stateIcon(page.selectedPlatform.state)
                                iconColor: page.readinessColor()
                                Layout.preferredWidth: 24
                                Layout.preferredHeight: 24
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    objectName: "readinessHeadline"
                                    text: Readiness.headline(page.readiness)
                                        || qsTr("Verificando plataforma")
                                    color: page._readableOn(page.readinessColor(), page.readinessSurface())
                                    font.bold: true
                                    font.pixelSize: page.scaledTextSize(14)
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Label {
                                    objectName: "readinessCause"
                                    text: Readiness.cause(page.readiness)
                                    color: page._readableOn(page.mutedColor, page.readinessSurface())
                                    // A causa é o "porquê" da jornada estado → causa →
                                    // ação. Cortada em uma linha, o cartão mostrava o
                                    // estado e o número e escondia a explicação.
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                Label {
                                    objectName: "readinessAction"
                                    visible: text !== ""
                                    text: page.readinessActionVisible() ? page.readinessActionText() : ""
                                    color: page._readableOn(page.readinessColor(), page.readinessSurface())
                                    font.pixelSize: page.scaledTextSize(11)
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }
                            ColumnLayout {
                                spacing: 3
                                Label {
                                    objectName: "readinessValue"
                                    text: page.readinessValueText()
                                    color: page._readableOn(page.readinessColor(), page.readinessSurface())
                                    font.bold: true
                                    font.pixelSize: page.scaledTextSize(14)
                                    horizontalAlignment: Text.AlignRight
                                    Layout.fillWidth: true
                                }
                                ProgressBar {
                                    visible: Readiness.showsProgress(page.readiness)
                                    from: 0
                                    to: 1
                                    value: Readiness.progressValue(page.readiness)
                                    Layout.preferredWidth: contentScroll.width < 680 ? 90 : 130
                                    Accessible.name: qsTr("Prontidão da plataforma")
                                    Accessible.description: page.readinessSummary()
                                }
                                Label {
                                    objectName: "readinessDimension"
                                    visible: text !== ""
                                    text: Readiness.dimensionCaption(page.readiness)
                                    color: page.mutedColor
                                    font.pixelSize: page.scaledTextSize(10)
                                    horizontalAlignment: Text.AlignRight
                                    wrapMode: Text.WordWrap
                                    Layout.maximumWidth: contentScroll.width < 680 ? 110 : 180
                                }
                            }
                        }
                    }

                    GridLayout {
                        visible: !page.isEmulatorOverview() && !page.isGameLibrary()
                        Layout.fillWidth: true
                        Layout.leftMargin: page.responsiveGutter
                        Layout.rightMargin: page.responsiveGutter
                        columns: page.compactLayout ? 1 : contentScroll.width >= 760 ? 2 : 1
                        columnSpacing: 12
                        rowSpacing: 12

                        Repeater {
                            id: cardsRepeater
                            model: page.cards()
                            delegate: Rectangle {
                                required property int index
                                required property var modelData
                                readonly property var actionRepeaterControl: cardActionRepeater
                                Layout.fillWidth: true
                                Layout.minimumWidth: 250
                                Layout.preferredHeight: page.isGlobalOverview()
                                    ? (page.compactLayout ? 144 : 184)
                                    : cardColumn.implicitHeight + (page.compactLayout ? 20 : 28)
                                Layout.minimumHeight: Layout.preferredHeight
                                color: page.surfaceColor
                                border.color: page.stateColor(modelData.state)
                                border.width: 1
                                radius: 10

                                ColumnLayout {
                                    id: cardColumn
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: parent.top
                                    anchors.margins: page.compactLayout ? 10 : 14
                                    spacing: page.compactLayout ? 6 : 8

                                    RowLayout {
                                        Layout.fillWidth: true
                                        ModernIcon {
                                            iconName: page.visualIcon(
                                                modelData.icon || modelData.iconKey
                                                    || page.stateIcon(modelData.state)
                                            )
                                            iconColor: page.stateColor(modelData.state)
                                            Layout.preferredWidth: 24
                                            Layout.preferredHeight: 24
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 1
                                            Label {
                                                text: modelData.title
                                                color: page.textColor
                                                font.bold: true
                                                font.pixelSize: page.scaledTextSize(15)
                                                elide: Text.ElideRight
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                text: modelData.status || modelData.statusLabel
                                                    || qsTr("Estado desconhecido")
                                                color: page.stateColor(modelData.state)
                                                font.pixelSize: page.scaledTextSize(12)
                                            }
                                        }
                                        Label {
                                            text: page.cardMetric(modelData)
                                            color: page.textColor
                                            font.pixelSize: page.scaledTextSize(18)
                                            font.bold: true
                                        }
                                    }
                                    Label {
                                        text: modelData.detail || ""
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(12)
                                        wrapMode: Text.WordWrap
                                        maximumLineCount: page.isGlobalOverview() ? 2 : 4
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Button {
                                        visible: Boolean(modelData.differences)
                                            && modelData.differences.length > 0
                                        text: page.expandedRetroPresetId === modelData.id
                                            ? qsTr("Ocultar diferenças")
                                            : qsTr("Mostrar todas as diferenças")
                                        flat: true
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        Accessible.name: text
                                        Accessible.description: qsTr(
                                            "A lista contém todas as políticas internas do preset"
                                        )
                                        onClicked: page.expandedRetroPresetId =
                                            page.expandedRetroPresetId === modelData.id
                                                ? "" : modelData.id
                                    }
                                    ColumnLayout {
                                        visible: page.expandedRetroPresetId === modelData.id
                                            && modelData.differences
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Repeater {
                                            model: modelData.differences || []
                                            delegate: RowLayout {
                                                required property var modelData
                                                Layout.fillWidth: true
                                                Label {
                                                    text: modelData.label
                                                    color: page.mutedColor
                                                    Layout.preferredWidth: 132
                                                    wrapMode: Text.WordWrap
                                                }
                                                Label {
                                                    text: modelData.value
                                                    color: page.textColor
                                                    font.bold: true
                                                    Layout.fillWidth: true
                                                    wrapMode: Text.WordWrap
                                                }
                                                Label {
                                                    text: modelData.readiness === "ready"
                                                        ? qsTr("PRONTO") : qsTr("PLANEJADO")
                                                    color: modelData.readiness === "ready"
                                                        ? page.greenColor : page.amberColor
                                                    font.pixelSize: page.scaledTextSize(10)
                                                    font.bold: true
                                                }
                                            }
                                        }
                                    }
                                    Label {
                                        visible: page.cardActionMessage(modelData).length > 0
                                        text: page.cardActionMessage(modelData)
                                        color: page.redColor
                                        font.pixelSize: page.scaledTextSize(11)
                                        wrapMode: Text.WordWrap
                                        Accessible.name: text
                                        Layout.fillWidth: true
                                    }

                                    Item { Layout.fillHeight: true }

                                    GridLayout {
                                        visible: page.cardActions(modelData).length > 0
                                        Layout.fillWidth: true
                                        columns: page.compactLayout ? 2 : 3
                                        columnSpacing: 6
                                        rowSpacing: 6

                                        Repeater {
                                            id: cardActionRepeater
                                            model: page.cardActions(modelData)
                                            delegate: Button {
                                                required property var modelData
                                                text: modelData.label || qsTr("Abrir área")
                                                icon.name: "go-next"
                                                enabled: modelData.enabled !== false
                                                palette.button: page.raisedColor
                                                palette.buttonText: page.textColor
                                                Layout.fillWidth: true
                                                Layout.minimumWidth: 120
                                                Layout.minimumHeight: page.minimumTouchTarget
                                                Accessible.name: text
                                                Accessible.description: modelData.reason || ""
                                                onClicked: page.dispatchCardAction(modelData)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    ColumnLayout {
                        visible: page.isEmulatorOverview()
                        Layout.fillWidth: true
                        Layout.leftMargin: 22
                        Layout.rightMargin: 22
                        spacing: 8

                        Label {
                            text: qsTr("Emuladores desta plataforma")
                            color: page.textColor
                            font.pixelSize: page.scaledTextSize(18)
                            font.bold: true
                        }

                        Rectangle {
                            visible: page.emulators.length === 0
                            Layout.fillWidth: true
                            Layout.minimumHeight: 82
                            color: page.surfaceColor
                            border.color: page.borderColor
                            radius: 9
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 14
                                ModernIcon {
                                    iconName: "applications-games"
                                    iconColor: page.mutedColor
                                    Layout.preferredWidth: 24
                                    Layout.preferredHeight: 24
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Label {
                                        text: page.selectedPlatform.kind === "cloud"
                                            ? qsTr("Esta plataforma não usa emuladores locais")
                                            : qsTr("Nenhum emulador de %1 foi verificado")
                                                .arg(page.selectedPlatform.shortName
                                                     || page.selectedPlatform.name)
                                        color: page.textColor
                                        font.bold: true
                                    }
                                    Label {
                                        text: page.selectedPlatform.kind === "cloud"
                                            ? qsTr("A ação de acesso será exibida somente quando a capability correspondente estiver habilitada.")
                                            : qsTr("Os candidatos declarados serão exibidos somente quando o backend confirmar disponibilidade e capacidades.")
                                        color: page.mutedColor
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }

                        Repeater {
                            id: emulatorMaintenanceRepeater
                            objectName: "emulatorMaintenanceRepeater"
                            model: page.emulators
                            delegate: Rectangle {
                                id: emulatorRow
                                required property var modelData
                                Layout.fillWidth: true
                                implicitHeight: emulatorRowContent.implicitHeight + 24
                                Layout.minimumHeight: implicitHeight
                                color: page.surfaceColor
                                border.color: modelData.isDefault ? page.cyanColor : page.borderColor
                                radius: 9

                                ColumnLayout {
                                    id: emulatorRowContent
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 8

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Item {
                                            Layout.preferredWidth: 24
                                            Layout.preferredHeight: 24
                                            Image {
                                                id: emulatorLogo
                                                anchors.fill: parent
                                                source: emulatorRow.modelData.iconAsset || ""
                                                fillMode: Image.PreserveAspectFit
                                                asynchronous: true
                                                smooth: true
                                                Accessible.ignored: true
                                            }
                                            ModernIcon {
                                                anchors.fill: parent
                                                visible: !emulatorRow.modelData.iconAsset
                                                    || emulatorLogo.status === Image.Error
                                                iconName: emulatorRow.modelData.iconKey
                                                    || "applications-games"
                                                iconColor: page.stateColor(emulatorRow.modelData.state)
                                            }
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 1
                                            RowLayout {
                                                Layout.fillWidth: true
                                                Label {
                                                    text: emulatorRow.modelData.name
                                                    color: page.textColor
                                                    font.bold: true
                                                }
                                                Label {
                                                    visible: emulatorRow.modelData.isDefault === true
                                                    text: qsTr("PADRÃO")
                                                    color: page.cyanColor
                                                    font.bold: true
                                                    font.pixelSize: page.scaledTextSize(11)
                                                }
                                                Label {
                                                    visible: emulatorRow.modelData.running === true
                                                    text: qsTr("EM EXECUÇÃO")
                                                    color: page.greenColor
                                                    font.bold: true
                                                    font.pixelSize: page.scaledTextSize(11)
                                                }
                                                Item { Layout.fillWidth: true }
                                            }
                                            Label {
                                                text: emulatorRow.modelData.specialty
                                                    || emulatorRow.modelData.description
                                                    || qsTr("Capacidades ainda não publicadas")
                                                color: page.mutedColor
                                                font.pixelSize: page.scaledTextSize(12)
                                                elide: Text.ElideRight
                                                Layout.fillWidth: true
                                            }
                                        }
                                        Label {
                                            text: emulatorRow.modelData.statusLabel
                                                || qsTr("Desconhecido")
                                            color: page.stateColor(emulatorRow.modelData.state)
                                            font.bold: true
                                        }
                                    }

                                    Flow {
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Label {
                                            text: qsTr("Versão %1 → %2")
                                                .arg(emulatorRow.modelData.version || "—")
                                                .arg(emulatorRow.modelData.targetVersion || "—")
                                            color: emulatorRow.modelData.health
                                                && emulatorRow.modelData.health.versionCurrent
                                                ? page.greenColor : page.mutedColor
                                            height: 24
                                        }
                                        Label {
                                            objectName: "emulation.emulator." + emulatorRow.modelData.id + ".keys"
                                            visible: Boolean(emulatorRow.modelData.health)
                                                && emulatorRow.modelData.health.keysReady !== undefined
                                            text: emulatorRow.modelData.health
                                                && emulatorRow.modelData.health.keysReady
                                                ? qsTr("Keys verificadas") : qsTr("Keys pendentes")
                                            color: emulatorRow.modelData.health
                                                && emulatorRow.modelData.health.keysReady
                                                ? page.greenColor : page.amberColor
                                            height: 24
                                        }
                                        Label {
                                            text: qsTr("%1 diretório(s) de jogos")
                                                .arg(emulatorRow.modelData.libraryRootCount || 0)
                                            color: page.mutedColor
                                            height: 24
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label {
                                            text: emulatorRow.modelData.health
                                                ? String(emulatorRow.modelData.health.reason || "") : ""
                                            color: page.mutedColor
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Button {
                                            id: emulatorActionsButton
                                            text: qsTr("Ações (%1)").arg(
                                                emulatorRow.modelData.actions
                                                    ? emulatorRow.modelData.actions.length : 0)
                                            icon.name: "application-menu"
                                            enabled: Boolean(emulatorRow.modelData.actions)
                                                && emulatorRow.modelData.actions.length > 0
                                            palette.button: page.raisedColor
                                            palette.buttonText: page.textColor
                                            Layout.minimumWidth: 136
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            Accessible.name: qsTr("Ações de %1")
                                                .arg(emulatorRow.modelData.name)
                                            Accessible.description: qsTr("Abrir menu de manutenção do emulador")
                                            onClicked: emulatorActionsMenu.popup()
                                        }
                                    }

                                    Menu {
                                        id: emulatorActionsMenu
                                        modal: true
                                        focus: true
                                        closePolicy: Popup.CloseOnEscape
                                            | Popup.CloseOnPressOutside

                                        Instantiator {
                                            model: emulatorRow.modelData.actions
                                                && emulatorRow.modelData.actions.length > 0
                                                ? emulatorRow.modelData.actions
                                                : []
                                            delegate: MenuItem {
                                                required property var modelData
                                                text: modelData && modelData.label
                                                    ? modelData.label : qsTr("Detalhes")
                                                enabled: Boolean(modelData)
                                                    && modelData.enabled !== false
                                                height: page.minimumTouchTarget
                                                Accessible.name: qsTr("%1: %2").arg(text)
                                                    .arg(emulatorRow.modelData.name)
                                                Accessible.description: modelData
                                                    ? modelData.reason || "" : ""
                                                onTriggered: page.dispatchAction(modelData)
                                            }
                                            onObjectAdded: function(index, object) {
                                                emulatorActionsMenu.insertItem(index, object)
                                            }
                                            onObjectRemoved: function(index, object) {
                                                emulatorActionsMenu.removeItem(object)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Item { Layout.fillWidth: true; Layout.preferredHeight: page.bottomSafeInset }
                }
            }

            Rectangle {
                id: contextPanel
                visible: !page.servicePlatformActive && (page.showContextPanel || (page.compactLayout
                    && page.isGameLibrary() && page.gameDetailsOpen))
                Layout.fillWidth: page.compactLayout && page.isGameLibrary()
                Layout.preferredWidth: page.compactLayout && page.isGameLibrary()
                    ? page.width
                    : page.isGameLibrary() ? (page.width < 1200 ? 340 : 360) : 286
                Layout.fillHeight: true
                color: page.surfaceColor
                border.color: page.borderColor

                ColumnLayout {
                    visible: !page.isGameLibrary()
                    anchors.fill: parent
                    anchors.margins: 18
                    spacing: 12

                    Label {
                        text: qsTr("Contexto atual")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(11)
                        font.bold: true
                        font.letterSpacing: 1
                    }
                    Label {
                        text: page.contextTitle()
                        color: page.textColor
                        font.pixelSize: page.scaledTextSize(20)
                        font.bold: true
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        ModernIcon {
                            objectName: "readinessContextHeadlineIcon"
                            iconName: page.stateIcon(page.selectedPlatform.state)
                            iconColor: page.readinessColor()
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                        }
                        Label {
                            objectName: "readinessContextHeadline"
                            text: page.selectedPlatform.statusLabel
                                || Readiness.headline(page.readiness)
                                || qsTr("Estado desconhecido")
                            // `statusLabel` vem do mesmo `compute_readiness` que publica
                            // o estado, então isto é texto de prontidão. Pela paleta de
                            // estado da plataforma, `blocked` é âmbar: o cartão ficava
                            // vermelho e o cabeçalho âmbar na mesma tela.
                            color: page.readinessColor()
                            font.bold: true
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Rectangle { color: page.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

                    Label { text: qsTr("O que esta área protege"); color: page.textColor; font.bold: true }
                    Label {
                        text: page.areaDescription(page.selectedArea.id)
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Rectangle {
                        objectName: "readinessBlockersBox"
                        visible: Readiness.blockers(page.readiness).length > 0
                            || page.readinessActionText() !== ""
                        Layout.fillWidth: true
                        Layout.minimumHeight: blockersColumn.implicitHeight + 24
                        color: page.readinessBlockersSurface()
                        border.color: page.readinessColor()
                        radius: 8
                        ColumnLayout {
                            id: blockersColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            spacing: 5
                            Label { text: qsTr("Antes de continuar"); color: page._readableOn(page.readinessColor(), page.readinessBlockersSurface()); font.bold: true }
                            Label {
                                objectName: "readinessContextAction"
                                visible: text !== ""
                                text: page.readinessActionText()
                                color: page.textColor
                                font.pixelSize: page.scaledTextSize(12)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Repeater {
                                model: page.readinessBlockerRows()
                                delegate: Label {
                                    required property string modelData
                                    objectName: "readinessBlockerRow"
                                    text: "• " + modelData
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }

                    Label {
                        text: qsTr("Nenhum arquivo será alterado sem plano e confirmação explícita.")
                        color: page.mutedColor
                        font.pixelSize: page.scaledTextSize(11)
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Item { Layout.fillHeight: true }

                    Label {
                        visible: !page.primaryAction().enabled
                        text: page.primaryAction().reason || ""
                        color: page.amberColor
                        font.pixelSize: page.scaledTextSize(11)
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }
                    Button {
                        text: page.primaryAction().label || qsTr("Revisar ação")
                        icon.name: page.primaryAction().requiresConfirmation
                            ? "security-medium" : "go-next"
                        enabled: page.primaryAction().enabled === true
                        palette.button: page.raisedColor
                        palette.buttonText: page.textColor
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        Accessible.name: text
                        Accessible.description: page.primaryAction().reason || ""
                        onClicked: page.dispatchAction(page.primaryAction())
                    }
                    Button {
                        visible: page.selectedPlatform.state === "degraded"
                            || page.selectedPlatform.state === "failed"
                        text: qsTr("Abrir diagnóstico")
                        icon.name: "tools-report-bug"
                        palette.button: page.raisedColor
                        palette.buttonText: page.textColor
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        Accessible.name: text
                        onClicked: page.systemRequested()
                    }
                }

                ScrollView {
                    id: gamePanelScroll
                    visible: page.isGameLibrary()
                    anchors.fill: parent
                    clip: true
                    contentWidth: availableWidth
                    leftPadding: 16
                    rightPadding: 16
                    topPadding: 14
                    bottomPadding: 14

                    ColumnLayout {
                        width: gamePanelScroll.availableWidth
                        spacing: 12

                        RowLayout {
                            Layout.fillWidth: true
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    text: qsTr("AJUSTES DO JOGO")
                                    color: page.mutedColor
                                    font.pixelSize: page.scaledTextSize(10)
                                    font.bold: true
                                    font.letterSpacing: 1
                                }
                                Label {
                                    text: page.selectedGame.name
                                    color: page.textColor
                                    font.pixelSize: page.scaledTextSize(18)
                                    font.bold: true
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: 3
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }
                            ToolButton {
                                id: gameDetailsCloseButton
                                icon.name: "window-close"
                                icon.color: page.textColor
                                Layout.minimumWidth: page.minimumTouchTarget
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Fechar ajustes do jogo")
                                onClicked: page.closeGameDetails()
                            }
                        }

                        Rectangle {
                            id: gameDataPanel
                            objectName: "gameDataPanel"
                            visible: page.selectedGame.id !== undefined && page.selectedGame.id !== ""
                            Layout.fillWidth: true
                            Layout.minimumHeight: gameDataBody.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: gameDataBody
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 6
                                RowLayout {
                                    ModernIcon { iconName: "dialog-information"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Dados do jogo"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                }
                                Label {
                                    objectName: "gameDataEmpty"
                                    visible: page.gameMetadataRows().length === 0
                                    text: page.gameMetadata().state === "unreadable"
                                        ? qsTr("Os dados salvos deste jogo não puderam ser lidos; uma nova busca os recompõe.")
                                        : qsTr("Sem ano, gênero, desenvolvedor ou descrição ainda.")
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                Repeater {
                                    model: page.gameMetadataRows()
                                    delegate: RowLayout {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Label {
                                            text: modelData.label
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                            Layout.preferredWidth: 96
                                            Layout.alignment: Qt.AlignTop
                                        }
                                        Label {
                                            objectName: "gameData_" + modelData.key
                                            text: modelData.value
                                            color: page.textColor
                                            wrapMode: Text.WordWrap
                                            maximumLineCount: modelData.key === "description" ? 6 : 2
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: modelData.source
                                            visible: text !== ""
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(10)
                                            Layout.alignment: Qt.AlignTop
                                        }
                                    }
                                }
                                Button {
                                    objectName: "gameDataSearchButton"
                                    text: qsTr("Buscar dados e mídias")
                                    icon.name: "edit-find"
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.description: qsTr("Busca ano, gênero, desenvolvedor, descrição e mídias deste jogo nos provedores configurados.")
                                    onClicked: page.dispatchAction({
                                        "id": "game.media.search:" + page.selectedGame.id,
                                        "label": qsTr("Buscar dados e mídias"),
                                        "enabled": true,
                                        "requiresConfirmation": false,
                                        "gameId": page.selectedGame.id
                                    })
                                }
                            }
                        }

                        Label {
                            text: qsTr("Title ID: %1").arg(
                                page.selectedGame.titleId || qsTr("não identificado"))
                            color: page.mutedColor
                            font.pixelSize: page.scaledTextSize(11)
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }

                        Rectangle { color: page.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 5
                            Label { text: qsTr("Emulador para este jogo"); color: page.textColor; font.bold: true }
                            SteamComboBox {
                                model: page.emulators
                                textRole: "name"
                                currentIndex: page.gameEmulatorIndex(page.selectedGame)
                                displayText: currentIndex >= 0 ? currentText : qsTr("Não definido")
                                enabled: page.emulators.length > 0
                                palette.button: page.raisedColor
                                palette.buttonText: page.textColor
                                palette.base: page.raisedColor
                                palette.text: page.textColor
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.description: qsTr("Preferência persistente usada pelo lançamento direto e pela Steam.")
                                onActivated: {
                                    page.pendingEmulatorGameId = page.selectedGame.id
                                    page.pendingEmulatorId = page.emulators[currentIndex].id
                                    page.dispatchAction({
                                        "id": "game.emulator.set",
                                        "label": qsTr("Definir emulador do jogo"),
                                        "enabled": true,
                                        "requiresConfirmation": true,
                                        "gameId": page.selectedGame.id,
                                        "emulatorId": page.emulators[currentIndex].id
                                    })
                                }
                            }
                            Label {
                                text: qsTr("Esta escolha controla o Play direto e o atalho publicado na Steam.")
                                color: page.mutedColor
                                font.pixelSize: page.scaledTextSize(10)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }

                        ColumnLayout {
                            id: consoleSettings
                            readonly property var game: page.selectedGame
                            readonly property string videoHelp: qsTr("O perfil entra no próximo lançamento com as opções padrão do núcleo.")
                            readonly property var presentation: {
                                if (game?.stellaPresentation)
                                    return {model: game.stellaPresentation, control: "gameAtariPresentation",
                                        title: qsTr("Atari 2600 · imagem da TV"), action: "game.atari-presentation.set",
                                        help: videoHelp}
                                if (game?.mesenPresentation)
                                    return {model: game.mesenPresentation, control: "gameNesPresentation",
                                        title: qsTr("NES / Famicom · imagem da TV"), action: "game.nes-presentation.set",
                                        help: videoHelp}
                                if (game?.mgbaSolar)
                                    return {model: game.mgbaSolar, control: "gameGbaSolar",
                                        title: qsTr("Game Boy Advance · sensor solar"), action: "game.gba-solar.set",
                                        saveLabel: qsTr("Salvar intensidade de luz"),
                                        help: qsTr("O nível inicial de luz entra no próximo lançamento e vale para cartuchos compatíveis.")}
                                if (game?.gameGearScreen)
                                    return {model: game.gameGearScreen, control: "gameGameGearScreen",
                                        title: qsTr("Game Gear · tela portátil"), action: "game.game-gear-screen.set",
                                        help: qsTr("A área expandida pode revelar bordas incompletas. O modo entra no próximo lançamento.")}
                                if (game?.gameBoyDisplay)
                                    return {model: game.gameBoyDisplay, control: "gameGameBoyDisplay",
                                        title: qsTr("Game Boy · modelo e borda"), action: "game.game-boy-display.set",
                                        help: qsTr("A borda do Super Game Boy depende do cartucho. O modelo entra no próximo lançamento.")}
                                return null
                            }
                            readonly property var controllers: game?.stellaControllers
                                || game?.megaDriveControllers || game?.masterSystemControllers
                            readonly property string controllerAction: game?.stellaControllers ? "game.atari-controller.set"
                                : game?.masterSystemControllers ? "game.master-system-controller.set" : "game.mega-drive-controller.set"
                            readonly property string controllerObjectPrefix: game?.stellaControllers ? "gameAtariDevice"
                                : game?.masterSystemControllers ? "gameMasterSystemDevice" : "gameMegaDriveDevice"
                            visible: !!presentation || !!controllers
                            Layout.fillWidth: true
                            spacing: 6
                            Label {
                                text: consoleSettings.presentation?.title || (consoleSettings.game?.masterSystemControllers
                                    ? qsTr("Master System · controles") : qsTr("Mega Drive / Genesis · controles"))
                                color: page.textColor
                                font.bold: true
                            }
                            SteamComboBox {
                                id: consolePresentation
                                visible: !!consoleSettings.presentation
                                objectName: consoleSettings.presentation?.control || ""
                                model: consoleSettings.presentation?.model.choices || []
                                textRole: "label"
                                valueRole: "id"
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: consoleSettings.presentation?.title || ""
                                currentIndex: Math.max(0, indexOfValue(consoleSettings.presentation?.model.selected || "inherit"))
                            }
                            Button {
                                objectName: "gameConsolePresentationSave"
                                visible: !!consoleSettings.presentation
                                text: consoleSettings.presentation?.saveLabel || qsTr("Salvar apresentação")
                                enabled: !!consolePresentation.currentValue
                                    && consolePresentation.currentValue !== consoleSettings.presentation?.model.selected
                                palette.button: enabled ? page.cyanDarkColor : page.raisedColor
                                palette.buttonText: enabled ? page.textColor : page.mutedColor
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                onClicked: page.dispatchAction({
                                    "id": consoleSettings.presentation.action,
                                    "label": text,
                                    "enabled": true,
                                    "requiresConfirmation": true,
                                    "gameId": consoleSettings.game.id,
                                    "presentationId": consolePresentation.currentValue
                                })
                            }
                            Label {
                                visible: !!consoleSettings.presentation
                                text: consoleSettings.presentation?.help || ""
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Repeater {
                                model: consoleSettings.controllers ? 2 : 0
                                delegate: ColumnLayout {
                                    id: portSettings
                                    required property int index
                                    readonly property int port: index + 1
                                    readonly property string savedDevice: consoleSettings.controllers?.ports[index] || "inherit"
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Label {
                                        text: qsTr("Controle emulado · porta %1").arg(portSettings.port)
                                        color: page.textColor
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    SteamComboBox {
                                        id: consoleDevice
                                        objectName: consoleSettings.controllerObjectPrefix + portSettings.port
                                        model: consoleSettings.controllers?.choices || []
                                        textRole: "label"
                                        valueRole: "id"
                                        currentIndex: Math.max(0, indexOfValue(portSettings.savedDevice))
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        Accessible.name: qsTr("Controle emulado na porta %1").arg(portSettings.port)
                                    }
                                    Button {
                                        objectName: consoleSettings.controllerObjectPrefix + "Save" + portSettings.port
                                        text: qsTr("Salvar controle da porta %1").arg(portSettings.port)
                                        enabled: !!consoleDevice.currentValue && consoleDevice.currentValue !== portSettings.savedDevice
                                        palette.button: enabled ? page.cyanDarkColor : page.raisedColor
                                        palette.buttonText: enabled ? page.textColor : page.mutedColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        onClicked: page.dispatchAction({
                                            "id": consoleSettings.controllerAction,
                                            "label": text,
                                            "enabled": true,
                                            "requiresConfirmation": true,
                                            "gameId": page.selectedGame.id,
                                            "port": portSettings.port,
                                            "controllerId": consoleDevice.currentValue
                                        })
                                    }
                                }
                            }
                        }

                        ColumnLayout {
                            id: famicomDisk
                            readonly property var disk: page.selectedGame?.famicomDisk
                            visible: !!disk
                            Layout.fillWidth: true
                            spacing: 6

                            Label {
                                text: qsTr("Famicom Disk System")
                                color: page.textColor
                                font.bold: true
                            }
                            Repeater {
                                model: famicomDisk.disk ? famicomDisk.disk.controls : []
                                delegate: Label {
                                    required property var modelData
                                    required property int index
                                    objectName: "gameFamicomDiskControl" + index
                                    text: (modelData.button || "") + " · " + (modelData.label || "")
                                    color: page.textColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }
                            Label {
                                objectName: "gameFamicomDiskReason"
                                text: famicomDisk.disk?.reason || ""
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }

                        ColumnLayout {
                            id: nesHdPack
                            readonly property var pack: page.selectedGame?.mesenHdPack
                            visible: !!pack
                            Layout.fillWidth: true
                            spacing: 6

                            Label {
                                text: qsTr("NES / Famicom · HD Pack")
                                color: page.textColor
                                font.bold: true
                            }
                            SteamComboBox {
                                id: nesHdPackMode
                                objectName: "gameNesHdPack"
                                model: nesHdPack.pack?.choices || []
                                textRole: "label"
                                valueRole: "id"
                                currentIndex: Math.max(0, (nesHdPack.pack?.choices || []).findIndex(
                                    choice => choice.id === nesHdPack.pack?.selected))
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                Accessible.name: qsTr("Modo de HD Pack")
                            }
                            Label {
                                text: nesHdPack.pack?.reason || ""
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            Label {
                                objectName: "gameNesHdPackComparison"
                                text: nesHdPack.pack?.comparison?.reason || ""
                                visible: text !== ""
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                            RowLayout {
                                id: nesHdPackFrames
                                objectName: "gameNesHdPackFrames"
                                Layout.fillWidth: true
                                spacing: 8
                                readonly property var observedFrames: {
                                    const value = nesHdPack.pack && nesHdPack.pack.comparison
                                        ? nesHdPack.pack.comparison.frames : null
                                    // A lista publicada pelo Python chega como sequência do Qt.
                                    // Array.isArray seria falso e os quadros sumiriam.
                                    if (value == null || typeof value === "string" || typeof value.length !== "number")
                                        return []
                                    const frames = []
                                    for (let index = 0; index < value.length; ++index) {
                                        if (value[index])
                                            frames.push(value[index])
                                    }
                                    return frames
                                }
                                function frameFor(modeId) {
                                    for (let index = 0; index < observedFrames.length; ++index) {
                                        const frame = observedFrames[index]
                                        if (frame && frame.id === modeId)
                                            return frame
                                    }
                                    return null
                                }
                                Repeater {
                                    model: [
                                        {modeId: "original", title: qsTr("Original")},
                                        {modeId: "enhanced", title: qsTr("HD Pack")}
                                    ]
                                    delegate: ColumnLayout {
                                        id: frameColumn
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 4
                                        readonly property var frame: nesHdPackFrames.frameFor(modelData.modeId)
                                        Label {
                                            text: modelData.title
                                            color: page.textColor
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Rectangle {
                                            objectName: "gameNesHdPackFrame-" + modelData.modeId
                                            Layout.fillWidth: true
                                            Layout.preferredHeight: 120
                                            radius: 8
                                            color: page.backgroundColor
                                            border.width: 1
                                            border.color: page.borderColor
                                            Loader {
                                                anchors.fill: parent
                                                anchors.margins: 6
                                                active: !!frameColumn.frame
                                                sourceComponent: Image {
                                                    anchors.fill: parent
                                                    source: frameColumn.frame.imageUrl
                                                    fillMode: Image.PreserveAspectFit
                                                    asynchronous: true
                                                    cache: false
                                                }
                                            }
                                            Label {
                                                anchors.centerIn: parent
                                                width: parent.width - 12
                                                visible: !frameColumn.frame
                                                text: qsTr("Sem captura observada")
                                                color: page.mutedColor
                                                horizontalAlignment: Text.AlignHCenter
                                                wrapMode: Text.WordWrap
                                            }
                                        }
                                        Label {
                                            visible: !!frameColumn.frame
                                            text: frameColumn.frame
                                                ? frameColumn.frame.width + "×" + frameColumn.frame.height : ""
                                            color: page.mutedColor
                                            Layout.fillWidth: true
                                        }
                                    }
                                }
                            }
                            Button {
                                objectName: "gameNesHdPackSave"
                                text: qsTr("Salvar para o próximo lançamento")
                                enabled: !!nesHdPackMode.currentValue
                                    && nesHdPackMode.currentValue !== nesHdPack.pack?.selected
                                    && (nesHdPackMode.currentValue !== "enhanced" || nesHdPack.pack?.state === "ready")
                                palette.button: enabled ? page.cyanDarkColor : page.raisedColor
                                palette.buttonText: enabled ? page.textColor : page.mutedColor
                                Layout.fillWidth: true
                                Layout.minimumHeight: page.minimumTouchTarget
                                onClicked: page.dispatchAction({
                                    "id": "game.nes-hd-pack.set",
                                    "label": text,
                                    "enabled": true,
                                    "requiresConfirmation": true,
                                    "gameId": page.selectedGame.id,
                                    "presentationId": nesHdPackMode.currentValue
                                })
                            }
                        }

                        ColumnLayout {
                            id: msuAudioPanel
                            readonly property var msu: page.selectedGame?.snesMsuAudio
                            visible: !!msu
                            Layout.fillWidth: true
                            spacing: 4
                            Label {
                                text: qsTr("Áudio expandido · MSU-1")
                                color: page.textColor
                                font.bold: true
                            }
                            Label {
                                objectName: "gameSnesMsuAudio"
                                readonly property var info: msuAudioPanel.msu
                                text: {
                                    if (!info)
                                        return ""
                                    if (info.state === "detected")
                                        return qsTr("%n faixa(s) PCM detectada(s). O áudio depende do jogo ou patch carregado pelo Snes9x.", "", info.trackCount)
                                    if (info.state === "unverified")
                                        return qsTr("Não foi possível ler a pasta do cartucho.")
                                    if (info.invalidTrackCount)
                                        return qsTr("Revise %n faixa(s) PCM com formato inválido ou indisponível.", "", info.invalidTrackCount)
                                    return qsTr("Nenhuma faixa PCM correspondente foi detectada.")
                                }
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumHeight: performancePanel.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: performancePanel
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    ModernIcon { iconName: "speedometer"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Performance e upscaling"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                }
                                Label {
                                    text: qsTr("LSFG-VK: %1").arg(page.selectedGame.lsfgMode || qsTr("não configurado"))
                                    color: page.mutedColor
                                }
                                Label {
                                    text: qsTr("Upscaler: %1").arg(page.selectedGame.upscaler || qsTr("não configurado"))
                                    color: page.mutedColor
                                }
                                Button {
                                    text: qsTr("Configurar gráficos e fluidez")
                                    icon.name: "go-next"
                                    palette.button: page.raisedColor
                                    palette.buttonText: page.textColor
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    background: Rectangle {
                                        color: page.raisedColor
                                        border.color: parent.hovered || parent.activeFocus
                                            ? page.cyanColor : page.borderColor
                                        radius: 6
                                    }
                                    onClicked: page.openGameArea("graphicsPerformance")
                                }
                            }
                        }

                        // G45: o perfil de controle era resolvido e gravado sem
                        // que QML nenhum o desenhasse — o usuário não tinha como
                        // distinguir perfil escolhido de perfil valendo. O cartão
                        // só fica verde quando o autoconfig foi de fato aplicado.
                        ControlsProfileCard {
                            objectName: "gameControlsProfileCard"
                            visible: page.selectedGame.controlsProfile !== undefined
                                && page.selectedGame.controlsProfile !== null
                            Layout.fillWidth: true
                            profile: page.selectedGame.controlsProfile || null
                            visualScale: page.visualScale
                            onApplyAutoconfigRequested: function (action) {
                                if (action)
                                    page.actionRequested(action)
                            }
                            surfaceColor: page.backgroundColor
                            raisedColor: page.raisedColor
                            borderColor: page.borderColor
                            textColor: page.textColor
                            mutedColor: page.mutedColor
                            greenColor: page.greenColor
                            amberColor: page.amberColor
                            redColor: page.redColor
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumHeight: contentPanel.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: contentPanel
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    ModernIcon { iconName: "package-x-generic"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Conteúdo do jogo"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                }
                                Label {
                                    objectName: "gameContentUndeclared"
                                    visible: page.gameContentItems().length === 0
                                    text: qsTr("Esta plataforma ainda não declara conteúdo de jogo gerenciável.")
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                Repeater {
                                    model: page.gameContentRows()
                                    delegate: ColumnLayout {
                                        required property var modelData
                                        objectName: "gameContent_" + modelData.id
                                        Layout.fillWidth: true
                                        spacing: 1
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: modelData.label; color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                            Label {
                                                text: page.gameContentStateLabel(modelData.state)
                                                color: modelData.state === "ready" ? page.greenColor : page.mutedColor
                                                font.pixelSize: page.scaledTextSize(10)
                                                font.bold: true
                                            }
                                        }
                                        Label {
                                            text: modelData.detail
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(11)
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                    }
                                }
                                Label {
                                    visible: page.gameContentDeclares("updates") || page.gameContentDeclares("mods")
                                    text: qsTr("Updates: %1 • DLCs: %2 • Mods: %3")
                                        .arg(page.selectedGame.updateVersion || "—")
                                        .arg(page.selectedGame.dlcCount !== undefined
                                            ? page.selectedGame.dlcCount : "—")
                                        .arg(page.selectedGame.modsCount !== undefined
                                            ? page.selectedGame.modsCount : "—")
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    visible: page.gameContentDeclares("updates") || page.gameContentDeclares("mods")
                                    Button {
                                        text: qsTr("Updates e DLC")
                                        visible: page.gameContentDeclares("updates") || page.gameContentDeclares("dlc")
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        onClicked: page.openGameArea("updatesDlc")
                                    }
                                    Button {
                                        text: qsTr("Mods e cheats")
                                        visible: page.gameContentDeclares("mods")
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        enabled: page.selectedGame.id !== ""
                                        Accessible.description: qsTr("Gerenciar conteúdo local deste jogo.")
                                        onClicked: page.openGameArea("modsCheats")
                                    }
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumHeight: preservationPanel.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: preservationPanel
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    ModernIcon { iconName: "document-save"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Saves e shader cache"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                }
                                Label {
                                    text: qsTr("Save: %1 • Shaders: %2")
                                        .arg(page.selectedGame.saveState || "—")
                                        .arg(page.selectedGame.shaderCount !== undefined
                                            ? page.selectedGame.shaderCount : "—")
                                    color: page.mutedColor
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Button {
                                        text: qsTr("Backup e restaurar")
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        onClicked: page.openGameArea("saves")
                                    }
                                    Button {
                                        text: qsTr("Cache")
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        onClicked: page.openGameArea("shaderCache")
                                    }
                                }
                            }
                        }

                        Rectangle {
                            id: mediaPanel
                            visible: page.selectedGame.coverUrl !== undefined
                                && page.selectedGame.id !== ""
                            Layout.fillWidth: true
                            Layout.minimumHeight: mediaPanelBody.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: mediaPanelBody
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    ModernIcon { iconName: "image-x-generic"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Mídia"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                    Label {
                                        text: {
                                            var source = page.selectedGame.mediaSource || ""
                                            if (source === "custom") return qsTr("Customizada")
                                            if (source === "scraper") return qsTr("Scraping")
                                            if (source === "nca") return qsTr("NCA")
                                            if (source === "emulator-cache") return qsTr("Cache")
                                            return qsTr("Padrão")
                                        }
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(10)
                                        font.bold: true
                                        font.letterSpacing: 1
                                    }
                                }
                                Image {
                                    id: mediaPreview
                                    visible: page.selectedGame.coverUrl !== undefined
                                        && page.selectedGame.coverUrl !== ""
                                    source: page.selectedGame.coverUrl || ""
                                    sourceSize.width: 120
                                    sourceSize.height: 68
                                    fillMode: Image.PreserveAspectFit
                                    Layout.preferredHeight: 68
                                    Layout.preferredWidth: 120
                                    Layout.alignment: Qt.AlignHCenter
                                    Layout.maximumHeight: 68
                                    Accessible.name: qsTr("Preview de mídia")
                                }
                                Flow {
                                    visible: (page.selectedGame.mediaCandidates || []).length > 0
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Repeater {
                                        model: page.selectedGame.mediaCandidates || []
                                        delegate: Rectangle {
                                            required property int index
                                            required property var modelData
                                            width: 56
                                            height: 56
                                            radius: 6
                                            color: index === (page.selectedGame.mediaCandidateIdx || -1)
                                                ? page.cyanDarkColor : page.surfaceColor
                                            border.color: index === (page.selectedGame.mediaCandidateIdx || -1)
                                                ? page.cyanColor : page.borderColor
                                            border.width: index === (page.selectedGame.mediaCandidateIdx || -1) ? 2 : 1
                                            Accessible.name: qsTr("Candidato %1: %2").arg(index + 1).arg(modelData.mediaKind || "")
                                            Image {
                                                anchors.centerIn: parent
                                                width: 48
                                                height: 48
                                                source: modelData.url || ""
                                                sourceSize.width: 48
                                                sourceSize.height: 48
                                                fillMode: Image.PreserveAspectFit
                                                visible: modelData.url && modelData.url.length > 0
                                            }
                                            Label {
                                                anchors.bottom: parent.bottom
                                                anchors.horizontalCenter: parent.horizontalCenter
                                                text: {
                                                    var kind = modelData.mediaKind || ""
                                                    if (kind === "boxart" || kind === "grid") return qsTr("Cx")
                                                    if (kind === "hero") return qsTr("Hr")
                                                    if (kind === "icon") return qsTr("Ic")
                                                    if (kind === "logo") return qsTr("Lg")
                                                    if (kind === "screenshot") return qsTr("Sc")
                                                    return kind.charAt(0).toUpperCase()
                                                }
                                                color: page.mutedColor
                                                font.pixelSize: page.scaledTextSize(8)
                                                font.bold: true
                                                visible: !(modelData.url && modelData.url.length > 0)
                                            }
                                            MouseArea {
                                                anchors.fill: parent
                                                cursorShape: Qt.PointingHandCursor
                                                onClicked: {
                                                    if (index !== (page.selectedGame.mediaCandidateIdx || -1)) {
                                                        page.dispatchAction({
                                                            "id": "game.media.select:" + page.selectedGame.id + ":" + index,
                                                            "label": qsTr("Selecionar candidato %1").arg(index + 1),
                                                            "enabled": true,
                                                            "requiresConfirmation": false,
                                                            "gameId": page.selectedGame.id,
                                                            "candidateIdx": index
                                                        })
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Button {
                                        text: qsTr("Importar")
                                        icon.name: "document-import"
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        Accessible.description: qsTr("Importar mídia personalizada do disco.")
                                        onClicked: page.dispatchAction({
                                            "id": "game.media.import:" + page.selectedGame.id,
                                            "label": qsTr("Importar mídia personalizada"),
                                            "enabled": true,
                                            "requiresConfirmation": true,
                                            "gameId": page.selectedGame.id
                                        })
                                    }
                                    Button {
                                        text: qsTr("Buscar dados e mídias")
                                        icon.name: "edit-find"
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        Accessible.description: qsTr("Buscar dados e mídias na internet.")
                                        onClicked: page.dispatchAction({
                                            "id": "game.media.search:" + page.selectedGame.id,
                                            "label": qsTr("Buscar dados e mídias"),
                                            "enabled": true,
                                            "requiresConfirmation": false,
                                            "gameId": page.selectedGame.id
                                        })
                                    }
                                    Button {
                                        text: qsTr("Limpar")
                                        icon.name: "edit-clear"
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: page.raisedColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        Accessible.description: qsTr("Limpar mídia personalizada.")
                                        onClicked: page.dispatchAction({
                                            "id": "game.media.clear:" + page.selectedGame.id,
                                            "label": qsTr("Limpar mídia personalizada"),
                                            "enabled": true,
                                            "requiresConfirmation": true,
                                            "gameId": page.selectedGame.id
                                        })
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Label {
                                        visible: page.selectedGame.mediaErrors !== undefined
                                            && Object.keys(page.selectedGame.mediaErrors).length > 0
                                        text: qsTr("Provedores com erro: %1").arg(
                                            Object.keys(page.selectedGame.mediaErrors || {}).map(
                                                function(name) {
                                                    const categories = page.selectedGame.mediaErrorCategories || {}
                                                    return qsTr("%1 (%2)").arg(name).arg(
                                                        page.providerCategoryLabel(
                                                            categories[name] || page.selectedGame.mediaErrors[name]
                                                        )
                                                    )
                                                }
                                            ).join(", "))
                                        color: page.amberColor
                                        font.pixelSize: page.scaledTextSize(10)
                                        Layout.fillWidth: true
                                        wrapMode: Text.Wrap
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    TextField {
                                        id: steamUserIdField
                                        visible: page.selectedGame.steamAppId !== undefined
                                            && page.selectedGame.steamAppId > 0
                                        placeholderText: qsTr("ID da conta local Steam (userdata)")
                                        text: page.steamUserId
                                        color: page.textColor
                                        placeholderTextColor: page.mutedColor
                                        selectByMouse: true
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        onTextChanged: page.steamUserId = text
                                        background: Rectangle {
                                            color: page.surfaceColor
                                            border.color: steamUserIdField.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        Accessible.name: qsTr("Steam user ID para publicação de mídia")
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Button {
                                        id: publishSteamBtn
                                        text: page.selectedGame.steamViewState === "published"
                                            ? qsTr("Publicado") : qsTr("Publicar na Steam")
                                        icon.name: "steam"
                                        enabled: page.selectedGame.steamViewState !== "published"
                                            && page.selectedGame.steamAppId !== undefined
                                            && page.selectedGame.steamAppId > 0
                                            && page.selectedGame.optimizedState === "ready"
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: publishSteamBtn.enabled
                                                ? page.raisedColor : page.surfaceColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        onClicked: page.dispatchAction({
                                            "id": "game.media.publish-steam:" + page.selectedGame.id,
                                            "label": qsTr("Publicar mídia na Steam"),
                                            "enabled": true,
                                            "requiresConfirmation": true,
                                            "gameId": page.selectedGame.id,
                                            "steamUserId": page.steamUserId || ""
                                        })
                                    }
                                    Button {
                                        id: unpublishSteamBtn
                                        text: qsTr("Remover da Steam")
                                        icon.name: "steam"
                                        enabled: page.selectedGame.steamViewState === "published"
                                        palette.button: page.raisedColor
                                        palette.buttonText: page.textColor
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: page.minimumTouchTarget
                                        background: Rectangle {
                                            color: unpublishSteamBtn.enabled
                                                ? page.raisedColor : page.surfaceColor
                                            border.color: parent.hovered || parent.activeFocus
                                                ? page.cyanColor : page.borderColor
                                            radius: 6
                                        }
                                        onClicked: page.dispatchAction({
                                            "id": "game.media.unpublish-steam:" + page.selectedGame.id,
                                            "label": qsTr("Remover mídia da Steam"),
                                            "enabled": true,
                                            "requiresConfirmation": true,
                                            "gameId": page.selectedGame.id,
                                            "steamUserId": page.steamUserId || ""
                                        })
                                    }
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            Layout.minimumHeight: toolsPanel.implicitHeight + 24
                            color: page.backgroundColor
                            border.color: page.borderColor
                            radius: 8
                            ColumnLayout {
                                id: toolsPanel
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    ModernIcon { iconName: "configure"; iconColor: page.cyanColor; Layout.preferredWidth: 20; Layout.preferredHeight: 20 }
                                    Label { text: qsTr("Disco e integridade"); color: page.textColor; font.bold: true; Layout.fillWidth: true }
                                }
                                Button {
                                    text: qsTr("Converter NSP → NSZ")
                                    visible: page.canConvertToNsz(page.selectedGame)
                                    icon.name: "document-export"
                                    palette.button: page.raisedColor
                                    palette.buttonText: page.textColor
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    background: Rectangle {
                                        color: page.raisedColor
                                        border.color: parent.hovered || parent.activeFocus
                                            ? page.cyanColor : page.borderColor
                                        radius: 6
                                    }
                                    onClicked: page.openGameArea("advanced")
                                }
                                Button {
                                    text: qsTr("Revisar nome e metadados")
                                    icon.name: "edit-rename"
                                    palette.button: page.raisedColor
                                    palette.buttonText: page.textColor
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    background: Rectangle {
                                        color: page.raisedColor
                                        border.color: parent.hovered || parent.activeFocus
                                            ? page.cyanColor : page.borderColor
                                        radius: 6
                                    }
                                    onClicked: page.openGameArea("media")
                                }
                                Button {
                                    visible: Boolean(page.selectedGame.removeFromLibraryAction)
                                    text: qsTr("Remover da biblioteca…")
                                    icon.name: "list-remove"
                                    palette.button: page.raisedColor
                                    palette.buttonText: page.textColor
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.description: qsTr("O arquivo original continua no mesmo lugar.")
                                    onClicked: page.dispatchAction(page.selectedGame.removeFromLibraryAction)
                                }
                                Button {
                                    visible: !page.selectedGame.removeFromLibraryAction
                                    text: qsTr("Excluir ROM…")
                                    icon.name: "edit-delete"
                                    enabled: Boolean(page.selectedGame.deleteAction)
                                    palette.button: page.raisedColor
                                    palette.buttonText: page.redColor
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: page.minimumTouchTarget
                                    Accessible.description: qsTr("A remoção exige confirmação e mantém backup transacional para rollback.")
                                    onClicked: page.dispatchAction(page.selectedGame.deleteAction)
                                }
                            }
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            color: "transparent"
                            border.color: page.borderColor
                            radius: 8
                            height: advancedHeader.height + advancedBody.height
                            property bool expanded: false
                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 7
                                Item {
                                    id: advancedHeader
                                    width: parent.width
                                    height: page.minimumTouchTarget
                                    RowLayout {
                                        anchors.fill: parent
                                        spacing: 8
                                        ModernIcon {
                                            iconName: "preferences-system"
                                            iconColor: page.cyanColor
                                            Layout.preferredWidth: 20
                                            Layout.preferredHeight: 20
                                        }
                                        Label {
                                            text: qsTr("Avançado")
                                            color: page.textColor
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: parent.parent.parent.expanded ? "▲" : "▼"
                                            color: page.mutedColor
                                            font.pixelSize: page.scaledTextSize(12)
                                        }
                                    }
                                    MouseArea {
                                        anchors.fill: parent
                                        activeFocusOnTab: true
                                        cursorShape: Qt.PointingHandCursor
                                        Accessible.role: Accessible.Button
                                        Accessible.name: parent.parent.parent.expanded
                                            ? qsTr("Recolher opções avançadas")
                                            : qsTr("Expandir opções avançadas")
                                        onClicked: parent.parent.parent.expanded = !parent.parent.parent.expanded
                                        Keys.onReturnPressed: parent.parent.parent.expanded = !parent.parent.parent.expanded
                                        Keys.onEnterPressed: parent.parent.parent.expanded = !parent.parent.parent.expanded
                                        Keys.onSpacePressed: parent.parent.parent.expanded = !parent.parent.parent.expanded
                                    }
                                }
                                ColumnLayout {
                                    id: advancedBody
                                    width: parent.width
                                    visible: parent.parent.expanded
                                    spacing: 7
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        CheckBox {
                                            id: steamAutoPubCheck
                                            checked: page.globalSettings.autoPublishSteam === true
                                            Accessible.name: qsTr("Publicar automaticamente na Steam")
                                            Layout.minimumWidth: page.minimumTouchTarget
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            onClicked: page.actionRequested({"id": "emulation.global.set-auto-publish-steam", "label": qsTr("Atualizar publicação automática"), "enabled": true, "value": checked})
                                        }
                                        Label {
                                            text: qsTr("Publicar automaticamente na Steam")
                                            color: page.textColor
                                            Layout.fillWidth: true
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                    Label {
                                        text: qsTr("Ao buscar mídia com sucesso, publica automaticamente o artwork na Steam.")
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(10)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        CheckBox {
                                            id: preferNcaCheck
                                            checked: page.globalSettings.preferNativeNca !== false
                                            Accessible.name: qsTr("Preferir extração NCA nativa")
                                            Layout.minimumWidth: page.minimumTouchTarget
                                            Layout.minimumHeight: page.minimumTouchTarget
                                            onClicked: page.actionRequested({"id": "emulation.global.set-prefer-native-nca", "label": qsTr("Atualizar preferência NCA"), "enabled": true, "value": checked})
                                        }
                                        Label {
                                            text: qsTr("Preferir extração NCA nativa como fallback de mídia")
                                            color: page.textColor
                                            Layout.fillWidth: true
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                    Label {
                                        text: qsTr("Usa o ícone extraído do arquivo NCA da ROM como fallback quando não há mídia externa.")
                                        color: page.mutedColor
                                        font.pixelSize: page.scaledTextSize(10)
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }

                        Label {
                            text: qsTr("Ações mutáveis continuam sujeitas a preview, confirmação e rollback.")
                            color: page.mutedColor
                            font.pixelSize: page.scaledTextSize(10)
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        Item { Layout.fillWidth: true; Layout.preferredHeight: page.bottomSafeInset }
                    }
                }
            }
        }

    }
}
