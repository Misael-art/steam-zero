// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "sizes.js" as Sizes

Rectangle {
    id: panel

    property color backgroundColor: "#071019"
    property color surfaceColor: "#0d1924"
    property color raisedColor: "#122131"
    property color borderColor: "#2a3a49"
    property color textColor: "#f2f6fb"
    property color mutedColor: "#9eabba"
    property color cyanColor: "#13bdf2"
    property color cyanDarkColor: "#0a5f85"
    property color greenColor: "#59d35d"
    property color amberColor: "#ff9f1a"
    property color redColor: "#ff6b73"
    property real visualScale: 1.0
    property bool reducedMotion: false
    readonly property int minimumInteractiveTarget: 48
    readonly property int titlePixelSize: editorTitle.font.pixelSize

    property var requestAction: function(_ida, _payload, _cb, _ecb) {}
    property var request: function(_method, _path, _payload, _cb, _ecb) {}
    property var localPath: function(url) {
        const value = String(url || "")
        return value.startsWith("file://")
            ? decodeURIComponent(value.replace(/^file:\/\/(?:localhost)?/, ""))
            : ""
    }

    property bool compactLayout: false
    property bool studioWorkspace: false
    property bool studioWorkspaceReady: true
    property bool studioWorkspaceVisited: false
    readonly property bool studioCanStart: studioWorkspace && studioWorkspaceReady
    onStudioCanStartChanged: if (studioCanStart) studioWorkspaceVisited = true
    property bool journeyMode: false
    property bool sceneMode: false
    // Tema ativo no host (dashboard.theme.activeId). Main.qml deve vincular.
    property string activeThemeId: ""
    // Nome de apresentacao do tema em vigor. Vazio significa "o tema
    // preferido nao esta disponivel no catalogo" — a UI diz isso, em vez de
    // cair para o ID tecnico.
    property string activeThemeName: ""

    // O ID tecnico (org.steamzero.aura) nunca e o titulo apresentado. Quando o
    // pacote nao declara nome, a UI diz que o nome falta em vez de exibir o ID
    // como se fosse o nome do tema; o ID continua visivel no detalhe tecnico.
    function themeLabel(entry) {
        if (!entry)
            return qsTr("Tema sem nome")
        return String(entry.displayName || entry.name || qsTr("Tema sem nome"))
    }
    property var applyPlan: null
    property var exportPlan: null

    property alias retrofeImportDialogControl: retrofeImportDialog
    property alias retrofeImportApplyControl: retrofeImportApplyButton
    property alias esdeImportDialogControl: esdeImportDialog
    property alias esdeImportApplyControl: esdeImportApplyButton
    property alias applyConfirmControl: applyConfirmButton
    property alias journeyPanelControl: journeyPanel
    property var effectColorDialogControl: null

    signal applied()
    signal exported(string destination)

    color: panel.backgroundColor
    // Garante altura mínima útil quando embutido em ScrollView do shell.
    implicitHeight: 560

    // -- state --------------------------------------------------------------
    property string editorSessionId: ""
    property var editorManifest: ({})
    property var editorTokens: ({})
    property bool editorReadOnly: false
    property bool editorDirty: false
    /// Há trabalho que fechar perderia: rascunho alterado ou pedido ainda não
    /// respondido. Toda saída do editor consulta isto antes de encerrar a sessão.
    readonly property bool editorHasUnsavedDraft: panel.editorSessionId !== ""
        && !panel.editorReadOnly
        && (panel.editorDirty || panel.editorDraftMutationInFlight
            || panel.editorMutationQueue.some(function(entry) {
                return entry.allowClosedSession !== true
            }))
    /// O cancelamento de uma sessão já descartada também ocupa a fila, mas não é
    /// trabalho do rascunho aberto e não deve fazer a saída perguntar.
    property bool editorDraftMutationInFlight: false
    property bool editorCloseSaving: false
    property string editorCloseNotice: ""
    readonly property bool draftExitDialogOpen: draftExitDialog.visible
    property var editorMutationQueue: []
    property bool editorMutationInFlight: false
    property int editorMutationGeneration: 0
    property int editorLoadGeneration: 0
    property int editorPreviewRequestGeneration: 0
    // Histórico de autoria devolvido pelo backend (V3). Nunca é calculado aqui:
    // undo/redo e `dirty` vêm do documento, para o preview não divergir dele.
    property var editorHistory: ({canUndo: false, canRedo: false})
    // Slot de mídia em edição no inspector de enquadramento.
    property string mediaRecipeRole: "focusedCover"
    property string effectStackName: "focusedCover"
    property string motionTimelineName: "entrada"
    property string motionNewTimelineKind: "sequence"
    property string motionStateName: "focused"
    readonly property var motionStateOptions: editorMotionSchema.states || ["normal", "focused",
        "selected", "pressed", "disabled", "loading", "missing", "error", "offline",
        "playing", "idle", "menuOpen"]
    property string bindingLayoutName: ""
    property string bindingPropName: ""
    // Declaração do tema (cadeia extends + rascunho), sem negociação por tier ou
    // acessibilidade: base dos inspetores. O preview pode omitir efeitos; isto não.
    property var editorDeclared: ({effects: ({}), sceneMotion: null})
    property var editorEffectSchema: ({})
    property var editorMotionSchema: ({})
    property var editorAssetRecipeSchema: ({nodeTypes: [], nodes: ({})})
    property var editorBindingSchema: ({fields: [], mediaFields: ({})})
    property string nativeMediaRoleValue: "master:logo"
    readonly property var nativeMediaRoleOptions: {
        const options = [
            {value: "master:logo", label: qsTr("Imagem específica · logotipo")},
            {value: "master:background", label: qsTr("Imagem específica · fundo")},
            {value: "master:sidebar", label: qsTr("Imagem específica · barra lateral")}
        ]
        const fields = editorBindingSchema.mediaFields || ({})
        const labels = {
            logoUrl: qsTr("Logotipo do jogo"), coverUrl: qsTr("Capa do jogo"),
            fanartUrl: qsTr("Arte de fundo do jogo"), iconUrl: qsTr("Ícone do jogo"),
            marqueeUrl: qsTr("Marquise do jogo"), screenshotUrl: qsTr("Captura de tela do jogo")
        }
        for (const field of Object.keys(fields))
            if (fields[field] === "image") options.push({value: field, label: labels[field] || field})
        return options
    }
    property string authoringNotice: ""
    // Sobe quando uma edição é recusada: os campos reconstroem e voltam ao valor
    // declarado, em vez de continuar exibindo o texto rejeitado.
    property int authoringRevision: 0
    property var editorThemeList: []
    property int effectColorIndex: -1
    property string effectColorParameter: ""
    property string esdeImportSource: ""
    property var esdeImportSchemes: []
    property int esdeImportSchemeIndex: -1
    property string esdeImportName: ""
    property bool esdeImportBusy: false
    property string esdeImportNotice: ""
    property bool esdeImportNoticeIsError: false
    /// Geração do pedido de importação ES-DE: cada disparo e cada fechamento
    /// incrementam, e a resposta só escreve na superfície se carregar a geração
    /// corrente. O pedido em voo não é cancelado — o que se descarta é o efeito
    /// dele. Molde: `retrofeImportGeneration`, abaixo.
    property int esdeImportGeneration: 0
    property string packageImportSource: ""
    property var packageImportPreview: null
    property bool packageImportOverwrite: false
    property bool packageImportBusy: false
    property int packageImportGeneration: 0
    property string packageImportedThemeId: ""
    property string packageImportNotice: ""
    property bool packageImportNoticeIsError: false
    onPackageImportSourceChanged: panel.invalidatePackageReview()
    property string retrofeImportSource: ""
    property var retrofeImportLayouts: []
    property int retrofeImportLayoutIndex: -1
    property string retrofeImportSceneId: ""
    property string retrofeImportName: ""
    property string retrofeImportAuthor: ""
    property string retrofeImportLicense: ""
    property bool retrofeImportOverwrite: false
    property bool retrofeImportBusy: false
    property string retrofeImportNotice: ""
    property bool retrofeImportNoticeIsError: false
    /// Geração do pedido de importação RetroFE. Cada disparo e cada fechamento
    /// incrementam; a resposta só escreve na superfície se carregar a geração
    /// corrente. Sem isto, um `inspect`/`apply` que chega depois de a superfície
    /// ter mudado reabre estado que o usuário já abandonou — e o pedido mais novo
    /// perde para o anterior, porque os dois voam juntos (o `requestAction` de
    /// `Main.qml`, via `actionIsPending`, só deduplica payload idêntico). O pedido
    /// em voo NÃO é cancelado: o que se descarta é o efeito dele.
    property int retrofeImportGeneration: 0
    // Objeto QML completo do tema (themeId/themeVersion/resolved/effects), na
    // forma exata de ``to_theme_qml_object``. O ThemeBridge espera esse formato
    // em ``_source.resolved`` — alimentá-lo com o dicionário de tokens puro
    // fazia o preview cair no fallback claro e publicar binding warnings.
    property var editorPreviewObject: null
    property string assetRecipeSelection: "original"
    property int assetRecipeNodeIndex: 0
    property string assetRecipeFieldSelection: ""
    property string assetRecipeNewName: ""
    property string assetRecipeNewSourceSlot: ""
    property string assetRecipeNewNodeType: "recolor"
    property string assetRecipeProfileTier: "cinematic"
    property string assetRecipePreviewTier: "cinematic"
    property string assetRecipePreviewWidth: "1280"
    property string assetRecipePreviewHeight: "720"
    property bool assetRecipeProfilePreviewActive: false
    property int assetRecipeBreakpointIndex: -1
    property string assetRecipeBreakpointId: ""
    property string assetRecipeBreakpointRecipe: ""
    property string assetRecipeBreakpointPriority: "10"
    property string assetRecipeBreakpointMinWidth: "1280"
    property string assetRecipeBreakpointMaxWidth: ""
    property string assetRecipeBreakpointMinHeight: ""
    property string assetRecipeBreakpointMaxHeight: ""
    property var nativeSources: []
    readonly property bool assetRecipeDemoActive:
        editorManifest.id === "org.steamzero.asset-recipes-demo"
        && Object.keys(_previewBridge.assetRecipes).length > 0
    readonly property var assetRecipeBook: editorDeclared.assetRecipes || ({})
    readonly property var assetRecipeRecipes: assetRecipeBook.recipes || ({})
    readonly property var assetRecipeProfiles: assetRecipeBook.profiles || ({})
    readonly property var assetRecipeBreakpoints: Array.isArray(assetRecipeProfiles.breakpoints)
        ? assetRecipeProfiles.breakpoints : []
    readonly property var assetRecipeCurrentBreakpoint:
        assetRecipeBreakpointIndex >= 0 && assetRecipeBreakpointIndex < assetRecipeBreakpoints.length
            ? assetRecipeBreakpoints[assetRecipeBreakpointIndex] : null
    readonly property bool assetRecipeEditorActive:
        Object.keys(assetRecipeRecipes).length > 0
        && Object.keys(_previewBridge.assetRecipes).length > 0
    readonly property var assetRecipeAvailableSlots:
        editorPreviewObject && editorPreviewObject.assets
            ? Object.keys(editorPreviewObject.assets) : []
    readonly property bool assetRecipeCanInitialize:
        editorSessionId !== "" && !editorReadOnly && !assetRecipeEditorActive
        && assetRecipeAvailableSlots.length > 0
    readonly property var assetRecipeCurrent: assetRecipeRecipes[assetRecipeSelection] || null
    readonly property var assetRecipeNodes:
        assetRecipeCurrent && Array.isArray(assetRecipeCurrent.nodes)
            ? assetRecipeCurrent.nodes : []
    readonly property var assetRecipeCurrentNode:
        assetRecipeNodeIndex >= 0 && assetRecipeNodeIndex < assetRecipeNodes.length
            ? assetRecipeNodes[assetRecipeNodeIndex] : null
    readonly property var assetRecipeCurrentNodeSchema:
        assetRecipeCurrentNode
            ? ((editorAssetRecipeSchema.nodes || ({}))[assetRecipeCurrentNode.type] || ({}))
            : ({})
    readonly property var assetRecipeCurrentFields:
        assetRecipeCurrentNodeSchema.fields || ({})
    readonly property var assetRecipeFieldSpec:
        assetRecipeCurrentFields[assetRecipeFieldSelection] || ({})
    readonly property var assetRecipeSourceUris:
        editorPreviewObject && editorPreviewObject.assetUris ? editorPreviewObject.assetUris : ({})
    readonly property url assetRecipeSource:
        assetRecipeSourceUris[assetRecipeBook.sourceSlot]
        || (editorManifest.id === "org.steamzero.asset-recipes-demo"
            ? Qt.resolvedUrl("../../themes/org.steamzero.asset-recipes-demo/assets/source.svg") : "")
    readonly property bool assetRecipePreviewActive:
        assetRecipeEditorActive && assetRecipeSource.toString() !== ""
    readonly property bool assetRecipePreviewReady:
        assetRecipePreviewActive && assetRecipePreview.sourceStatus === Image.Ready
    readonly property int assetRecipePreviewDecodeCount: assetRecipePreview.sourceDecodeCount
    readonly property var assetRecipeResolvedSelection: _previewBridge.assetRecipeSelection
    readonly property string assetRecipePreviewRecipeName:
        assetRecipeProfilePreviewActive && assetRecipeResolvedSelection
            && assetRecipeRecipes[assetRecipeResolvedSelection.recipe]
            ? String(assetRecipeResolvedSelection.recipe) : assetRecipeSelection
    readonly property var assetRecipePreviewRecipe:
        _previewBridge.assetRecipes[assetRecipePreviewRecipeName]
            || _previewBridge.assetRecipes[assetRecipeSelection] || null
    readonly property var sceneLayoutPreview: {
        const layouts = _previewBridge.sceneLayoutPreview.layouts || ({})
        return layouts[panel.bindingLayoutName] || layouts.previewTitles || layouts[Object.keys(layouts)[0]] || null
    }
    readonly property bool sceneLayoutPreviewActive:
        editorSessionId !== "" && sceneLayoutPreview !== null
    readonly property int sceneLayoutPreviewEntryCount:
        sceneLayoutPreviewActive ? sceneLayoutRepeater.entryCount : 0

    function sceneLayoutPreviewEntryAt(index) {
        return sceneLayoutPreviewActive ? sceneLayoutRepeater.entryAt(index) : null
    }

    readonly property var dynamicPalettePreview: _previewBridge.dynamicPalette.swatches
        ? _previewBridge.dynamicPalette.swatches : null
    readonly property bool dynamicPalettePreviewActive:
        editorSessionId !== "" && dynamicPalettePreview !== null
    readonly property var glassPreview: _previewBridge.glassPreview.panels
        ? _previewBridge.glassPreview.panels.previewCard : null
    readonly property bool glassPreviewActive:
        editorSessionId !== "" && glassPreview !== null
    readonly property var sceneMotionPreview: _previewBridge.sceneMotionPreview.states
        ? _previewBridge.sceneMotionPreview : null
    readonly property bool sceneMotionPreviewActive:
        editorSessionId !== "" && sceneMotionPreview !== null
    readonly property int sceneMotionFocusDuration:
        sceneMotionPreviewActive && sceneMotionPreview.transitions
            && sceneMotionPreview.transitions.focusIn
            ? Number(sceneMotionPreview.transitions.focusIn.duration) : 0
    readonly property var sceneSurfacePreview: _previewBridge.sceneSurfacePreview.slots
        ? _previewBridge.sceneSurfacePreview : null
    readonly property bool sceneSurfacePreviewActive:
        editorSessionId !== "" && sceneSurfacePreview !== null
    readonly property int sceneSurfaceSaveCount:
        sceneSurfacePreviewActive && sceneSurfaceRepeater.saveCount
            ? sceneSurfaceRepeater.saveCount : 0
    readonly property bool sceneSurfaceThumbnailFallback:
        sceneSurfacePreviewActive && sceneSurfaceRepeater.thumbnailFallback
    readonly property bool sceneSurfaceCriticalVisible:
        sceneSurfacePreviewActive && sceneSurfaceRepeater.criticalVisible
    readonly property var studioGraph: _previewBridge.studioGraph.nodes
        ? _previewBridge.studioGraph : null
    readonly property bool studioGraphActive:
        editorSessionId !== "" && studioGraph !== null
    readonly property int studioGraphNodeCount:
        studioGraphActive ? studioCanvas.nodeCount : 0
    readonly property string studioGraphSelectedId:
        studioGraphActive ? studioCanvas.selectedId : ""
    readonly property string studioGraphSelectedKind:
        studioGraphActive ? studioCanvas.selectedKind : ""
    readonly property int studioGraphConstraintCount:
        studioGraphActive ? studioCanvas.selectedConstraintCount : 0
    readonly property string studioGraphConstraintCode:
        studioGraphActive ? studioCanvas.selectedConstraintCode : ""
    readonly property int studioGraphTimelineDuration:
        studioGraphActive ? studioCanvas.selectedTimelineDuration : 0
    readonly property int studioGraphDeclaredCost:
        studioGraphActive ? studioCanvas.declaredCost : 0
    readonly property bool studioGraphWithinBudget:
        studioGraphActive && studioCanvas.withinBudget
    readonly property bool studioGraphBudgetMeasured:
        studioGraphActive && studioCanvas.budgetMeasured
    readonly property string studioGraphBindingPath:
        studioGraphActive ? studioCanvas.selectedBindingPath : ""

    function studioGraphSelect(nodeId) {
        return studioGraphActive ? studioCanvas.select(nodeId) : false
    }

    readonly property var editorDiagnostics: _previewBridge.editorDiagnostics
    readonly property bool editorDiagnosticsActive:
        editorDiagnostics && editorDiagnostics.length > 0
    readonly property string editorDiagnosticCode:
        editorDiagnosticsActive ? String(editorDiagnostics[0].code) : ""

    property var _previewBridge: ThemeBridge {
        // O ThemeBridge espera em ``_source.resolved`` o objeto QML completo do
        // tema (themeId/themeVersion/resolved/effects), como o Main.qml entrega
        // o ``dashboard.resolved``. Alimentá-lo com o dicionário de tokens puro
        // fazia o preview cair no fallback claro e publicar binding warnings.
        _source: panel.editorPreviewObject ? {"resolved": panel.editorPreviewObject} : null
    }

    function isActiveTheme(themeId) {
        return themeId && panel.activeThemeId && themeId === panel.activeThemeId
    }

    function refreshThemeList() {
        panel.request("GET", "/theme/list", {}, function(resp) {
            panel.editorThemeList = resp.themes || []
        })
    }

    function resetEsdeImport() {
        // Fechar revoga o pedido em voo: a resposta que chegar depois daqui não tem
        // mais superfície a que pertencer. Molde: `resetRetrofeImport()`, abaixo.
        panel.esdeImportGeneration += 1
        panel.esdeImportSource = ""
        panel.esdeImportSchemes = []
        panel.esdeImportSchemeIndex = -1
        panel.esdeImportName = ""
        panel.esdeImportBusy = false
        panel.esdeImportNotice = ""
        panel.esdeImportNoticeIsError = false
    }

    function inspectEsdeImport() {
        const source = panel.esdeImportSource.trim()
        if (source === "")
            return
        const ocupadoAntes = panel.esdeImportBusy
        const geracao = panel.esdeImportGeneration + 1
        panel.esdeImportGeneration = geracao
        panel.esdeImportBusy = true
        panel.esdeImportNotice = ""
        panel.esdeImportNoticeIsError = false
        const despachado = panel.requestAction("theme.import.esde.inspect", {source: source},
            function(response) {
                if (geracao !== panel.esdeImportGeneration)
                    return
                panel.esdeImportBusy = false
                panel.esdeImportSchemes = response && response.schemes
                    ? response.schemes : []
                panel.esdeImportSchemeIndex = panel.esdeImportSchemes.length > 0 ? 0 : -1
                panel.esdeImportNotice = panel.esdeImportSchemes.length > 0
                    ? qsTr("Escolha um esquema e dê um nome ao tema editável.")
                    : qsTr("Nenhum esquema de cor importável foi encontrado.")
                panel.esdeImportNoticeIsError = panel.esdeImportSchemes.length === 0
            },
            function(message) {
                if (geracao !== panel.esdeImportGeneration)
                    return
                panel.esdeImportBusy = false
                panel.esdeImportSchemes = []
                panel.esdeImportSchemeIndex = -1
                panel.esdeImportNotice = String(message || qsTr("Não foi possível examinar o tema."))
                panel.esdeImportNoticeIsError = true
            })
        // Mesmo vínculo do molde RetroFE: `requestAction` devolve `false` sem callback
        // quando `actionIsPending` já conhece aquele payload, e a recusa é um
        // não-acontecimento — devolve a superfície ao que ela era antes do clique.
        // Ver `inspectRetrofeImport`.
        if (!despachado) {
            panel.esdeImportGeneration = geracao - 1
            panel.esdeImportBusy = ocupadoAntes
        }
    }

    function applyEsdeImport() {
        if (panel.esdeImportSchemeIndex < 0 || panel.esdeImportName.trim() === "")
            return
        const selected = panel.esdeImportSchemes[panel.esdeImportSchemeIndex]
        const scheme = selected && selected.scheme
            ? String(selected.scheme) : String(selected || "")
        if (scheme === "")
            return
        const ocupadoAntes = panel.esdeImportBusy
        const geracao = panel.esdeImportGeneration + 1
        panel.esdeImportGeneration = geracao
        panel.esdeImportBusy = true
        panel.esdeImportNotice = ""
        panel.esdeImportNoticeIsError = false
        const despachado = panel.requestAction("theme.import.esde.apply", {
            source: panel.esdeImportSource.trim(),
            scheme: scheme,
            name: panel.esdeImportName.trim()
        }, function(response) {
            if (geracao !== panel.esdeImportGeneration)
                return
            panel.esdeImportBusy = false
            panel.refreshThemeList()
            panel.esdeImportNotice = qsTr("Tema importado como editável; ele ainda não foi aplicado.")
            panel.esdeImportNoticeIsError = false
            panel.esdeImportSchemes = []
            panel.esdeImportSchemeIndex = -1
            panel.esdeImportName = ""
        }, function(message) {
            if (geracao !== panel.esdeImportGeneration)
                return
            panel.esdeImportBusy = false
            panel.esdeImportNotice = String(message || qsTr("Não foi possível importar o tema."))
            panel.esdeImportNoticeIsError = true
        })
        // ver `inspectEsdeImport`, acima: a recusa por payload idêntico tem de devolver
        // a bandeira ao que ela era antes do clique, senão "Importar" habilita sobre um
        // importador que ainda vai responder — ou prende o diálogo se o pedido já tiver
        // sido revogado pelo fechamento.
        if (!despachado) {
            panel.esdeImportGeneration = geracao - 1
            panel.esdeImportBusy = ocupadoAntes
        }
    }

    function resetPackageImport() {
        panel.packageImportSource = ""
        panel.invalidatePackageReview()
    }

    function invalidatePackageReview() {
        ++panel.packageImportGeneration
        panel.packageImportPreview = null
        panel.packageImportOverwrite = false
        panel.packageImportedThemeId = ""
        panel.packageImportBusy = false
        panel.packageImportNotice = ""
        panel.packageImportNoticeIsError = false
    }

    function inspectPackageImport() {
        const source = panel.packageImportSource.trim()
        if (source === "" || packageImportBusy)
            return
        panel.invalidatePackageReview()
        const generation = panel.packageImportGeneration
        panel.packageImportBusy = true
        panel.packageImportNotice = ""
        panel.packageImportNoticeIsError = false
        const dispatched = panel.requestAction("theme.import.package.inspect", {source: source},
            function(response) {
                if (generation !== panel.packageImportGeneration)
                    return
                panel.packageImportBusy = false
                panel.packageImportPreview = response || null
                panel.packageImportOverwrite = false
                panel.packageImportNotice = response && response.alreadyInstalled
                    ? qsTr("Este tema já está no catálogo. Importe como cópia ou confirme a substituição.")
                    : response && response.hasPreservedData
                        ? qsTr("Há dados preservados deste tema. Confirme a substituição para restaurar o pacote; o tema ativo não será alterado.")
                        : qsTr("Pacote validado. Confirme para instalar; o tema ativo não será alterado.")
                panel.packageImportNoticeIsError = false
            },
            function(message) {
                if (generation !== panel.packageImportGeneration)
                    return
                panel.packageImportBusy = false
                panel.packageImportPreview = null
                panel.packageImportNotice = String(message || qsTr("Não foi possível examinar o pacote."))
                panel.packageImportNoticeIsError = true
            })
        if (dispatched === false)
            panel.packageImportBusy = false
    }

    function applyPackageImport(asCopy) {
        if (panel.packageImportBusy || !panel.packageImportPreview || panel.packageImportSource.trim() === "")
            return
        if ((panel.packageImportPreview.alreadyInstalled
                || panel.packageImportPreview.hasPreservedData) && !panel.packageImportOverwrite && !asCopy)
            return
        const generation = ++panel.packageImportGeneration
        panel.packageImportBusy = true
        panel.packageImportNotice = ""
        panel.packageImportNoticeIsError = false
        const dispatched = panel.requestAction("theme.import.package.apply", {
            source: panel.packageImportSource.trim(),
            overwrite: !asCopy && panel.packageImportOverwrite,
            asCopy: asCopy === true
        }, function(response) {
            if (generation !== panel.packageImportGeneration)
                return
            panel.packageImportBusy = false
            panel.packageImportPreview = null
            panel.packageImportedThemeId = String(response && response.themeId || "")
            panel.refreshThemeList()
            panel.packageImportNotice = asCopy ? qsTr("Cópia adicionada ao catálogo.") : qsTr("Tema adicionado ao catálogo.")
            panel.packageImportNoticeIsError = false
        }, function(message) {
            if (generation !== panel.packageImportGeneration)
                return
            panel.packageImportBusy = false
            panel.packageImportNotice = String(message || qsTr("Não foi possível importar o pacote."))
            panel.packageImportNoticeIsError = true
        })
        if (dispatched === false)
            panel.packageImportBusy = false
    }

    function resetRetrofeImport() {
        // Fechar revoga o pedido em voo: a resposta que chegar depois daqui não tem
        // mais superfície a que pertencer.
        panel.retrofeImportGeneration += 1
        panel.retrofeImportSource = ""
        panel.retrofeImportLayouts = []
        panel.retrofeImportLayoutIndex = -1
        panel.retrofeImportSceneId = ""
        panel.retrofeImportName = ""
        panel.retrofeImportAuthor = ""
        panel.retrofeImportLicense = ""
        panel.retrofeImportOverwrite = false
        panel.retrofeImportBusy = false
        panel.retrofeImportNotice = ""
        panel.retrofeImportNoticeIsError = false
    }

    function inspectRetrofeImport() {
        const source = panel.retrofeImportSource.trim()
        if (source === "")
            return
        const ocupadoAntes = panel.retrofeImportBusy
        const geracao = panel.retrofeImportGeneration + 1
        panel.retrofeImportGeneration = geracao
        panel.retrofeImportBusy = true
        panel.retrofeImportNotice = ""
        panel.retrofeImportNoticeIsError = false
        const despachado = panel.requestAction("theme.import.retrofe.inspect", {source: source},
            function(response) {
                if (geracao !== panel.retrofeImportGeneration)
                    return
                panel.retrofeImportBusy = false
                panel.retrofeImportLayouts = response && response.layouts
                    ? response.layouts : []
                panel.retrofeImportLayoutIndex = panel.retrofeImportLayouts.length > 0 ? 0 : -1
                panel.retrofeImportNotice = panel.retrofeImportLayouts.length > 0
                    ? qsTr("Escolha um layout e confirme os créditos antes de publicar a cena.")
                    : qsTr("Nenhum layout RetroFE importável foi encontrado.")
                panel.retrofeImportNoticeIsError = panel.retrofeImportLayouts.length === 0
            },
            function(message) {
                if (geracao !== panel.retrofeImportGeneration)
                    return
                panel.retrofeImportBusy = false
                panel.retrofeImportLayouts = []
                panel.retrofeImportLayoutIndex = -1
                panel.retrofeImportNotice = String(message || qsTr("Não foi possível examinar a cena RetroFE."))
                panel.retrofeImportNoticeIsError = true
            })
        // O `requestAction` de `Main.qml` recusa payload idêntico já em voo (via
        // `actionIsPending`) sem disparar nenhuma
        // callback. A recusa é um não-acontecimento: ela devolve a superfície ao que
        // ela era antes do clique, e só `ocupadoAntes` diz a verdade sobre isso.
        //   - pedido ainda corrente (`ocupadoAntes` verdadeiro): baixá-la aqui deixaria
        //     "Importando…" sumido e "Publicar cena" habilitado sobre um importador que
        //     ainda vai responder; o rollback de geração é o que faz a resposta dele
        //     chegar a uma superfície que ainda é dele.
        //   - pedido revogado pelo fechamento: o `onClosed` já baixou a bandeira, então
        //     `ocupadoAntes` é falso e nada rearma — manter a bandeira armada seria o
        //     diálogo preso para sempre, porque a resposta revogada não a abaixa mais.
        if (!despachado) {
            panel.retrofeImportGeneration = geracao - 1
            panel.retrofeImportBusy = ocupadoAntes
        }
    }

    function applyRetrofeImport() {
        if (panel.retrofeImportLayoutIndex < 0
                || panel.retrofeImportSceneId.trim() === ""
                || panel.retrofeImportName.trim() === ""
                || panel.retrofeImportAuthor.trim() === ""
                || panel.retrofeImportLicense.trim() === "")
            return
        const selected = panel.retrofeImportLayouts[panel.retrofeImportLayoutIndex]
        const layout = selected && selected.id ? String(selected.id) : ""
        if (layout === "")
            return
        const ocupadoAntes = panel.retrofeImportBusy
        panel.retrofeImportBusy = true
        panel.retrofeImportNotice = ""
        panel.retrofeImportNoticeIsError = false
        const geracao = panel.retrofeImportGeneration + 1
        panel.retrofeImportGeneration = geracao
        const despachado = panel.requestAction("theme.import.retrofe.apply", {
            source: panel.retrofeImportSource.trim(),
            layout: layout,
            sceneId: panel.retrofeImportSceneId.trim(),
            name: panel.retrofeImportName.trim(),
            author: panel.retrofeImportAuthor.trim(),
            license: panel.retrofeImportLicense.trim(),
            overwrite: panel.retrofeImportOverwrite
        }, function(_response) {
            if (geracao !== panel.retrofeImportGeneration)
                return
            panel.retrofeImportBusy = false
            panel.retrofeImportNotice = qsTr("Cena RetroFE publicada com assets validados; ela ainda não foi ativada.")
            panel.retrofeImportNoticeIsError = false
            panel.refreshThemeList()
        }, function(message) {
            if (geracao !== panel.retrofeImportGeneration)
                return
            panel.retrofeImportBusy = false
            panel.retrofeImportNotice = String(message || qsTr("Não foi possível importar a cena RetroFE."))
            panel.retrofeImportNoticeIsError = true
        })
        // ver `inspectRetrofeImport`: payload idêntico já em voo devolve `false` sem
        // callback, e a recusa tem de devolver a bandeira ao que ela era antes do
        // clique — a mesma regra nos dois despachantes, para o "Importando…" significar
        // a mesma coisa nas duas rotas.
        if (!despachado) {
            panel.retrofeImportGeneration = geracao - 1
            panel.retrofeImportBusy = ocupadoAntes
        }
    }

    /// O corpo do diálogo é rolável e as ações ficam no rodapé: antes de revelar
    /// um item é preciso saber se ele pertence ao diálogo aberto.
    function itemInRetrofeImportDialog(item) {
        let current = item
        while (current) {
            if (current === retrofeImportScroll || current === retrofeImportFooter)
                return true
            current = current.parent
        }
        return false
    }

    function revealRetrofeImportItem(item) {
        if (!panel.itemInRetrofeImportDialog(item))
            return
        const scroll = retrofeImportScroll.contentItem
        if (!scroll || !scroll.contentItem || !item.height)
            return
        const point = item.mapToItem(scroll.contentItem, 0, 0)
        if (point.y < 0 || point.y > scroll.contentHeight)
            return
        const top = point.y - 12
        const bottom = point.y + item.height + 12
        if (top < scroll.contentY)
            scroll.contentY = Math.max(0, top)
        else if (bottom > scroll.contentY + scroll.height)
            scroll.contentY = Math.min(
                Math.max(0, scroll.contentHeight - scroll.height),
                bottom - scroll.height
            )
    }

    function itemInEsdeImportDialog(item) {
        let current = item
        while (current) {
            if (current === esdeImportScroll || current === esdeImportFooter)
                return true
            current = current.parent
        }
        return false
    }

    function revealEsdeImportItem(item) {
        if (!panel.itemInEsdeImportDialog(item))
            return
        const scroll = esdeImportScroll.contentItem
        if (!scroll || !scroll.contentItem || !item.height)
            return
        const point = item.mapToItem(scroll.contentItem, 0, 0)
        if (point.y < 0 || point.y > scroll.contentHeight)
            return
        const top = point.y - 12
        const bottom = point.y + item.height + 12
        if (top < scroll.contentY)
            scroll.contentY = Math.max(0, top)
        else if (bottom > scroll.contentY + scroll.height)
            scroll.contentY = Math.min(
                Math.max(0, scroll.contentHeight - scroll.height),
                bottom - scroll.height
            )
    }

    function _mergeTokens(category, values) {
        var copy = JSON.parse(JSON.stringify(panel.editorTokens))
        if (!copy[category]) copy[category] = {}
        for (var k in values)
            copy[category][k] = values[k]
        return copy
    }

    function nativeLayoutValue(field, fallback) {
        let current = ((panel.editorDeclared.sceneLayouts || ({})).layouts || ({}))[panel.bindingLayoutName]
        const parts = field.split(".")
        for (let i = 0; i < parts.length; ++i) {
            if (!current || current[parts[i]] === undefined) return fallback
            current = current[parts[i]]
        }
        return current
    }

    function setNativeLayoutField(field, value) {
        panel.requestEditorMutation("theme.editor.set-layout", {sessionId: panel.editorSessionId, layoutId: panel.bindingLayoutName, field: field, value: value})
    }

    function _syncAssetRecipeSelection() {
        const recipes = (panel.editorDeclared.assetRecipes || ({})).recipes || ({})
        const recipeNames = Object.keys(recipes)
        if (recipeNames.indexOf(panel.assetRecipeSelection) < 0)
            panel.assetRecipeSelection = recipeNames.length ? recipeNames[0] : ""
        const nodes = recipes[panel.assetRecipeSelection]
            ? (recipes[panel.assetRecipeSelection].nodes || []) : []
        panel.assetRecipeNodeIndex = nodes.length
            ? Math.max(0, Math.min(panel.assetRecipeNodeIndex, nodes.length - 1)) : 0
        const fields = nodes.length
            ? (((panel.editorAssetRecipeSchema.nodes || ({}))[nodes[panel.assetRecipeNodeIndex].type]
                || ({})).fields || ({})) : ({})
        const fieldNames = Object.keys(fields)
        if (fieldNames.indexOf(panel.assetRecipeFieldSelection) < 0)
            panel.assetRecipeFieldSelection = fieldNames.length ? fieldNames[0] : ""
        if (panel.assetRecipeBreakpointIndex >= panel.assetRecipeBreakpoints.length)
            panel.assetRecipeBreakpointIndex = panel.assetRecipeBreakpoints.length - 1
        if (panel.assetRecipeBreakpointIndex < 0)
            panel.assetRecipeBreakpointIndex = -1
    }

    function selectAssetRecipeBreakpoint(index) {
        panel.assetRecipeBreakpointIndex = index
        const entry = index >= 0 && index < panel.assetRecipeBreakpoints.length
            ? panel.assetRecipeBreakpoints[index] : null
        panel.assetRecipeBreakpointId = entry ? String(entry.id || "") : ""
        panel.assetRecipeBreakpointRecipe = entry
            ? String(entry.recipe || "") : Object.keys(panel.assetRecipeRecipes)[0] || ""
        panel.assetRecipeBreakpointPriority = entry ? String(entry.priority) : "10"
        panel.assetRecipeBreakpointMinWidth = entry && entry.minWidth !== undefined
            ? String(entry.minWidth) : ""
        panel.assetRecipeBreakpointMaxWidth = entry && entry.maxWidth !== undefined
            ? String(entry.maxWidth) : ""
        panel.assetRecipeBreakpointMinHeight = entry && entry.minHeight !== undefined
            ? String(entry.minHeight) : ""
        panel.assetRecipeBreakpointMaxHeight = entry && entry.maxHeight !== undefined
            ? String(entry.maxHeight) : ""
    }

    function saveAssetRecipeBreakpoint() {
        const id = panel.assetRecipeBreakpointId.trim()
        const recipe = panel.assetRecipeBreakpointRecipe
        const priorityText = panel.assetRecipeBreakpointPriority.trim()
        if (!/^[a-z][a-zA-Z0-9]{0,63}$/.test(id)) {
            panel.authoringNotice = qsTr("Use um ID iniciado por letra, sem espaços.")
            panel.authoringRevision += 1
            return
        }
        if (!panel.assetRecipeRecipes[recipe]) {
            panel.authoringNotice = qsTr("Escolha uma variante existente para o breakpoint.")
            panel.authoringRevision += 1
            return
        }
        if (!/^-?\d+$/.test(priorityText)) {
            panel.authoringNotice = qsTr("A prioridade precisa ser um número inteiro.")
            panel.authoringRevision += 1
            return
        }
        const priority = Number(priorityText)
        if (!Number.isSafeInteger(priority) || priority < -1000 || priority > 1000) {
            panel.authoringNotice = qsTr("A prioridade aceita valores entre -1000 e 1000.")
            panel.authoringRevision += 1
            return
        }
        const fields = [
            ["minWidth", panel.assetRecipeBreakpointMinWidth],
            ["maxWidth", panel.assetRecipeBreakpointMaxWidth],
            ["minHeight", panel.assetRecipeBreakpointMinHeight],
            ["maxHeight", panel.assetRecipeBreakpointMaxHeight]
        ]
        const bounds = {}
        for (let i = 0; i < fields.length; ++i) {
            const raw = String(fields[i][1]).trim()
            if (!raw)
                continue
            if (!/^\d+$/.test(raw)) {
                panel.authoringNotice = qsTr("Os limites de resolução precisam ser inteiros.")
                panel.authoringRevision += 1
                return
            }
            const value = Number(raw)
            if (!Number.isSafeInteger(value) || value < 1 || value > 8192) {
                panel.authoringNotice = qsTr("A resolução aceita valores entre 1 e 8192 pixels.")
                panel.authoringRevision += 1
                return
            }
            bounds[fields[i][0]] = value
        }
        if (Object.keys(bounds).length === 0
                || (bounds.minWidth !== undefined && bounds.maxWidth !== undefined
                    && bounds.minWidth > bounds.maxWidth)
                || (bounds.minHeight !== undefined && bounds.maxHeight !== undefined
                    && bounds.minHeight > bounds.maxHeight)) {
            panel.authoringNotice = qsTr("Informe ao menos um limite e confira mínimo/máximo.")
            panel.authoringRevision += 1
            return
        }
        const payload = {breakpointId: id, recipe: recipe, priority: priority}
        for (const key in bounds)
            payload[key] = bounds[key]
        panel.editAssetRecipe("set-breakpoint", payload)
    }

    function requestAssetRecipeProfilePreview(enabled) {
        if (!panel.editorSessionId)
            return
        const payload = {sessionId: panel.editorSessionId}
        if (enabled) {
            const widthText = panel.assetRecipePreviewWidth.trim()
            const heightText = panel.assetRecipePreviewHeight.trim()
            if (!/^\d+$/.test(widthText) || !/^\d+$/.test(heightText)) {
                panel.authoringNotice = qsTr("Informe largura e altura inteiras para o preview.")
                panel.authoringRevision += 1
                return
            }
            const width = Number(widthText)
            const height = Number(heightText)
            if (width < 1 || width > 8192 || height < 1 || height > 8192) {
                panel.authoringNotice = qsTr("A resolução aceita valores entre 1 e 8192 pixels.")
                panel.authoringRevision += 1
                return
            }
            payload.performanceTier = panel.assetRecipePreviewTier
            payload.viewportWidth = width
            payload.viewportHeight = height
        }
        panel.assetRecipeProfilePreviewActive = enabled
        const requestGeneration = ++panel.editorPreviewRequestGeneration
        const editorGeneration = panel.editorMutationGeneration
        const sessionId = panel.editorSessionId
        let settled = false
        function fail(message) {
            if (settled)
                return
            settled = true
            if (requestGeneration !== panel.editorPreviewRequestGeneration
                    || editorGeneration !== panel.editorMutationGeneration
                    || sessionId !== panel.editorSessionId)
                return
            panel.assetRecipeProfilePreviewActive = false
            panel.authoringNotice = String(message)
            panel.authoringRevision += 1
        }
        const dispatched = panel.requestAction("theme.editor.preview", payload, function(result) {
            if (settled)
                return
            settled = true
            if (requestGeneration !== panel.editorPreviewRequestGeneration
                    || editorGeneration !== panel.editorMutationGeneration
                    || sessionId !== panel.editorSessionId)
                return
            panel._applyEditorResult(result || ({}))
            panel.authoringNotice = ""
        }, fail)
        if (dispatched === false && !settled)
            fail(qsTr("O preview já está em andamento; tente novamente."))
    }

    function _applyEditorResult(r) {
        panel.editorPreviewRequestGeneration += 1
        if (r.preview) {
            panel.editorPreviewObject = r.preview
            panel.editorTokens = r.preview.resolved || {}
        }
        if (r.manifest)
            panel.editorManifest = r.manifest
        if (r.declared)
            panel.editorDeclared = r.declared
        if (r.effectSchema)
            panel.editorEffectSchema = r.effectSchema
        if (r.motionSchema)
            panel.editorMotionSchema = r.motionSchema
        if (r.assetRecipeSchema)
            panel.editorAssetRecipeSchema = r.assetRecipeSchema
        if (r.bindingSchema)
            panel.editorBindingSchema = r.bindingSchema
        panel._syncAssetRecipeSelection()
        panel.authoringNotice = ""
        if (r.history) {
            panel.editorHistory = r.history
            panel.editorDirty = r.history.dirty === true
        }
    }

    function requestEditorMutation(actionId, payload, onSuccess, onFailure) {
        const body = JSON.parse(JSON.stringify(payload || ({})))
        const queue = panel.editorMutationQueue.slice()
        queue.push({
            actionId: actionId,
            payload: body,
            sessionId: String(body.sessionId || ""),
            allowClosedSession: actionId === "theme.editor.cancel",
            generation: panel.editorMutationGeneration,
            onSuccess: onSuccess || panel._applyEditorResult,
            onFailure: onFailure || function(message) {
                panel.authoringNotice = String(message)
                panel.authoringRevision += 1
            }
        })
        panel.editorMutationQueue = queue
        panel._dispatchEditorMutation()
        return true
    }

    function _dispatchEditorMutation() {
        if (panel.editorMutationInFlight || panel.editorMutationQueue.length === 0)
            return
        const queue = panel.editorMutationQueue.slice()
        const entry = queue.shift()
        panel.editorMutationQueue = queue
        panel.editorMutationInFlight = true
        panel.editorDraftMutationInFlight = entry.allowClosedSession !== true
        let settled = false

        function settle(ok, result) {
            if (settled)
                return
            settled = true
            panel.editorMutationInFlight = false
            panel.editorDraftMutationInFlight = false
            const current = entry.generation === panel.editorMutationGeneration
                && (entry.allowClosedSession || !entry.sessionId
                    || entry.sessionId === panel.editorSessionId)
            if (current) {
                if (ok)
                    entry.onSuccess(result || ({}))
                else
                    entry.onFailure(result)
            }
            Qt.callLater(panel._dispatchEditorMutation)
        }

        const dispatched = panel.requestAction(entry.actionId, entry.payload,
            function(result) { settle(true, result) },
            function(message) { settle(false, message) })
        // Main.qml calls errorCallback synchronously when a contract is unavailable.
        // A false return without that callback means an identical external request is
        // already in flight; release this queue entry visibly instead of stranding it.
        if (dispatched === false && !settled)
            settle(false, qsTr("A mesma alteração já está em andamento; tente novamente."))
    }

    function editorUndo() {
        panel.requestEditorMutation("theme.editor.undo", {sessionId: panel.editorSessionId},
            panel._applyEditorResult)
    }

    function editorRedo() {
        panel.requestEditorMutation("theme.editor.redo", {sessionId: panel.editorSessionId},
            panel._applyEditorResult)
    }

    function setMediaRecipe(field, value) {
        panel.requestEditorMutation("theme.editor.set-media-recipe", {
            sessionId: panel.editorSessionId,
            role: panel.mediaRecipeRole,
            field: field,
            value: value
        }, panel._applyEditorResult)
    }

    function chooseRetroarchBezelAsset() {
        if (panel.editorReadOnly || !panel.editorSessionId)
            return
        bezelAssetDialog.open()
    }

    function importRetroarchBezelAsset(source) {
        if (!source || panel.editorReadOnly || !panel.editorSessionId)
            return
        panel.requestEditorMutation("theme.editor.set-bezel", {
            sessionId: panel.editorSessionId,
            source: source
        }, function(response) {
            panel._applyEditorResult(response)
            panel.authoringNotice = qsTr("Bezel PNG validado no rascunho. Salve o tema para disponibilizá-lo na Jornada.")
            panel.authoringRevision += 1
        }, function(message) {
            panel.authoringNotice = String(message || qsTr("Não foi possível validar o bezel PNG."))
            panel.authoringRevision += 1
        })
    }

    function editAssetRecipe(op, extra) {
        if (panel.editorReadOnly || !panel.editorSessionId)
            return
        var body = {sessionId: panel.editorSessionId, op: op}
        for (var k in extra)
            body[k] = extra[k]
        panel.requestEditorMutation("theme.editor.edit-asset-recipe", body, function(response) {
            panel._applyEditorResult(response)
            if (op === "create-recipe")
                panel.assetRecipeSelection = extra.name
            else if (op === "add")
                panel.assetRecipeNodeIndex = Number(extra.index)
            panel._syncAssetRecipeSelection()
            panel.authoringNotice = ""
            if (op === "set-breakpoint") {
                for (var i = 0; i < panel.assetRecipeBreakpoints.length; ++i) {
                    if (panel.assetRecipeBreakpoints[i].id === extra.breakpointId) {
                        panel.selectAssetRecipeBreakpoint(i)
                        break
                    }
                }
            } else if (op === "remove-breakpoint") {
                panel.selectAssetRecipeBreakpoint(-1)
            }
            if (panel.assetRecipeProfilePreviewActive)
                panel.requestAssetRecipeProfilePreview(true)
        }, function(message) {
            panel.authoringNotice = String(message)
            panel.authoringRevision += 1
        })
    }

    function editSelectedAssetRecipeField(field, value) {
        if (!panel.assetRecipeCurrentNode)
            return
        panel.editAssetRecipe("set", {
            recipe: panel.assetRecipeSelection,
            index: panel.assetRecipeNodeIndex,
            field: field,
            value: value
        })
    }

    function openAssetRecipeColor(field, value) {
        const dialog = colorPickerComponent.createObject(panel, {
            objectName: "assetRecipeColorDialog",
            initialColor: panel.effectColorHex(value),
            backgroundColor: panel.backgroundColor,
            surfaceColor: panel.surfaceColor,
            raisedColor: panel.raisedColor,
            borderColor: panel.borderColor,
            textColor: panel.textColor,
            mutedColor: panel.mutedColor,
            cyanColor: panel.cyanColor,
            cyanDarkColor: panel.cyanDarkColor,
            visualScale: panel.visualScale
        })
        if (!dialog) {
            panel.authoringNotice = qsTr("Não foi possível abrir o seletor de cor.")
            panel.authoringRevision += 1
            return
        }
        panel.effectColorDialogControl = dialog
        dialog.colorPicked.connect(function(color) {
            panel.editSelectedAssetRecipeField(field, panel.effectColorHex(color))
        })
        dialog.closed.connect(function() {
            if (panel.effectColorDialogControl === dialog)
                panel.effectColorDialogControl = null
        })
        dialog.open()
    }

    function assetRecipeNodeLabel(node, index) {
        return qsTr("%1 · node %2").arg(String(node.type)).arg(index + 1)
    }

    function editEffect(op, extra) {
        if (panel.editorReadOnly || !panel.editorSessionId)
            return
        var body = {sessionId: panel.editorSessionId, stack: panel.effectStackName, op: op}
        for (var k in extra)
            body[k] = extra[k]
        panel.requestEditorMutation("theme.editor.edit-effect", body, panel._applyEditorResult,
            function(message) { panel.authoringNotice = String(message); panel.authoringRevision += 1 })
    }

    function effectParameterSpec(effectType, parameter) {
        const entry = panel.editorEffectSchema[effectType] || ({})
        const specified = (entry.parameters || ({}))[parameter]
        if (specified)
            return specified
        return parameter === "color"
            ? {kind: "color", default: "#000000"}
            : {kind: "number", minimum: -1000000, maximum: 1000000, step: 1, decimals: 2}
    }

    function effectFallbackOptions(effectType) {
        const entry = panel.editorEffectSchema[effectType] || ({})
        return Array.isArray(entry.fallbacks) && entry.fallbacks.length
            ? entry.fallbacks : ["omit", "minimal"]
    }

    function motionKeyframeSpec(field) {
        const keyframes = panel.editorMotionSchema.keyframes || ({})
        return keyframes[field] || {minimum: -256, maximum: 256, step: 1, decimals: 2}
    }

    function rejectEditorNumber(field, minimum, maximum) {
        panel.authoringNotice = qsTr("%1 precisa ficar entre %2 e %3.")
            .arg(field).arg(minimum).arg(maximum)
        panel.authoringRevision += 1
    }

    function effectColorHex(value) {
        const raw = String(value || "").toLowerCase()
        const hex = raw.startsWith("#") ? raw.slice(1) : raw
        if (/^[0-9a-f]{8}$/.test(hex))
            return "#" + hex.slice(-6)
        if (/^[0-9a-f]{6}$/.test(hex))
            return "#" + hex
        return "#000000"
    }

    /// Rótulo legível do campo de keyframe. O identificador técnico continua no
    /// objectName e no documento; o usuário lê o que o campo faz.
    function motionFieldLabel(field) {
        const labels = {
            "opacity": qsTr("Opacidade"),
            "scale": qsTr("Escala"),
            "translateX": qsTr("Deslocar X"),
            "translateY": qsTr("Deslocar Y")
        }
        return labels[field] || field
    }

    /// Rola o painel de edição até a seção pedida, sem passar do fim do conteúdo.
    function scrollEditTo(target) {
        const flick = tokenScroll.contentItem
        if (!target || !flick)
            return
        const top = target.mapToItem(flick.contentItem, 0, 0).y - 8
        const limit = Math.max(0, flick.contentHeight - flick.height)
        flick.contentY = Math.max(0, Math.min(top, limit))
    }

    /// Rótulo legível do parâmetro de efeito; o identificador segue no documento.
    function effectParamLabel(param) {
        const labels = {
            "blur": qsTr("Desfoque"),
            "radius": qsTr("Raio"),
            "strength": qsTr("Intensidade"),
            "color": qsTr("Cor"),
            "opacity": qsTr("Opacidade"),
            "offsetX": qsTr("Deslocamento X"),
            "offsetY": qsTr("Deslocamento Y"),
            "spread": qsTr("Espalhamento"),
            "width": qsTr("Largura")
        }
        return labels[param] || param
    }

    function formatEffectNumber(value, locale, decimals) {
        let formatted = Number(value).toLocaleString(locale, "f", decimals)
        const sample = Number(1.1).toLocaleString(locale, "f", 1)
        const separator = sample.charAt(1)
        if (separator && formatted.indexOf(separator) >= 0) {
            while (formatted.endsWith("0"))
                formatted = formatted.slice(0, -1)
            if (formatted.endsWith(separator))
                formatted = formatted.slice(0, -1)
        }
        return formatted
    }

    function openEffectColor(index, parameter, value) {
        panel.effectColorIndex = index
        panel.effectColorParameter = parameter
        const dialog = colorPickerComponent.createObject(panel, {
            objectName: "effectColorDialog",
            initialColor: panel.effectColorHex(value),
            backgroundColor: panel.backgroundColor,
            surfaceColor: panel.surfaceColor,
            raisedColor: panel.raisedColor,
            borderColor: panel.borderColor,
            textColor: panel.textColor,
            mutedColor: panel.mutedColor,
            cyanColor: panel.cyanColor,
            cyanDarkColor: panel.cyanDarkColor,
            visualScale: panel.visualScale
        })
        if (!dialog) {
            panel.authoringNotice = qsTr("Não foi possível abrir o seletor de cor.")
            panel.authoringRevision += 1
            return
        }
        panel.effectColorDialogControl = dialog
        dialog.colorPicked.connect(panel.acceptEffectColor)
        dialog.closed.connect(function() {
            if (panel.effectColorDialogControl === dialog)
                panel.effectColorDialogControl = null
        })
        dialog.open()
    }

    function acceptEffectColor(value) {
        if (panel.effectColorIndex < 0 || panel.effectColorParameter === "")
            return
        panel.editEffect("set", {
            index: panel.effectColorIndex,
            param: panel.effectColorParameter,
            value: panel.effectColorHex(value)
        })
    }

    function editMotion(op, timeline, extra) {
        if (panel.editorReadOnly || !panel.editorSessionId)
            return
        var body = {sessionId: panel.editorSessionId, op: op, timeline: timeline}
        for (var k in extra)
            body[k] = extra[k]
        panel.requestEditorMutation("theme.editor.edit-motion", body, panel._applyEditorResult,
            function(message) { panel.authoringNotice = String(message); panel.authoringRevision += 1 })
    }

    function keyframeText(stateName, key) {
        var st = ((editorDeclared.sceneMotion || {}).states || {})[stateName] || {}
        var d = {opacity: 1, scale: 1, translateX: 0, translateY: 0}
        return String(st[key] !== undefined ? st[key] : d[key])
    }

    function repeatText(timelineName) {
        var tl = (((editorDeclared.sceneMotion || {}).timelines || {})[timelineName] || {})
        return String(tl.repeat || 0)
    }

    function editBinding(binding, fallback) {
        if (panel.editorReadOnly || !panel.editorSessionId || panel.bindingLayoutName === ""
                || panel.bindingPropName === "")
            return
        var body = {
            sessionId: panel.editorSessionId,
            layoutId: panel.bindingLayoutName,
            prop: panel.bindingPropName,
            fallback: fallback
        }
        if (binding !== null)
            body.binding = binding
        panel.requestEditorMutation("theme.editor.edit-binding", body, panel._applyEditorResult,
            function(message) { panel.authoringNotice = String(message); panel.authoringRevision += 1 })
    }

    function setMetadata(field, value) {
        if (panel.editorReadOnly || !panel.editorSessionId)
            return
        // Perder o foco sem mudar o texto não é edição: não suja nem empilha histórico.
        if (String(panel.editorManifest[field] || "") === String(value))
            return
        panel.requestEditorMutation("theme.editor.set-metadata", {
            "sessionId": panel.editorSessionId,
            "field": field,
            "value": value
        }, function(response) {
            // O histórico vem do documento canônico; sem consumi-lo, Desfazer
            // ficava inerte depois de editar nome, autor ou licença.
            panel._applyEditorResult(response)
            if (!response.history)
                panel.editorDirty = true
        })
    }

    /// Saída única do editor. Devolve true quando fechou; false quando ficou
    /// aguardando a escolha entre Salvar, Descartar e Continuar editando.
    function requestCloseEditor() {
        if (!panel.editorHasUnsavedDraft) {
            panel._closeEditor()
            return true
        }
        panel.editorCloseNotice = ""
        draftExitDialog.open()
        return false
    }

    function saveDraftAndClose() {
        if (panel.editorCloseSaving || !panel.editorSessionId)
            return
        panel.editorCloseSaving = true
        panel.editorCloseNotice = ""
        // Entra na mesma fila das edições: o save só parte depois dos pedidos em voo.
        panel.requestEditorMutation("theme.editor.save",
            {sessionId: panel.editorSessionId, overwrite: true},
            function(r) {
                panel.editorCloseSaving = false
                panel._applyEditorResult(r)
                panel.editorDirty = false
                // Encerrar a sessão antes de fechar o diálogo: quem observa a saída
                // distingue assim "fechou" de "continuou editando".
                panel._closeEditor()
                draftExitDialog.close()
                panel.refreshThemeList()
            }, function(message) {
                panel.editorCloseSaving = false
                panel.editorCloseNotice = qsTr("Não foi possível salvar: %1 O rascunho continua aberto.")
                    .arg(String(message))
            })
    }

    function discardDraftAndClose() {
        panel._closeEditor()
        draftExitDialog.close()
    }

    function _openEditor(sessionId, manifest, preview, declared, effectSchema, motionSchema,
                         assetRecipeSchema, readOnly, bindingSchema) {
        panel.editorLoadGeneration += 1
        panel.editorMutationGeneration += 1
        // O cancelamento de uma sessão descartada ainda pode estar na fila atrás de
        // um pedido em voo; abrir outro tema não pode fazê-lo sumir.
        panel.editorMutationQueue = panel.editorMutationQueue.filter(function(entry) {
            return entry.allowClosedSession === true
        })
        panel.editorSessionId = sessionId
        panel.editorDeclared = declared || ({effects: ({}), sceneMotion: null})
        panel.editorEffectSchema = effectSchema || ({})
        panel.editorMotionSchema = motionSchema || ({})
        panel.editorAssetRecipeSchema = assetRecipeSchema || ({nodeTypes: [], nodes: ({})})
        panel.editorBindingSchema = bindingSchema || ({fields: [], mediaFields: ({})})
        panel.nativeMediaRoleValue = "master:logo"
        panel.authoringNotice = ""
        panel.editorHistory = ({canUndo: false, canRedo: false})
        panel.editorManifest = manifest
        panel.editorPreviewObject = preview
        panel.editorTokens = preview && preview.resolved ? preview.resolved : {}
        panel.assetRecipeSelection = "original"
        panel.assetRecipeNodeIndex = 0
        panel.assetRecipeFieldSelection = ""
        panel.assetRecipeProfilePreviewActive = false
        panel.assetRecipeBreakpointIndex = -1
        panel.assetRecipeBreakpointId = ""
        panel.assetRecipeProfileTier = "cinematic"
        panel.assetRecipePreviewTier = "cinematic"
        panel.assetRecipePreviewWidth = "1280"
        panel.assetRecipePreviewHeight = "720"
        panel._syncAssetRecipeSelection()
        panel.selectAssetRecipeBreakpoint(-1)
        panel.editorDirty = false
        panel.editorCloseSaving = false
        panel.editorCloseNotice = ""
        panel.editorReadOnly = readOnly === true || manifest.readOnly === true
    }

    function _closeEditor() {
        const closingSessionId = panel.editorSessionId
        const cancelSession = closingSessionId !== ""
            && (panel.editorDirty || panel.editorMutationInFlight
                || panel.editorMutationQueue.length > 0)
        panel.editorLoadGeneration += 1
        panel.editorMutationGeneration += 1
        panel.editorPreviewRequestGeneration += 1
        panel.editorMutationQueue = []
        panel.editorSessionId = ""
        panel.assetRecipeProfilePreviewActive = false
        panel.assetRecipeBreakpointIndex = -1
        panel.assetRecipeBreakpointId = ""
        panel.editorManifest = {}
        panel.editorPreviewObject = null
        panel.editorTokens = {}
        panel.editorEffectSchema = ({})
        panel.editorMotionSchema = ({})
        panel.editorAssetRecipeSchema = ({nodeTypes: [], nodes: ({})})
        panel.editorDirty = false
        panel.editorCloseSaving = false
        panel.editorCloseNotice = ""
        panel.editorReadOnly = false
        if (cancelSession)
            panel.requestEditorMutation("theme.editor.cancel",
                {sessionId: closingSessionId}, function() {}, function() {})
    }

    function loadEditor(themeId) {
        const generation = ++panel.editorLoadGeneration
        panel.requestAction("theme.editor.load", {themeId: themeId}, function(r) {
            if (generation !== panel.editorLoadGeneration)
                return
            panel._openEditor(r.sessionId, r.manifest, r.preview, r.declared,
                              r.effectSchema, r.motionSchema, r.assetRecipeSchema,
                              r.readOnly, r.bindingSchema)
        }, function(message) {
            if (generation === panel.editorLoadGeneration)
                panel.notice = String(message)
        })
    }

    function beginApply(themeId) {
        if (!themeId || panel.isActiveTheme(themeId))
            return
        panel.requestAction("theme.apply", {themeId: themeId}, function(r) {
            if (r.alreadyActive === true) {
                panel.applyPlan = null
                return
            }
            panel.applyPlan = {
                "planId": r.planId,
                "confirmToken": r.confirmToken,
                "preview": ((r.scope ? r.scope + "\n" : "") + (r.preview || "")),
                "rollbackGuarantee": r.rollbackGuarantee || "",
                "themeId": themeId
            }
            applyDialog.open()
        })
    }

    function confirmApply() {
        if (!panel.applyPlan)
            return
        panel.requestAction("theme.apply.confirm", {
            "planId": panel.applyPlan.planId,
            "confirmToken": panel.applyPlan.confirmToken
        }, function(_r) {
            panel.applyPlan = null
            applyDialog.close()
            // activeThemeId vem do shell (binding); applied() dispara refresh.
            panel.refreshThemeList()
            panel.applied()
        })
    }

    function beginExport() {
        if (!panel.editorSessionId)
            return
        exportDialog.open()
    }

    function confirmExport() {
        if (!panel.exportPlan)
            return
        panel.requestEditorMutation("theme.editor.export.apply", {
            "planId": panel.exportPlan.planId,
            "confirmToken": panel.exportPlan.confirmToken
        }, function(_r) {
            const destination = panel.exportPlan.destination || ""
            panel.exportPlan = null
            exportPreviewDialog.close()
            panel.exported(destination)
        })
    }

    function duplicateAndEdit(sourceId, sourceName) {
        var base = sourceName || sourceId || qsTr("Tema")
        var name = qsTr("%1 (cópia)").arg(base)
        const generation = ++panel.editorLoadGeneration
        panel.requestAction("theme.editor.create",
            {name: name, extends: sourceId},
            function(r) {
                if (generation !== panel.editorLoadGeneration)
                    return
                panel._openEditor(r.sessionId, r.manifest, r.preview, r.declared,
                                  r.effectSchema, r.motionSchema, r.assetRecipeSchema,
                                  r.readOnly, r.bindingSchema)
            }, function(message) {
                if (generation === panel.editorLoadGeneration)
                    panel.notice = String(message)
            })
    }

    Component.onCompleted: refreshThemeList()

    // =====================================================================
    // THEME LIST (no active session)
    // =====================================================================
    ColumnLayout {
        id: listColumn
        visible: !panel.studioWorkspace && panel.editorSessionId === "" && !panel.journeyMode
        anchors.fill: parent
        spacing: 0

        Item { Layout.minimumHeight: 16 }

        Label {
            id: editorTitle
            text: qsTr("Editor de Temas")
            color: panel.textColor
            font.pixelSize: Math.round(24 * panel.visualScale)
            font.weight: Font.Bold
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.fillWidth: true
            elide: Text.ElideRight
        }

        Item { Layout.minimumHeight: 8 }

        // Qual tema esta EM VIGOR, pelo nome. Sem isto a tela mostrava a lista
        // de temas instalados sem dizer qual deles esta aplicado, e instalar
        // parecia ativar.
        Label {
            objectName: "activeThemeLabel"
            visible: panel.activeThemeName !== "" || panel.activeThemeId !== ""
            text: panel.activeThemeName !== ""
                ? qsTr("Tema ativo: %1").arg(panel.activeThemeName)
                : qsTr("Tema ativo: indisponível no catálogo")
            color: panel.activeThemeName !== "" ? panel.cyanColor : panel.amberColor
            font.pixelSize: Math.round(14 * panel.visualScale)
            font.weight: Font.Medium
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.fillWidth: true
            elide: Text.ElideRight
        }

        Item { Layout.minimumHeight: 8 }

        Label {
            text: qsTr("Crie ou edite temas visuais do SteamZero")
            color: panel.mutedColor
            font.pixelSize: Math.round(14 * panel.visualScale)
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }

        Button {
            objectName: "openExperienceJourneys"
            text: qsTr("Abrir Jornadas")
            Accessible.name: qsTr("Abrir autoria de Jornadas")
            Accessible.description: qsTr("Crie menus conectados, filtros públicos e aparências por etapa")
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.fillWidth: true
            Layout.minimumHeight: panel.minimumInteractiveTarget
            enabled: panel.editorSessionId === ""
            onClicked: panel.journeyMode = true
            background: Rectangle {
                color: parent.hovered ? panel.cyanDarkColor : panel.surfaceColor
                radius: 8
                border.color: parent.activeFocus ? panel.textColor : panel.cyanColor
                border.width: parent.activeFocus ? 2 : 1
            }
            contentItem: Label {
                text: parent.text
                color: panel.textColor
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                font.weight: Font.Medium
            }
        }

        Item { Layout.minimumHeight: 20 }

        Button {
            text: qsTr("Criar Novo Tema")
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.minimumHeight: 48
            Layout.preferredWidth: 260
            Accessible.name: text
            icon.name: "document-save"
            icon.color: "#071019"
            onClicked: createDialog.open()
            background: Rectangle {
                color: panel.cyanColor
                radius: 8
                border.color: parent.activeFocus ? panel.textColor : "transparent"
                border.width: parent.activeFocus ? 2 : 0
            }
            contentItem: Label {
                text: parent.text
                color: "#071019"
                font.weight: Font.Medium
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
            }
        }

        RowLayout {
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.minimumHeight: 48
            spacing: 12

            Button {
                objectName: "themeImportEsdeButton"
                text: qsTr("Importar tema ES-DE")
                Layout.minimumHeight: 48
                Layout.preferredWidth: 220
                Accessible.name: text
                Accessible.description: qsTr("Examina um tema ES-DE e o converte em tema editável")
                onClicked: esdeImportDialog.open()
                background: Rectangle {
                    color: parent.hovered ? panel.cyanColor : panel.surfaceColor
                    radius: 8
                    border.color: parent.activeFocus ? panel.textColor : panel.cyanColor
                    border.width: parent.activeFocus ? 2 : 1
                }
                contentItem: Label {
                    text: parent.text
                    color: parent.hovered ? "#071019" : panel.cyanColor
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    font.weight: Font.Medium
                }
            }

            Label {
                text: qsTr("ES-DE → tema editável, sem aplicar automaticamente")
                color: panel.mutedColor
                font.pixelSize: Math.round(12 * panel.visualScale)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        RowLayout {
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.minimumHeight: 48
            spacing: 12

            Button {
                objectName: "themeImportRetrofeButton"
                text: qsTr("Importar cena RetroFE")
                Layout.minimumHeight: 48
                Layout.preferredWidth: 220
                Accessible.name: text
                Accessible.description: qsTr("Examina um layout RetroFE e publica uma cena com assets validados")
                onClicked: retrofeImportDialog.open()
                background: Rectangle {
                    color: parent.hovered ? panel.cyanColor : panel.surfaceColor
                    radius: 8
                    border.color: parent.activeFocus ? panel.textColor : panel.cyanColor
                    border.width: parent.activeFocus ? 2 : 1
                }
                contentItem: Label {
                    text: parent.text
                    color: parent.hovered ? "#071019" : panel.cyanColor
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    font.weight: Font.Medium
                }
            }

            Label {
                text: qsTr("RetroFE → cena IR, créditos e assets verificados antes de publicar")
                color: panel.mutedColor
                font.pixelSize: Math.round(12 * panel.visualScale)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        RowLayout {
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.minimumHeight: 48
            spacing: 12

            Button {
                objectName: "themeImportPackageButton"
                text: qsTr("Importar tema ZIP")
                Layout.minimumHeight: 48
                Layout.preferredWidth: 220
                Accessible.name: text
                Accessible.description: qsTr("Examina e adiciona um pacote de tema SteamZero ao catálogo")
                onClicked: packageImportDialog.open()
                background: Rectangle {
                    color: parent.hovered ? panel.cyanColor : panel.surfaceColor
                    radius: 8
                    border.color: parent.activeFocus ? panel.textColor : panel.cyanColor
                    border.width: parent.activeFocus ? 2 : 1
                }
                contentItem: Label {
                    text: parent.text
                    color: parent.hovered ? "#071019" : panel.cyanColor
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    font.weight: Font.Medium
                }
            }

            Label {
                text: qsTr("Pacote SteamZero → validação antes de instalar")
                color: panel.mutedColor
                font.pixelSize: Math.round(12 * panel.visualScale)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }

        Item { Layout.minimumHeight: 20 }

        Label {
            text: qsTr("Temas instalados")
            color: panel.textColor
            font.pixelSize: Math.round(16 * panel.visualScale)
            font.weight: Font.Medium
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            Layout.fillWidth: true
        }

        Item { Layout.minimumHeight: 8 }

        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 20
            Layout.rightMargin: 20
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: parent.availableWidth > 0 ? parent.availableWidth : panel.width - 40
                spacing: 8

                Repeater {
                    model: panel.editorThemeList
                    delegate: Rectangle {
                        required property var modelData
                        id: themeCard
                        readonly property bool isBuiltin: modelData.origin === "builtin"
                        readonly property bool isActive: panel.isActiveTheme(modelData.id)
                        // Reserva espaço para badge + Aplicar + Editar/Duplicar
                        // sem dependência circular com o RowLayout interno.
                        implicitHeight: panel.compactLayout ? 96 : 72
                        Layout.minimumHeight: 72
                        radius: 10
                        color: panel.surfaceColor
                        border.color: themeCard.isActive ? panel.cyanColor : panel.borderColor
                        border.width: themeCard.isActive ? 2 : 1
                        Layout.fillWidth: true

                        RowLayout {
                            id: themeCardRow
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 12

                            // Swatch opcional (accent do catálogo quando existir).
                            Rectangle {
                                visible: Boolean(modelData.accent || (modelData.colors && modelData.colors.accent))
                                implicitWidth: 12
                                implicitHeight: 40
                                radius: 4
                                color: modelData.accent
                                    || (modelData.colors && modelData.colors.accent)
                                    || panel.cyanColor
                                Layout.alignment: Qt.AlignVCenter
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 120
                                Layout.alignment: Qt.AlignVCenter
                                spacing: 2
                                Label {
                                    text: panel.themeLabel(modelData)
                                    color: panel.textColor
                                    font.pixelSize: Math.round(15 * panel.visualScale)
                                    font.weight: Font.Medium
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Label {
                                    text: (modelData.author ? modelData.author + " · " : "")
                                        + qsTr("v%1").arg(modelData.version || "0")
                                    color: panel.mutedColor
                                    font.pixelSize: Math.round(12 * panel.visualScale)
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Label {
                                    text: modelData.origin === "builtin"
                                        ? qsTr("Tema nativo") : qsTr("Tema do usuário")
                                    color: panel.cyanColor
                                    font.pixelSize: Math.round(11 * panel.visualScale)
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }

                            // Ações: badge Em uso | Aplicar | Editar/Ver | Duplicar.
                            // Sem fillWidth: o nome/autor elidem na coluna à esquerda.
                            RowLayout {
                                Layout.alignment: Qt.AlignVCenter | Qt.AlignRight
                                Layout.fillWidth: false
                                spacing: 8

                                Label {
                                    visible: themeCard.isActive
                                    text: qsTr("Já está em uso")
                                    color: panel.greenColor
                                    font.pixelSize: Math.round(12 * panel.visualScale)
                                    font.weight: Font.Medium
                                    padding: 6
                                    background: Rectangle {
                                        color: panel.greenColor
                                        opacity: 0.15
                                        radius: 4
                                    }
                                    Accessible.name: qsTr("Tema em uso")
                                }

                                Button {
                                    visible: !themeCard.isActive
                                    objectName: "themeApplyButton_" + modelData.id
                                    text: qsTr("Aplicar")
                                    implicitWidth: 88
                                    implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                                    Accessible.name: qsTr("Aplicar tema %1").arg(panel.themeLabel(modelData))
                                    onClicked: panel.beginApply(modelData.id)
                                    background: Rectangle {
                                        color: parent.hovered ? panel.cyanColor : panel.raisedColor
                                        radius: 6
                                        border.color: parent.activeFocus ? panel.textColor : panel.cyanColor
                                        border.width: parent.activeFocus ? 2 : 1
                                    }
                                    contentItem: Label {
                                        text: parent.text
                                        color: parent.hovered ? "#071019" : panel.cyanColor
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Math.round(13 * panel.visualScale)
                                        font.weight: Font.Medium
                                    }
                                }

                                Button {
                                    objectName: "themeEditButton_" + modelData.id
                                    text: themeCard.isBuiltin
                                        ? qsTr("Ver (somente leitura)")
                                        : qsTr("Editar")
                                    implicitWidth: themeCard.isBuiltin
                                        ? (panel.compactLayout ? 120 : 150)
                                        : 88
                                    implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                                    Accessible.name: text + " " + (panel.themeLabel(modelData))
                                    onClicked: {
                                        panel.loadEditor(modelData.id)
                                    }
                                    background: Rectangle {
                                        color: parent.hovered ? panel.cyanDarkColor : panel.raisedColor
                                        radius: 6
                                        border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
                                        border.width: parent.activeFocus ? 2 : 1
                                    }
                                    contentItem: Label {
                                        text: parent.text
                                        color: panel.cyanColor
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Math.round(12 * panel.visualScale)
                                        elide: Text.ElideRight
                                    }
                                }

                                Button {
                                    visible: themeCard.isBuiltin
                                    text: qsTr("Duplicar e editar")
                                    implicitWidth: panel.compactLayout ? 120 : 140
                                    implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                                    Accessible.name: qsTr("Duplicar e editar %1").arg(panel.themeLabel(modelData))
                                    onClicked: panel.duplicateAndEdit(modelData.id, modelData.name)
                                    background: Rectangle {
                                        color: parent.hovered ? panel.raisedColor : panel.surfaceColor
                                        radius: 6
                                        border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
                                        border.width: parent.activeFocus ? 2 : 1
                                    }
                                    contentItem: Label {
                                        text: parent.text
                                        color: panel.textColor
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.pixelSize: Math.round(12 * panel.visualScale)
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                        }
                    }
                }

                Item { Layout.minimumHeight: 24 }
            }
        }
    }

    TabBar {
        id: studioTabs
        objectName: "studioWorkspaceTabs"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        visible: panel.studioWorkspace
        TabButton {
            objectName: "studioScenesTab"
            text: qsTr("Cenas e projetos")
            Accessible.name: text
            implicitHeight: panel.minimumInteractiveTarget
        }
        TabButton {
            objectName: "studioJourneysTab"
            text: qsTr("Jornadas")
            Accessible.name: text
            implicitHeight: panel.minimumInteractiveTarget
        }
    }

    Label {
        anchors.centerIn: parent
        visible: panel.studioWorkspace && studioTabs.currentIndex === 0 && !panel.studioWorkspaceVisited
        text: qsTr("Conectando ao Studio…")
        color: panel.mutedColor
    }

    property var requestedStageScene: null

    ExperienceJourneyPanel {
        id: journeyPanel
        objectName: "experienceJourneyPanel"
        anchors.fill: parent
        anchors.topMargin: panel.studioWorkspace ? studioTabs.height : 0
        visible: panel.studioWorkspace ? studioTabs.currentIndex === 1
            : panel.editorSessionId === "" && panel.journeyMode
        requestAction: panel.requestAction
        backgroundColor: panel.backgroundColor
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        amberColor: panel.amberColor
        errorColor: panel.redColor
        visualScale: panel.visualScale
        compactLayout: panel.compactLayout
        reducedMotion: panel.reducedMotion
        onCloseRequested: {
            if (panel.studioWorkspace) studioTabs.currentIndex = 0
            else panel.journeyMode = false
        }
        onSceneRequested: function(projectId, sceneId) {
            panel.requestedStageScene = projectId && sceneId ? {projectId, sceneId} : null
            if (panel.studioWorkspace) studioTabs.currentIndex = 0
            else panel.sceneMode = true
        }
    }

    Loader {
        objectName: "studioSceneEditorLoader"
        anchors.fill: parent
        anchors.topMargin: panel.studioWorkspace ? studioTabs.height : 0
        active: panel.studioWorkspaceVisited || (panel.editorSessionId === "" && panel.sceneMode)
        visible: panel.studioWorkspace ? studioTabs.currentIndex === 0
            : panel.editorSessionId === "" && panel.sceneMode
        sourceComponent: Rectangle {
            color: panel.backgroundColor
            StudioSceneEditor {
                anchors.fill: parent
                linkedScene: panel.requestedStageScene
                requestAction: panel.requestAction
                surfaceColor: panel.surfaceColor
                raisedColor: panel.raisedColor
                borderColor: panel.borderColor
                textColor: panel.textColor
                mutedColor: panel.mutedColor
                accentColor: panel.cyanColor
                errorColor: panel.redColor
                warningColor: panel.amberColor
                visualScale: panel.visualScale
                reducedMotion: panel.reducedMotion
                minimumInteractiveTarget: panel.minimumInteractiveTarget
                onCloseRequested: {
                    if (panel.studioWorkspace) studioTabs.currentIndex = 1
                    else panel.sceneMode = false
                }
            }
        }
    }

    ThemedDialog {
        id: esdeImportDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        objectName: "themeImportEsdeDialog"
        modal: true
        closePolicy: Popup.CloseOnEscape
        width: Math.min(panel.width - 24, 640)
        height: Math.min(panel.height - 24, 560)
        x: (panel.width - width) / 2
        y: (panel.height - height) / 2
        title: qsTr("Importar tema ES-DE")
        standardButtons: Dialog.NoButton
        onOpened: importSourceField.forceActiveFocus()
        onClosed: panel.resetEsdeImport()

        /// Up/Down percorrem o diálogo inteiro, exatamente como no modal RetroFE da
        /// fatia anterior. O rodapé não é descendente do corpo rolável, então as duas
        /// pontas chamam o mesmo passo. Andar só dentro do modal e pular o que não
        /// aceita foco: sem isso o D-pad atravessaria para os controles atrás do
        /// diálogo ou empacaria em um botão desabilitado.
        function moveVertical(event, forward) {
            const hostWindow = panel.Window.window
            const active = hostWindow ? hostWindow.activeFocusItem : null
            let next = active
            do {
                next = next ? next.nextItemInFocusChain(forward) : null
            } while (next && next !== active
                     && (!panel.itemInEsdeImportDialog(next) || next.enabled === false))
            if (!next || next === active)
                return
            next.forceActiveFocus(Qt.TabFocusReason)
            Qt.callLater(function() { panel.revealEsdeImportItem(next) })
        }

        contentItem: ScrollView {
            id: esdeImportScroll
            clip: true
            contentWidth: availableWidth
            focus: true
            // Setas verticais navegam o diálogo; as horizontais seguem editando.
            Keys.onUpPressed: function(event) {
                esdeImportDialog.moveVertical(event, false)
            }
            Keys.onDownPressed: function(event) {
                esdeImportDialog.moveVertical(event, true)
            }

            ColumnLayout {
                width: esdeImportScroll.availableWidth
                spacing: 10

                Label {
                    text: qsTr("Examine primeiro. A importação cria um tema editável e não altera o tema ativo.")
                    color: panel.mutedColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                RowLayout {
                    Layout.fillWidth: true
                    TextField {
                        id: importSourceField
                        objectName: "themeImportEsdeSource"
                        text: panel.esdeImportSource
                        placeholderText: qsTr("Pasta do tema ES-DE")
                        Accessible.name: qsTr("Pasta do tema ES-DE")
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        onTextChanged: panel.esdeImportSource = text
                    }
                    Button {
                        objectName: "themeImportEsdeBrowse"
                        text: qsTr("Escolher")
                        Accessible.name: text
                        Layout.minimumHeight: 48
                        onClicked: esdeImportFolderDialog.open()
                    }
                    Button {
                        objectName: "themeImportEsdeInspect"
                        text: qsTr("Examinar")
                        enabled: !panel.esdeImportBusy && panel.esdeImportSource.trim() !== ""
                        Accessible.name: text
                        Accessible.description: enabled
                            ? qsTr("Lê os esquemas sem gravar arquivos")
                            : qsTr("Informe a pasta do tema antes de examinar")
                        Layout.minimumHeight: 48
                        onClicked: panel.inspectEsdeImport()
                    }
                }

                Label {
                    objectName: "themeImportEsdeNotice"
                    text: panel.esdeImportNotice
                    visible: panel.esdeImportNotice !== ""
                    color: panel.esdeImportNoticeIsError ? panel.redColor : panel.greenColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                Label {
                    text: qsTr("Esquemas encontrados")
                    visible: panel.esdeImportSchemes.length > 0
                    color: panel.textColor
                    font.weight: Font.Medium
                }

                ColumnLayout {
                    visible: panel.esdeImportSchemes.length > 0
                    Layout.fillWidth: true
                    spacing: 4

                    Repeater {
                        model: panel.esdeImportSchemes
                        delegate: RowLayout {
                            required property int index
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                                RadioButton {
                                    text: modelData && modelData.scheme
                                        ? String(modelData.scheme) : qsTr("Esquema")
                                    checked: panel.esdeImportSchemeIndex === index
                                    Accessible.name: qsTr("Esquema %1").arg(text)
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    onClicked: panel.esdeImportSchemeIndex = index
                                }
                            Label {
                                text: modelData && modelData.isMonochrome
                                    ? qsTr("monocromático; derivação limitada")
                                    : qsTr("paleta convertível")
                                color: modelData && modelData.isMonochrome
                                    ? panel.amberColor : panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                            }
                        }
                    }
                }

                TextField {
                    id: importNameField
                    objectName: "themeImportEsdeName"
                    text: panel.esdeImportName
                    visible: panel.esdeImportSchemes.length > 0
                    placeholderText: qsTr("Nome do tema importado")
                    Accessible.name: qsTr("Nome do tema importado")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onTextChanged: panel.esdeImportName = text
                }
            }
        }

        footer: RowLayout {
            id: esdeImportFooter
            Layout.fillWidth: true
            Keys.onUpPressed: function(event) {
                esdeImportDialog.moveVertical(event, false)
            }
            Keys.onDownPressed: function(event) {
                esdeImportDialog.moveVertical(event, true)
            }

            Button {
                objectName: "themeImportEsdeCancel"
                text: qsTr("Cancelar")
                Accessible.name: text
                Layout.minimumHeight: 48
                onClicked: esdeImportDialog.close()
            }
            Item { Layout.fillWidth: true }
            Button {
                id: esdeImportApplyButton
                objectName: "themeImportEsdeApply"
                text: panel.esdeImportBusy ? qsTr("Importando…") : qsTr("Importar como editável")
                enabled: !panel.esdeImportBusy
                    && panel.esdeImportSchemeIndex >= 0
                    && panel.esdeImportName.trim() !== ""
                Accessible.name: text
                Accessible.description: enabled
                    ? qsTr("Cria o tema e deixa o tema ativo inalterado")
                    : qsTr("Examine um esquema e informe um nome")
                Layout.minimumHeight: 48
                onClicked: panel.applyEsdeImport()
            }
        }
    }

    ThemedDialog {
        id: retrofeImportDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        objectName: "themeImportRetrofeDialog"
        modal: true
        closePolicy: Popup.CloseOnEscape
        width: Math.min(panel.width - 24, 700)
        height: Math.min(panel.height - 24, 650)
        x: (panel.width - width) / 2
        y: (panel.height - height) / 2
        title: qsTr("Importar ou reproduzir cena RetroFE")
        standardButtons: Dialog.NoButton
        onOpened: retrofeImportSourceField.forceActiveFocus()
        onClosed: panel.resetRetrofeImport()

        /// Up/Down percorrem o diálogo inteiro. O rodapé não é descendente do
        /// corpo rolável, então as duas pontas chamam o mesmo passo. Andar só
        /// dentro do modal e pular o que não aceita foco: sem isso o D-pad
        /// atravessaria para os controles atrás do diálogo ou empacaria em um
        /// botão desabilitado.
        function moveVertical(event, forward) {
            const hostWindow = panel.Window.window
            const active = hostWindow ? hostWindow.activeFocusItem : null
            let next = active
            do {
                next = next ? next.nextItemInFocusChain(forward) : null
            } while (next && next !== active
                     && (!panel.itemInRetrofeImportDialog(next) || next.enabled === false))
            if (!next || next === active)
                return
            next.forceActiveFocus(Qt.TabFocusReason)
            Qt.callLater(function() { panel.revealRetrofeImportItem(next) })
        }

        contentItem: ScrollView {
            id: retrofeImportScroll
            clip: true
            contentWidth: availableWidth
            focus: true
            // Setas verticais navegam o diálogo; as horizontais seguem editando.
            Keys.onUpPressed: function(event) {
                retrofeImportDialog.moveVertical(event, false)
            }
            Keys.onDownPressed: function(event) {
                retrofeImportDialog.moveVertical(event, true)
            }

            ColumnLayout {
                width: retrofeImportScroll.availableWidth
                spacing: 10

                Label {
                    text: qsTr("Examine uma pasta ou XML para importar. Para abrir uma cena salva, informe o ID e escolha Reproduzir.")
                    color: panel.mutedColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                RowLayout {
                    Layout.fillWidth: true
                    TextField {
                        id: retrofeImportSourceField
                        objectName: "themeImportRetrofeSource"
                        text: panel.retrofeImportSource
                        placeholderText: qsTr("Pasta ou layout XML do RetroFE")
                        Accessible.name: qsTr("Pasta ou layout XML do RetroFE")
                        Layout.fillWidth: true
                        Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                        onTextChanged: panel.retrofeImportSource = text
                        /// Enter examina. Num shell operado por controle, os dois
                        /// seletores nativos abaixo são becos: o pad não alcança a
                        /// janela de arquivo do sistema, e sem esta tecla o caminho
                        /// digitado nunca viraria pedido.
                        onAccepted: panel.inspectRetrofeImport()

                        /// Digitar INTERROMPE o vínculo declarativo de cima: o editor
                        /// escreve em `text`, e a partir daí quem muda o ESTADO (o
                        /// `resetRetrofeImport()` do `onClosed`, os dois seletores que
                        /// gravam `panel.localPath(...)`) não alcançaria mais o pixel.
                        /// Campo e botão leriam verdades diferentes — o "Examinar"
                        /// decide por `panel.retrofeImportSource` no `enabled` de
                        /// `themeImportRetrofeInspect`). Este
                        /// `Binding` é o espelho de mão única que sobrevive à edição;
                        /// escrever o valor que já está lá não emite `textChanged`,
                        /// então não há loop com o `onTextChanged` acima.
                        Binding {
                            target: retrofeImportSourceField
                            property: "text"
                            value: panel.retrofeImportSource
                        }
                    }
                    Button {
                        objectName: "themeImportRetrofeBrowseFolder"
                        text: qsTr("Pasta")
                        Accessible.name: text
                        Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                        onClicked: retrofeImportFolderDialog.open()
                    }
                    Button {
                        objectName: "themeImportRetrofeBrowseFile"
                        text: qsTr("XML")
                        Accessible.name: text
                        Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                        onClicked: retrofeImportFileDialog.open()
                    }
                    Button {
                        objectName: "themeImportRetrofeInspect"
                        text: qsTr("Examinar")
                        enabled: !panel.retrofeImportBusy && panel.retrofeImportSource.trim() !== ""
                        Accessible.name: text
                        Accessible.description: enabled
                            ? qsTr("Compila a prévia sem gravar arquivos")
                            : qsTr("Informe a origem antes de examinar")
                        Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                        onClicked: panel.inspectRetrofeImport()
                    }
                }

                Label {
                    objectName: "themeImportRetrofeNotice"
                    text: panel.retrofeImportNotice
                    visible: panel.retrofeImportNotice !== ""
                    color: panel.retrofeImportNoticeIsError ? panel.redColor : panel.greenColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                Label {
                    text: qsTr("Layouts encontrados")
                    visible: panel.retrofeImportLayouts.length > 0
                    color: panel.textColor
                    font.weight: Font.Medium
                }

                ColumnLayout {
                    visible: panel.retrofeImportLayouts.length > 0
                    Layout.fillWidth: true
                    spacing: 4

                    Repeater {
                        model: panel.retrofeImportLayouts
                        delegate: RowLayout {
                            required property int index
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                            RadioButton {
                                text: modelData && modelData.name
                                    ? String(modelData.name) : qsTr("Layout")
                                checked: panel.retrofeImportLayoutIndex === index
                                Accessible.name: qsTr("Layout %1").arg(text)
                                Layout.minimumHeight: panel.minimumInteractiveTarget
                                onClicked: panel.retrofeImportLayoutIndex = index
                            }
                            Label {
                                text: modelData && modelData.report
                                    ? qsTr("%1 elementos · %2 degradados").arg(modelData.report.elements)
                                        .arg(modelData.report.degraded)
                                    : qsTr("relatório indisponível")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                            }
                        }
                    }
                }

                Label {
                    readonly property var selectedLayout: panel.retrofeImportLayoutIndex >= 0
                        ? panel.retrofeImportLayouts[panel.retrofeImportLayoutIndex] : null
                    text: selectedLayout && selectedLayout.assets
                        ? (selectedLayout.assets.ready
                            ? qsTr("Assets prontos: %1").arg(selectedLayout.assets.available.length)
                            : qsTr("Assets ausentes/recusados: %1").arg(
                                selectedLayout.assets.missing.length + selectedLayout.assets.refused.length))
                        : ""
                    visible: text !== ""
                    color: selectedLayout && selectedLayout.assets && selectedLayout.assets.ready
                        ? panel.greenColor : panel.amberColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                GridLayout {
                    id: retrofeSceneFields
                    readonly property bool hasLayouts: panel.retrofeImportLayouts.length > 0
                    columns: 2
                    Layout.fillWidth: true
                    columnSpacing: 10
                    rowSpacing: 8
                    Label { text: qsTr("ID da cena"); color: panel.mutedColor }
                    TextField {
                        id: retrofeImportSceneIdField
                        objectName: "themeImportRetrofeSceneId"
                        text: panel.retrofeImportSceneId
                        placeholderText: qsTr("org.exemplo.retrofe")
                        Accessible.name: qsTr("ID da cena RetroFE")
                        Layout.fillWidth: true
                        onTextChanged: panel.retrofeImportSceneId = text
                    }
                    Label { text: qsTr("Nome"); color: panel.mutedColor; visible: retrofeSceneFields.hasLayouts }
                    TextField {
                        id: retrofeImportNameField
                        visible: retrofeSceneFields.hasLayouts
                        objectName: "themeImportRetrofeName"
                        text: panel.retrofeImportName
                        placeholderText: qsTr("Nome da cena")
                        Accessible.name: qsTr("Nome da cena RetroFE")
                        Layout.fillWidth: true
                        onTextChanged: panel.retrofeImportName = text
                    }
                    Label { text: qsTr("Autor"); color: panel.mutedColor; visible: retrofeSceneFields.hasLayouts }
                    TextField {
                        id: retrofeImportAuthorField
                        visible: retrofeSceneFields.hasLayouts
                        objectName: "themeImportRetrofeAuthor"
                        text: panel.retrofeImportAuthor
                        placeholderText: qsTr("Autor do tema")
                        Accessible.name: qsTr("Autor do tema RetroFE")
                        Layout.fillWidth: true
                        onTextChanged: panel.retrofeImportAuthor = text
                    }
                    Label { text: qsTr("Licença"); color: panel.mutedColor; visible: retrofeSceneFields.hasLayouts }
                    TextField {
                        id: retrofeImportLicenseField
                        visible: retrofeSceneFields.hasLayouts
                        objectName: "themeImportRetrofeLicense"
                        text: panel.retrofeImportLicense
                        placeholderText: qsTr("SPDX, por exemplo CC0-1.0")
                        Accessible.name: qsTr("Licença do tema RetroFE")
                        Layout.fillWidth: true
                        onTextChanged: panel.retrofeImportLicense = text
                    }
                }

                CheckBox {
                    objectName: "themeImportRetrofeOverwrite"
                    text: qsTr("Substituir uma cena existente explicitamente")
                    checked: panel.retrofeImportOverwrite
                    visible: panel.retrofeImportLayouts.length > 0
                    Accessible.name: text
                    onToggled: panel.retrofeImportOverwrite = checked
                }
            }
        }

        footer: RowLayout {
            id: retrofeImportFooter
            Layout.fillWidth: true
            Keys.onUpPressed: function(event) {
                retrofeImportDialog.moveVertical(event, false)
            }
            Keys.onDownPressed: function(event) {
                retrofeImportDialog.moveVertical(event, true)
            }

            Button {
                objectName: "themeImportRetrofeCancel"
                text: qsTr("Cancelar")
                Accessible.name: text
                Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                onClicked: retrofeImportDialog.close()
            }
            Button {
                objectName: "themeImportRetrofePlay"
                text: qsTr("Reproduzir")
                enabled: !panel.retrofeImportBusy && panel.retrofeImportSceneId.trim() !== ""
                Accessible.name: qsTr("Reproduzir cena RetroFE salva")
                Accessible.description: qsTr("Abre uma cena pelo ID com dados de exemplo")
                Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                onClicked: {
                    retrofePlaybackDialog.sceneId = panel.retrofeImportSceneId.trim()
                    retrofePlaybackDialog.open()
                }
            }
            Item { Layout.fillWidth: true }
            Button {
                id: retrofeImportApplyButton
                objectName: "themeImportRetrofeApply"
                text: panel.retrofeImportBusy ? qsTr("Importando…") : qsTr("Publicar cena")
                enabled: !panel.retrofeImportBusy
                    && panel.retrofeImportLayoutIndex >= 0
                    && panel.retrofeImportSceneId.trim() !== ""
                    && panel.retrofeImportName.trim() !== ""
                    && panel.retrofeImportAuthor.trim() !== ""
                    && panel.retrofeImportLicense.trim() !== ""
                Accessible.name: text
                Accessible.description: enabled
                    ? qsTr("Grava a cena e seus assets no armazenamento gerenciado sem ativar")
                    : qsTr("Examine um layout e informe ID, nome, autor e licença")
                Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                onClicked: panel.applyRetrofeImport()
            }
        }
    }

    ThemedDialog {
        id: retrofePlaybackDialog
        objectName: "themeRetrofePlaybackDialog"
        property string sceneId: ""
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        anchors.centerIn: parent
        width: Math.min(panel.width - 24, 1000)
        height: Math.min(panel.height - 24, 750)
        title: qsTr("Reprodução RetroFE com dados de exemplo")
        modal: true
        standardButtons: Dialog.Close
        onOpened: retrofePlayback.render()
        onClosed: sceneId = ""
        contentItem: ThemeScenePreview {
            id: retrofePlayback
            importedScene: true
            themeId: retrofePlaybackDialog.sceneId
            requestAction: panel.requestAction
            reducedMotion: panel.reducedMotion
            surfaceColor: panel.surfaceColor
            borderColor: panel.borderColor
            textColor: panel.textColor
            mutedColor: panel.mutedColor
            focusColor: panel.cyanColor
        }
    }

    // O foco pode mudar por Tab, por toque ou pelo D-pad; qualquer mudança precisa
    // revelar o destino dentro do corpo rolável do diálogo aberto.
    Connections {
        target: panel.Window.window
        enabled: target !== null
        ignoreUnknownSignals: true
        function onActiveFocusItemChanged() {
            if (!retrofeImportDialog.visible)
                return
            const item = target ? target.activeFocusItem : null
            if (item)
                Qt.callLater(function() { panel.revealRetrofeImportItem(item) })
        }
    }

    FolderDialog {
        id: esdeImportFolderDialog
        title: qsTr("Escolher pasta do tema ES-DE")
        onAccepted: panel.esdeImportSource = panel.localPath(selectedFolder)
    }

    FolderDialog {
        id: retrofeImportFolderDialog
        title: qsTr("Escolher pasta do tema RetroFE")
        onAccepted: panel.retrofeImportSource = panel.localPath(selectedFolder)
    }

    FileDialog {
        id: retrofeImportFileDialog
        title: qsTr("Escolher layout XML RetroFE")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Layouts RetroFE (*.xml)"), qsTr("Todos os arquivos (*)")]
        onAccepted: {
            panel.retrofeImportSource = panel.localPath(selectedFile)
            panel.inspectRetrofeImport()
        }
    }

    FileDialog {
        id: packageImportFileDialog
        title: qsTr("Escolher pacote de tema SteamZero")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Pacotes de tema (*.zip)"), qsTr("Todos os arquivos (*)")]
        onAccepted: {
            panel.packageImportSource = panel.localPath(selectedFile)
            panel.inspectPackageImport()
        }
    }

    ThemedDialog {
        id: packageImportDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        objectName: "themeImportPackageDialog"
        modal: true
        closePolicy: panel.packageImportBusy ? Popup.NoAutoClose : Popup.CloseOnEscape
        width: Math.min(panel.width - 24, 640)
        height: Math.min(panel.height - 24, 500)
        x: (panel.width - width) / 2
        y: (panel.height - height) / 2
        title: qsTr("Importar pacote de tema")
        standardButtons: Dialog.NoButton
        onOpened: packageImportChoose.forceActiveFocus()
        onClosed: panel.resetPackageImport()

        contentItem: ColumnLayout {
            spacing: 10

            Label {
                text: qsTr("Examine o ZIP antes de adicionar o tema ao catálogo. Aplique o tema pela lista quando quiser usá-lo.")
                color: panel.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            RowLayout {
                Layout.fillWidth: true
                TextField {
                    id: packageImportSourceField
                    text: panel.packageImportSource
                    enabled: !panel.packageImportBusy
                    placeholderText: qsTr("Arquivo .zip do tema")
                    Accessible.name: qsTr("Arquivo do pacote de tema")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onTextChanged: panel.packageImportSource = text
                }
                Button {
                    id: packageImportChoose
                    text: qsTr("Escolher")
                    Accessible.name: text
                    enabled: !panel.packageImportBusy
                    Layout.minimumHeight: 48
                    onClicked: packageImportFileDialog.open()
                }
                Button {
                    text: qsTr("Examinar")
                    enabled: !panel.packageImportBusy && panel.packageImportSource.trim() !== ""
                    Accessible.name: text
                    Accessible.description: qsTr("Lê o manifesto sem instalar o pacote")
                    Layout.minimumHeight: 48
                    onClicked: panel.inspectPackageImport()
                }
            }

            Label {
                visible: panel.packageImportPreview !== null
                objectName: "packageImportPreviewLabel"
                textFormat: Text.PlainText
                text: panel.packageImportPreview
                    ? qsTr("%1 · v%2\nAutor: %3\nLicença: %4\nID: %5")
                        .arg(panel.packageImportPreview.name || "Tema")
                        .arg(panel.packageImportPreview.version || "—")
                        .arg(panel.packageImportPreview.author || "—")
                        .arg(panel.packageImportPreview.license || "—")
                        .arg(panel.packageImportPreview.themeId || "—")
                    : ""
                color: panel.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            CheckBox {
                objectName: "packageImportOverwriteCheck"
                visible: panel.packageImportPreview !== null
                    && (panel.packageImportPreview.alreadyInstalled === true
                        || panel.packageImportPreview.hasPreservedData === true)
                text: panel.packageImportPreview && panel.packageImportPreview.hasPreservedData
                    ? qsTr("Confirmar substituição dos dados preservados")
                    : qsTr("Substituir o tema instalado")
                checked: panel.packageImportOverwrite
                Accessible.name: text
                onToggled: panel.packageImportOverwrite = checked
            }

            Label {
                text: panel.packageImportNotice
                objectName: "packageImportNoticeLabel"
                textFormat: Text.PlainText
                visible: panel.packageImportNotice !== ""
                color: panel.packageImportNoticeIsError ? panel.redColor : panel.greenColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            Item { Layout.fillHeight: true }

            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Accessible.name: text
                    enabled: !panel.packageImportBusy
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: packageImportDialog.close()
                }
                Button {
                    text: panel.packageImportBusy
                        ? qsTr("Importando…") : qsTr("Importar tema")
                    objectName: "packageImportApplyButton"
                    enabled: !panel.packageImportBusy
                        && panel.packageImportPreview !== null
                        && ((!panel.packageImportPreview.alreadyInstalled
                                && !panel.packageImportPreview.hasPreservedData)
                            || panel.packageImportOverwrite)
                    Accessible.name: text
                    Accessible.description: enabled
                        ? qsTr("Adiciona o tema ao catálogo")
                        : qsTr("Examine o pacote e confirme a substituição, se necessário")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    visible: panel.packageImportedThemeId === ""
                    onClicked: panel.applyPackageImport(false)
                }
                Button {
                    objectName: "packageImportCopyButton"
                    text: qsTr("Importar cópia")
                    enabled: !panel.packageImportBusy
                    visible: !!panel.packageImportPreview
                        && (panel.packageImportPreview.alreadyInstalled || panel.packageImportPreview.hasPreservedData)
                    Layout.minimumHeight: 48
                    onClicked: panel.applyPackageImport(true)
                }
                Button {
                    text: qsTr("Abrir no editor")
                    visible: panel.packageImportedThemeId !== ""
                    Layout.minimumHeight: 48
                    onClicked: {
                        const importedId = panel.packageImportedThemeId
                        packageImportDialog.close()
                        panel.loadEditor(importedId)
                    }
                }
            }
        }
    }

    // =====================================================================
    // EDITOR VIEW (active session)
    // =====================================================================
    ColumnLayout {
        id: editorColumn
        visible: !panel.studioWorkspace && panel.editorSessionId !== ""
        anchors.fill: parent
        spacing: 0

        // -- top bar -------------------------------------------------------
        Rectangle {
            color: panel.raisedColor
            Layout.fillWidth: true
            // No compacto o título ganha a própria linha; antes os cinco botões o
            // espremiam até sumir e o usuário não via qual tema estava editando.
            Layout.preferredHeight: Math.max(56, editorHeader.implicitHeight + 12)
            border.color: panel.borderColor
            border.width: 1

            GridLayout {
                id: editorHeader
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                columns: panel.compactLayout ? 1 : 2
                columnSpacing: 12
                rowSpacing: 4

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label {
                        text: panel.editorManifest.name || qsTr("Sem nome")
                        color: panel.textColor
                        font.pixelSize: Math.round(16 * panel.visualScale)
                        font.weight: Font.Medium
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    Label {
                        text: panel.editorManifest.id || ""
                        color: panel.mutedColor
                        font.pixelSize: Math.round(11 * panel.visualScale)
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }

                RowLayout {
                    objectName: "themeEditorActions"
                    spacing: 12
                    Layout.fillWidth: panel.compactLayout

                    Label {
                        visible: panel.editorReadOnly
                        text: qsTr("Apenas leitura")
                        color: panel.amberColor
                        font.pixelSize: Math.round(12 * panel.visualScale)
                        font.weight: Font.Medium
                        padding: 6
                        background: Rectangle {
                            color: panel.amberColor
                            opacity: 0.15
                            radius: 4
                        }
                    }

                    Label {
                        visible: panel.editorDirty
                        text: qsTr("Não salvo")
                        color: panel.amberColor
                        font.pixelSize: Math.round(11 * panel.visualScale)
                        font.italic: true
                    }

                    Button {
                        objectName: "themeEditorUndo"
                        text: qsTr("Desfazer")
                        enabled: !panel.editorReadOnly && panel.editorHistory.canUndo === true
                        implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                        implicitWidth: 90
                        Accessible.name: text
                        onClicked: panel.editorUndo()
                        background: Rectangle {
                            color: parent.enabled ? panel.surfaceColor : panel.borderColor
                            radius: 6
                            border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
                            border.width: parent.activeFocus ? 2 : 1
                        }
                        contentItem: Label {
                            text: parent.text
                            color: parent.enabled ? panel.cyanColor : panel.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }

                    Button {
                        objectName: "themeEditorRedo"
                        text: qsTr("Refazer")
                        enabled: !panel.editorReadOnly && panel.editorHistory.canRedo === true
                        implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                        implicitWidth: 90
                        Accessible.name: text
                        onClicked: panel.editorRedo()
                        background: Rectangle {
                            color: parent.enabled ? panel.surfaceColor : panel.borderColor
                            radius: 6
                            border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
                            border.width: parent.activeFocus ? 2 : 1
                        }
                        contentItem: Label {
                            text: parent.text
                            color: parent.enabled ? panel.cyanColor : panel.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }

                    Button {
                        objectName: "themeEditorSave"
                        text: qsTr("Salvar")
                        enabled: !panel.editorReadOnly && panel.editorDirty
                        implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                        implicitWidth: 90
                        onClicked: {
                            panel.requestEditorMutation("theme.editor.save",
                                {sessionId: panel.editorSessionId, overwrite: true},
                                function(r) {
                                    panel._applyEditorResult(r)
                                    panel.editorDirty = false
                                    panel.refreshThemeList()
                                })
                        }
                        background: Rectangle {
                            color: parent.enabled ? panel.cyanColor : panel.borderColor
                            radius: 6
                            border.color: parent.activeFocus ? panel.textColor : "transparent"
                            border.width: parent.activeFocus ? 2 : 0
                        }
                        contentItem: Label {
                            text: parent.text
                            color: parent.enabled ? "#071019" : panel.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            font.weight: parent.enabled ? Font.Medium : Font.Normal
                        }
                    }

                    Button {
                        objectName: "themeEditorExport"
                        text: qsTr("Exportar ZIP")
                        enabled: panel.editorSessionId !== ""
                        implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                        implicitWidth: 90
                        Accessible.name: text
                        onClicked: panel.beginExport()
                        background: Rectangle {
                            color: parent.enabled ? panel.surfaceColor : panel.borderColor
                            radius: 6
                            border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
                            border.width: 1
                        }
                        contentItem: Label {
                            text: parent.text
                            color: parent.enabled ? panel.cyanColor : panel.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }

                    Button {
                        objectName: "themeEditorClose"
                        text: qsTr("Fechar")
                        implicitHeight: Math.max(panel.minimumInteractiveTarget, 36)
                        implicitWidth: 80
                        Accessible.name: text
                        onClicked: panel.requestCloseEditor()
                        background: Rectangle {
                            color: parent.hovered ? panel.redColor : panel.surfaceColor
                            opacity: parent.hovered ? 0.15 : 1.0
                            radius: 6
                            border.color: parent.activeFocus ? panel.redColor : panel.borderColor
                            border.width: parent.activeFocus ? 2 : 1
                        }
                        contentItem: Label {
                            text: parent.text
                            color: panel.redColor
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
            }
        }

        // -- editor body ---------------------------------------------------
        // No compacto não cabem edição e prévia lado a lado. Antes a prévia sumia e
        // os controles ficavam presos a metade da largura; agora cada uma ocupa a
        // tela inteira e o usuário alterna entre elas.
        TabBar {
            id: compactPaneTabs
            objectName: "themeEditorCompactPane"
            visible: panel.compactLayout
            Layout.fillWidth: true
            background: Rectangle { color: panel.surfaceColor }
            TabButton {
                id: paneEditTab
                text: qsTr("Editar")
                implicitHeight: panel.minimumInteractiveTarget
                Accessible.name: qsTr("Mostrar os controles de edição")
                background: Rectangle {
                    color: parent.checked ? panel.raisedColor : panel.surfaceColor
                    border.color: parent.activeFocus ? panel.textColor : panel.borderColor
                    border.width: parent.activeFocus ? 2 : 1
                    Rectangle {
                        visible: parent.parent.checked
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        height: 3
                        color: panel.cyanColor
                    }
                }
                contentItem: Label {
                    text: parent.text
                    color: parent.checked ? panel.textColor : panel.mutedColor
                    font.weight: parent.checked ? Font.Medium : Font.Normal
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
            TabButton {
                id: panePreviewTab
                text: qsTr("Pré-visualizar")
                implicitHeight: panel.minimumInteractiveTarget
                Accessible.name: qsTr("Mostrar a pré-visualização e as receitas de asset")
                background: Rectangle {
                    color: parent.checked ? panel.raisedColor : panel.surfaceColor
                    border.color: parent.activeFocus ? panel.textColor : panel.borderColor
                    border.width: parent.activeFocus ? 2 : 1
                    Rectangle {
                        visible: parent.parent.checked
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        height: 3
                        color: panel.cyanColor
                    }
                }
                contentItem: Label {
                    text: parent.text
                    color: parent.checked ? panel.textColor : panel.mutedColor
                    font.weight: parent.checked ? Font.Medium : Font.Normal
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }

        // O painel de edição é uma coluna longa; chegar em Movimento ou Bindings
        // exigia rolar tudo. Estes atalhos levam direto à seção.
        ListView {
            id: editSectionNav
            objectName: "themeEditorSectionNav"
            visible: tokenScroll.visible
            // Uma linha só, rolável: no compacto duas linhas de atalhos tiravam
            // altura justamente do conteúdo que eles ajudam a alcançar.
            orientation: ListView.Horizontal
            clip: true
            Layout.fillWidth: true
            Layout.preferredHeight: panel.minimumInteractiveTarget
            Layout.leftMargin: 12
            Layout.rightMargin: 12
            Layout.topMargin: 6
            Layout.bottomMargin: 6
            spacing: 6
            Accessible.role: Accessible.ToolBar
            Accessible.name: qsTr("Ir para a seção do editor")
            model: [
                {"label": qsTr("Metadados"), "target": editSectionMetadata},
                {"label": qsTr("Cores e medidas"), "target": editSectionTokens},
                {"label": qsTr("Mídia"), "target": editSectionMedia},
                {"label": qsTr("Efeitos"), "target": editSectionEffects},
                {"label": qsTr("Movimento"), "target": editSectionMotion},
                {"label": qsTr("Bindings"), "target": editSectionBindings}
            ]
            delegate: Button {
                id: sectionChip
                required property var modelData
                required property int index
                objectName: "themeEditorSection_" + index
                visible: modelData.target.visible
                width: visible ? implicitWidth : 0
                height: panel.minimumInteractiveTarget
                text: modelData.label
                Accessible.name: qsTr("Ir para %1").arg(text)
                onClicked: panel.scrollEditTo(modelData.target)
                background: Rectangle {
                    color: sectionChip.down ? panel.cyanDarkColor : panel.surfaceColor
                    radius: 6
                    border.color: sectionChip.activeFocus ? panel.cyanColor : panel.borderColor
                    border.width: sectionChip.activeFocus ? 2 : 1
                }
                contentItem: Label {
                    text: sectionChip.text
                    color: panel.textColor
                    font.pixelSize: Math.round(12 * panel.visualScale)
                    leftPadding: 6
                    rightPadding: 6
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            // LEFT: token editor
            ScrollView {
                id: tokenScroll
                visible: !panel.compactLayout || compactPaneTabs.currentIndex === 0
                Layout.fillHeight: true
                Layout.fillWidth: panel.compactLayout
                Layout.preferredWidth: panel.compactLayout ? -1 : 380
                Layout.minimumWidth: 280
                clip: true
                contentWidth: availableWidth

                ColumnLayout {
                    // `parent` aqui é o contentItem (sem availableWidth): a largura caía no
                    // implícito e a coluna estourava a viewport compacta, escondendo botões.
                    width: tokenScroll.availableWidth
                    spacing: 0

                    Item { Layout.minimumHeight: 8 }

                    Label {
                        id: editSectionMetadata
                        text: qsTr("Metadados do tema")
                        color: panel.textColor
                        font.pixelSize: Math.round(16 * panel.visualScale)
                        font.weight: Font.Medium
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                    }

                    Label {
                        text: qsTr("Nome, autoria e licença são preservados no pacote exportado.")
                        color: panel.mutedColor
                        font.pixelSize: Math.round(11 * panel.visualScale)
                        wrapMode: Text.WordWrap
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: ["name", "author", "license", "description"]
                        delegate: ColumnLayout {
                            required property string modelData
                            Layout.leftMargin: 12
                            Layout.rightMargin: 12
                            Layout.fillWidth: true
                            spacing: 3

                            Label {
                                text: {
                                    if (modelData === "name") return qsTr("Nome")
                                    if (modelData === "author") return qsTr("Autoria")
                                    if (modelData === "license") return qsTr("Licença SPDX")
                                    return qsTr("Descrição")
                                }
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }

                            TextField {
                                objectName: "themeMetadata_" + modelData
                                text: panel.editorManifest[modelData] || ""
                                enabled: !panel.editorReadOnly
                                Layout.fillWidth: true
                                Layout.minimumHeight: panel.minimumInteractiveTarget
                                color: panel.textColor
                                placeholderText: modelData === "license"
                                    ? qsTr("Ex.: MIT ou GPL-3.0-or-later") : ""
                                Accessible.name: parent.children[0].text
                                background: Rectangle {
                                    color: panel.surfaceColor
                                    radius: 6
                                    border.color: parent.activeFocus
                                        ? panel.cyanColor : panel.borderColor
                                    border.width: parent.activeFocus ? 2 : 1
                                }
                                onEditingFinished: panel.setMetadata(modelData, text.trim())
                            }
                        }
                    }

                    Item { Layout.minimumHeight: 12 }

                    Label {
                        text: qsTr("Bezel do RetroArch Flatpak")
                        color: panel.textColor
                        font.pixelSize: Math.round(14 * panel.visualScale)
                        font.weight: Font.Medium
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                    }

                    Label {
                        text: panel.editorManifest.assets && panel.editorManifest.assets.bezel
                            ? qsTr("Imagem no pacote: %1").arg(panel.editorManifest.assets.bezel)
                            : qsTr("Sem imagem própria; a Jornada herdará AURA.")
                        color: panel.mutedColor
                        font.pixelSize: Math.round(11 * panel.visualScale)
                        wrapMode: Text.WordWrap
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                    }

                    Label {
                        text: qsTr("PNG até 16 MiB e 8192 px. A licença declarada no tema acompanha o asset. A aplicação ocorre no próximo lançamento RetroArch Flatpak.")
                        color: panel.mutedColor
                        font.pixelSize: Math.round(11 * panel.visualScale)
                        wrapMode: Text.WordWrap
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                    }

                    Button {
                        objectName: "themeEditorChooseBezelPng"
                        text: qsTr("Escolher bezel PNG")
                        enabled: !panel.editorReadOnly
                        Accessible.name: text
                        Accessible.description: qsTr("Importa uma imagem PNG validada para o pacote deste tema")
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.fillWidth: true
                        Layout.minimumHeight: panel.minimumInteractiveTarget
                        onClicked: panel.chooseRetroarchBezelAsset()
                    }

                    Item { Layout.minimumHeight: 16 }

                    CategorySection {
                        id: editSectionTokens
                        title: qsTr("Cores")
                        categoryKey: "color"
                        tokenCount: 18
                        tokens: panel.editorTokens.color || {}
                        readOnly: panel.editorReadOnly
                        textColor: panel.textColor
                        mutedColor: panel.mutedColor
                        surfaceColor: panel.surfaceColor
                        borderColor: panel.borderColor
                        cyanColor: panel.cyanColor
                        onTokenChanged: {
                            panel.editorDirty = true
                            panel.requestEditorMutation("theme.editor.set-tokens",
                                {sessionId: panel.editorSessionId, category: "color", values: newValues},
                                panel._applyEditorResult)
                        }
                    }

                    CategorySection {
                        title: qsTr("Geometria")
                        categoryKey: "geometry"
                        tokenCount: 9
                        tokens: panel.editorTokens.geometry || {}
                        readOnly: panel.editorReadOnly
                        textColor: panel.textColor
                        mutedColor: panel.mutedColor
                        surfaceColor: panel.surfaceColor
                        borderColor: panel.borderColor
                        cyanColor: panel.cyanColor
                        onTokenChanged: {
                            panel.editorDirty = true
                            panel.requestEditorMutation("theme.editor.set-tokens",
                                {sessionId: panel.editorSessionId, category: "geometry", values: newValues},
                                panel._applyEditorResult)
                        }
                    }

                    CategorySection {
                        title: qsTr("Tipografia")
                        categoryKey: "typography"
                        tokenCount: 5
                        tokens: panel.editorTokens.typography || {}
                        readOnly: panel.editorReadOnly
                        textColor: panel.textColor
                        mutedColor: panel.mutedColor
                        surfaceColor: panel.surfaceColor
                        borderColor: panel.borderColor
                        cyanColor: panel.cyanColor
                        onTokenChanged: {
                            panel.editorDirty = true
                            panel.requestEditorMutation("theme.editor.set-tokens",
                                {sessionId: panel.editorSessionId, category: "typography", values: newValues},
                                panel._applyEditorResult)
                        }
                    }

                    CategorySection {
                        title: qsTr("Movimento")
                        categoryKey: "motion"
                        tokenCount: 5
                        tokens: panel.editorTokens.motion || {}
                        readOnly: panel.editorReadOnly
                        textColor: panel.textColor
                        mutedColor: panel.mutedColor
                        surfaceColor: panel.surfaceColor
                        borderColor: panel.borderColor
                        cyanColor: panel.cyanColor
                        onTokenChanged: {
                            panel.editorDirty = true
                            panel.requestEditorMutation("theme.editor.set-tokens",
                                {sessionId: panel.editorSessionId, category: "motion", values: newValues},
                                panel._applyEditorResult)
                        }
                    }

                    Rectangle {
                        id: editSectionMedia
                        objectName: "mediaRecipeInspector"
                        visible: panel.editorSessionId !== "" && !panel.editorReadOnly
                        color: panel.surfaceColor
                        radius: 8
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: tokenScroll.availableWidth
                        implicitHeight: visible ? mediaColumn.implicitHeight + 24 : 0
                        border.color: panel.borderColor
                        border.width: 1

                        ColumnLayout {
                            id: mediaColumn
                            anchors.fill: parent
                            anchors.margins: 12
                            Flow {
                            id: mediaFlow
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.preferredWidth: mediaColumn.width
                            Layout.maximumWidth: mediaColumn.width
                            Layout.preferredHeight: childrenRect.height
                            spacing: 10
                            Label {
                                text: qsTr("Enquadramento de mídia")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            AuthCombo {
                                objectName: "mediaRecipeRole"
                                requestedImplicitHeight: 40
                                Accessible.name: qsTr("Slot de mídia")
                                model: ["focusedCover", "peripheralCover", "contextualBackdrop"]
                                onActivated: panel.mediaRecipeRole = currentText
                            }
                            AuthCombo {
                                objectName: "mediaRecipeFit"
                                requestedImplicitHeight: 40
                                Accessible.name: qsTr("Ajuste")
                                model: ["crop", "cover", "contain", "fill"]
                                onActivated: panel.setMediaRecipe("fit", currentText)
                            }
                            AuthCombo {
                                objectName: "mediaRecipeOrientation"
                                requestedImplicitHeight: 40
                                Accessible.name: qsTr("Orientação")
                                model: ["none", "auto", "portrait", "landscape"]
                                onActivated: panel.setMediaRecipe("orientation", currentText)
                            }
                            AuthCombo {
                                objectName: "mediaRecipeAlignH"
                                requestedImplicitHeight: 40
                                Accessible.name: qsTr("Alinhamento horizontal")
                                model: ["left", "center", "right"]
                                onActivated: panel.setMediaRecipe("alignH", currentText)
                            }
                            AuthCombo {
                                objectName: "mediaRecipeAlignV"
                                requestedImplicitHeight: 40
                                Accessible.name: qsTr("Alinhamento vertical")
                                model: ["top", "center", "bottom"]
                                onActivated: panel.setMediaRecipe("alignV", currentText)
                            }
                        }
                        }
                    }

                    Rectangle {
                        id: editSectionEffects
                        objectName: "effectStackInspector"
                        visible: panel.editorSessionId !== "" && !panel.editorReadOnly
                        color: panel.surfaceColor
                        radius: 8
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: tokenScroll.availableWidth
                        implicitHeight: visible ? effectColumn.implicitHeight + 24 : 0
                        border.color: panel.borderColor
                        border.width: 1

                        ColumnLayout {
                            id: effectColumn
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            Flow {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: effectColumn.width
                                Layout.maximumWidth: effectColumn.width
                                Layout.preferredHeight: childrenRect.height
                                spacing: 10
                                Label {
                                    text: qsTr("Efeitos")
                                    color: panel.mutedColor
                                    font.pixelSize: Math.round(11 * panel.visualScale)
                                }
                                AuthCombo {
                                    objectName: "effectStackName"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Pilha de efeitos")
                                    model: ["focusedCover", "peripheralCover", "contextualBackdrop"]
                                    onActivated: panel.effectStackName = currentText
                                }
                                AuthCombo {
                                    id: effectTypeCombo
                                    objectName: "effectTypeToAdd"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Tipo de efeito")
                                    model: ["blur", "saturation", "brightness", "contrast", "colorize", "opacity", "shadow", "glow", "reflection", "gradientMask", "vignette"]
                                }
                                AuthButton {
                                    objectName: "effectAdd"
                                    requestedImplicitHeight: 40
                                    width: Math.min(implicitWidth,
                                        Math.max(panel.minimumInteractiveTarget,
                                            tokenScroll.availableWidth - 24))
                                    wrapText: true
                                    text: qsTr("Adicionar efeito")
                                    Accessible.name: qsTr("Adicionar efeito à pilha")
                                    onClicked: panel.editEffect("add", {effectType: effectTypeCombo.currentText})
                                }
                            }
                            Label {
                                objectName: "effectEmpty"
                                visible: effectRepeater.count === 0
                                text: qsTr("Pilha vazia. Escolha um tipo e use Adicionar efeito.")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Repeater {
                                id: effectRepeater
                                objectName: "effectRepeater"
                                model: panel.authoringRevision < 0 ? [] : ((panel.editorDeclared.effects || {})[panel.effectStackName] || []).slice()
                                delegate: Rectangle {
                                    id: effectRow
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    implicitHeight: effectCard.implicitHeight + 16
                                    color: panel.raisedColor
                                    radius: 8
                                    border.color: panel.borderColor
                                    border.width: 1
                                    readonly property bool omittedInPreview: {
                                        var shown = ((panel.editorPreviewObject || {}).effects || {})[panel.effectStackName] || []
                                        return shown.length < ((panel.editorDeclared.effects || {})[panel.effectStackName] || []).length
                                    }
                                    ColumnLayout {
                                        id: effectCard
                                        anchors.fill: parent
                                        anchors.margins: 8
                                        spacing: 6
                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: 6
                                            Label {
                                                objectName: "effectType"
                                                Layout.fillWidth: true
                                                text: effectRow.modelData.type + (effectRow.omittedInPreview ? "  ·  " + qsTr("pode ser omitido neste preview") : "")
                                                color: panel.textColor
                                                font.pixelSize: Math.round(13 * panel.visualScale)
                                                font.bold: true
                                                elide: Text.ElideRight
                                            }
                                            AuthButton {
                                                objectName: "effectUp_" + effectRow.index
                                                text: "↑"
                                                requestedImplicitWidth: 40
                                                enabled: effectRow.index > 0
                                                Accessible.name: qsTr("Mover efeito para cima") + " " + effectRow.modelData.type
                                                onClicked: panel.editEffect("move", {index: effectRow.index, value: effectRow.index - 1})
                                            }
                                            AuthButton {
                                                objectName: "effectDown_" + effectRow.index
                                                text: "↓"
                                                requestedImplicitWidth: 40
                                                enabled: effectRow.index < effectRepeater.count - 1
                                                Accessible.name: qsTr("Mover efeito para baixo") + " " + effectRow.modelData.type
                                                onClicked: panel.editEffect("move", {index: effectRow.index, value: effectRow.index + 1})
                                            }
                                            AuthButton {
                                                objectName: "effectRemove_" + effectRow.index
                                                text: qsTr("Remover")
                                                Accessible.name: qsTr("Remover efeito") + " " + effectRow.modelData.type
                                                onClicked: panel.editEffect("remove", {index: effectRow.index})
                                            }
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.preferredWidth: effectCard.width
                                            Layout.maximumWidth: effectCard.width
                                            Layout.preferredHeight: childrenRect.height
                                            spacing: 8
                                            Label {
                                                text: qsTr("Se não houver suporte")
                                                color: panel.mutedColor
                                                font.pixelSize: Math.round(11 * panel.visualScale)
                                                Accessible.name: text
                                            }
                                            AuthCombo {
                                                objectName: "effectFallback_" + effectRow.index
                                                Accessible.name: qsTr("Fallback") + " " + effectRow.modelData.type
                                                model: panel.effectFallbackOptions(effectRow.modelData.type)
                                                currentIndex: model.indexOf(effectRow.modelData.fallback || "omit")
                                                onActivated: panel.editEffect("set", {
                                                    index: effectRow.index,
                                                    param: "fallback",
                                                    value: currentText
                                                })
                                            }
                                        }
                                        Flow {
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                            Layout.preferredWidth: effectCard.width
                                            Layout.maximumWidth: effectCard.width
                                            Layout.preferredHeight: childrenRect.height
                                            spacing: 8
                                            Repeater {
                                                model: Object.keys(effectRow.modelData).filter(function(k) { return k !== "type" && k !== "fallback" })
                                                delegate: ColumnLayout {
                                                    id: paramRow
                                                    required property string modelData
                                                    readonly property var specification:
                                                        panel.effectParameterSpec(effectRow.modelData.type,
                                                                                  paramRow.modelData)
                                                    spacing: 2
                                                    Label {
                                                        text: panel.effectParamLabel(paramRow.modelData)
                                                        color: panel.mutedColor
                                                        font.pixelSize: Math.round(11 * panel.visualScale)
                                                    }
                                                    AuthField {
                                                        visible: paramRow.specification.kind === "color"
                                                        objectName: "effectColorHex_" + effectRow.index + "_" + paramRow.modelData
                                                        Accessible.name: effectRow.modelData.type + " " + paramRow.modelData
                                                        Accessible.description: qsTr("Cor no formato #RRGGBB")
                                                        requestedImplicitWidth: 84
                                                        declaredText: String(effectRow.modelData[paramRow.modelData])
                                                        onEditingFinished: submit(function(t) {
                                                            panel.editEffect("set", {
                                                                index: effectRow.index,
                                                                param: paramRow.modelData,
                                                                value: t
                                                            })
                                                        })
                                                    }
                                                    AuthButton {
                                                        visible: paramRow.specification.kind === "color"
                                                        objectName: "effectColorOpen_" + effectRow.index + "_" + paramRow.modelData
                                                        text: qsTr("Escolher cor")
                                                        implicitWidth: 120
                                                        Accessible.name: qsTr("Escolher cor para") + " "
                                                            + effectRow.modelData.type + " " + paramRow.modelData
                                                        onClicked: panel.openEffectColor(effectRow.index,
                                                            paramRow.modelData,
                                                            effectRow.modelData[paramRow.modelData])
                                                        contentItem: RowLayout {
                                                            spacing: 6
                                                            Rectangle {
                                                                Layout.preferredWidth: 22
                                                                Layout.preferredHeight: 22
                                                                radius: 4
                                                                color: panel.effectColorHex(
                                                                    effectRow.modelData[paramRow.modelData])
                                                                border.color: panel.borderColor
                                                                border.width: 1
                                                            }
                                                            Label {
                                                                Layout.fillWidth: true
                                                                text: qsTr("Cor…")
                                                                color: panel.textColor
                                                                horizontalAlignment: Text.AlignHCenter
                                                                verticalAlignment: Text.AlignVCenter
                                                            }
                                                        }
                                                    }
                                                    AuthRangeSpinBox {
                                                        id: effectNumberEditor
                                                        visible: paramRow.specification.kind === "number"
                                                        objectName: "effectParam_" + effectRow.index + "_" + paramRow.modelData
                                                        Accessible.name: effectRow.modelData.type + " " + paramRow.modelData
                                                        Accessible.description: qsTr("Permitido de %1 a %2; passo %3")
                                                            .arg(paramRow.specification.minimum)
                                                            .arg(paramRow.specification.maximum)
                                                            .arg(paramRow.specification.step)
                                                        rangeMinimum: Number(paramRow.specification.minimum)
                                                        rangeMaximum: Number(paramRow.specification.maximum)
                                                        rangeStep: Number(paramRow.specification.step)
                                                        rangeDecimals: Number(paramRow.specification.decimals || 2)
                                                        declaredValue: Number(effectRow.modelData[paramRow.modelData])
                                                        fieldName: paramRow.modelData
                                                        requestedImplicitWidth: 116
                                                        onValueCommitted: function(nextValue) {
                                                            panel.editEffect("set", {
                                                                index: effectRow.index,
                                                                param: paramRow.modelData,
                                                                value: nextValue
                                                            })
                                                        }
                                                    }
                                                    Label {
                                                        visible: paramRow.specification.kind === "number"
                                                        text: qsTr("%1–%2")
                                                            .arg(paramRow.specification.minimum)
                                                            .arg(paramRow.specification.maximum)
                                                        color: panel.mutedColor
                                                        font.pixelSize: Math.round(10 * panel.visualScale)
                                                        Accessible.name: qsTr("Intervalo permitido") + " " + text
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            Label {
                                objectName: "authoringNotice"
                                visible: panel.authoringNotice !== ""
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                text: panel.authoringNotice
                                color: panel.amberColor
                                font.pixelSize: Math.round(12 * panel.visualScale)
                            }
                        }
                    }

                    Rectangle {
                        id: editSectionMotion
                        objectName: "motionInspector"
                        visible: panel.editorSessionId !== "" && !panel.editorReadOnly
                        color: panel.surfaceColor
                        radius: 8
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: tokenScroll.availableWidth
                        implicitHeight: visible ? motionColumn.implicitHeight + 24 : 0
                        border.color: panel.borderColor
                        border.width: 1

                        ColumnLayout {
                            id: motionColumn
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            Label {
                                text: qsTr("Movimento — keyframes de estado e timelines")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Flow {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: motionColumn.width
                                Layout.maximumWidth: motionColumn.width
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                Row {
                                    spacing: 6
                                    Label {
                                        text: qsTr("Estado")
                                        color: panel.mutedColor
                                        font.pixelSize: Math.round(11 * panel.visualScale)
                                        height: panel.minimumInteractiveTarget
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    AuthCombo {
                                        id: motionStateCombo
                                        objectName: "motionStateName"
                                        requestedImplicitHeight: 40
                                        Accessible.name: qsTr("Estado do keyframe")
                                        model: panel.motionStateOptions
                                        currentIndex: model.indexOf(panel.motionStateName)
                                        onActivated: panel.motionStateName = currentText
                                    }
                                }
                                Repeater {
                                    model: ["opacity", "scale", "translateX", "translateY"]
                                    delegate: Row {
                                        id: keyframeRow
                                        required property string modelData
                                        spacing: 4
                                        Label {
                                            anchors.verticalCenter: parent.verticalCenter
                                            text: panel.motionFieldLabel(keyframeRow.modelData)
                                            color: panel.mutedColor
                                            font.pixelSize: Math.round(11 * panel.visualScale)
                                        }
                                        AuthRangeSpinBox {
                                            objectName: "keyframe_" + keyframeRow.modelData
                                            Accessible.name: qsTr("Keyframe") + " " + panel.motionStateName + " " + keyframeRow.modelData
                                            readonly property var specification:
                                                panel.motionKeyframeSpec(keyframeRow.modelData)
                                            rangeMinimum: Number(specification.minimum)
                                            rangeMaximum: Number(specification.maximum)
                                            rangeStep: Number(specification.step)
                                            rangeDecimals: Number(specification.decimals || 2)
                                            fieldName: keyframeRow.modelData
                                            requestedImplicitWidth: 84
                                            declaredValue: Number(panel.keyframeText(
                                                panel.motionStateName, keyframeRow.modelData))
                                            onValueCommitted: function(nextValue) {
                                                panel.editMotion("set_state", panel.motionStateName,
                                                    {field: keyframeRow.modelData, value: nextValue})
                                            }
                                        }
                                    }
                                }
                            }
                            Flow {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: motionColumn.width
                                Layout.maximumWidth: motionColumn.width
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                Repeater {
                                    id: timelineRepeater
                                    objectName: "motionTimelineList"
                                    model: Object.keys((panel.editorDeclared.sceneMotion || {}).timelines || {})
                                    delegate: AuthButton {
                                        id: timelineButton
                                        required property string modelData
                                        objectName: "motionTimeline_" + modelData
                                        text: modelData
                                        requestedImplicitHeight: 40
                                        checkable: true
                                        checked: panel.motionTimelineName === modelData
                                        Accessible.name: qsTr("Selecionar timeline") + " " + modelData
                                        onClicked: panel.motionTimelineName = modelData
                                    }
                                }
                                AuthField {
                                    id: timelineNameField
                                    objectName: "motionTimelineName"
                                    Accessible.name: qsTr("Nome da nova timeline")
                                    placeholderText: qsTr("nome da timeline")
                                    requestedImplicitWidth: 140
                                    requestedImplicitHeight: 40
                                }
                                AuthCombo {
                                    id: timelineKindCombo
                                    objectName: "motionTimelineKind"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Tipo de timeline")
                                    model: panel.editorMotionSchema.timelineKinds || ["sequence", "parallel"]
                                    currentIndex: {
                                        const timelines = ((panel.editorDeclared.sceneMotion || {}).timelines || ({}))
                                        const existing = timelines[panel.motionTimelineName]
                                        return model.indexOf(existing
                                            ? existing.kind : panel.motionNewTimelineKind)
                                    }
                                    onActivated: {
                                        const timelines = ((panel.editorDeclared.sceneMotion || {}).timelines || ({}))
                                        if (timelines[panel.motionTimelineName])
                                            panel.editMotion("set_timeline", panel.motionTimelineName,
                                                {field: "kind", value: currentText})
                                        else
                                            panel.motionNewTimelineKind = currentText
                                    }
                                }
                                AuthButton {
                                    objectName: "motionTimelineAdd"
                                    width: Math.min(implicitWidth,
                                        Math.max(panel.minimumInteractiveTarget,
                                            tokenScroll.availableWidth - 24))
                                    wrapText: true
                                    text: qsTr("Criar timeline")
                                    requestedImplicitHeight: 40
                                    onClicked: {
                                        panel.motionTimelineName = timelineNameField.text
                                        panel.editMotion("add_timeline", timelineNameField.text, {value: timelineKindCombo.currentText})
                                    }
                                }
                                AuthButton {
                                    objectName: "motionClipAdd"
                                    width: Math.min(implicitWidth,
                                        Math.max(panel.minimumInteractiveTarget,
                                            tokenScroll.availableWidth - 24))
                                    wrapText: true
                                    text: qsTr("Adicionar clip")
                                    requestedImplicitHeight: 40
                                    onClicked: panel.editMotion("add_clip", panel.motionTimelineName, {value: {state: panel.motionStateName, duration: 240}})
                                }
                                Row {
                                    spacing: 6
                                    Label {
                                        text: qsTr("Repetições")
                                        color: panel.mutedColor
                                        font.pixelSize: Math.round(11 * panel.visualScale)
                                        height: panel.minimumInteractiveTarget
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    AuthRangeSpinBox {
                                        objectName: "motionTimelineRepeat"
                                        Accessible.name: qsTr("Repetições da timeline")
                                        rangeMinimum: Number((panel.editorMotionSchema.repeat || {}).minimum || 0)
                                        rangeMaximum: Number((panel.editorMotionSchema.repeat || {}).maximum || 8)
                                        rangeStep: Number((panel.editorMotionSchema.repeat || {}).step || 1)
                                        rangeDecimals: 0
                                        fieldName: qsTr("Repetições")
                                        requestedImplicitWidth: 64
                                        declaredValue: Number(panel.repeatText(panel.motionTimelineName))
                                        onValueCommitted: function(nextValue) {
                                            panel.editMotion("set_timeline", panel.motionTimelineName,
                                                {field: "repeat", value: nextValue})
                                        }
                                    }
                                }
                                AuthButton {
                                    objectName: "motionTimelineRemove"
                                    width: Math.min(implicitWidth,
                                        Math.max(panel.minimumInteractiveTarget,
                                            tokenScroll.availableWidth - 24))
                                    wrapText: true
                                    text: qsTr("Remover timeline")
                                    requestedImplicitHeight: 40
                                    onClicked: panel.editMotion("remove_timeline", panel.motionTimelineName, ({}))
                                }
                            }
                            Label {
                                objectName: "motionEmpty"
                                visible: motionClipRepeater.count === 0
                                text: qsTr("Sem clips nesta timeline. Escreva um nome, escolha Criar timeline e depois Adicionar clip.")
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Repeater {
                                id: motionClipRepeater
                                objectName: "motionClipRepeater"
                                model: panel.authoringRevision < 0 ? [] : ((((panel.editorDeclared.sceneMotion || {}).timelines || {})[panel.motionTimelineName] || {}).clips || []).slice()
                                delegate: Flow {
                                    id: clipRow
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.preferredWidth: motionColumn.width
                                    Layout.maximumWidth: motionColumn.width
                                    Layout.preferredHeight: childrenRect.height
                                    spacing: 8
                                    AuthCombo {
                                        visible: clipRow.modelData.state !== undefined
                                        objectName: "motionClipState_" + clipRow.index
                                        Accessible.name: qsTr("Estado do clip") + " " + (clipRow.index + 1)
                                        model: panel.motionStateOptions
                                        currentIndex: model.indexOf(clipRow.modelData.state || "normal")
                                        requestedImplicitWidth: 140
                                        onActivated: panel.editMotion("set_clip", panel.motionTimelineName,
                                            {index: clipRow.index, field: "state", value: currentText})
                                    }
                                    Label {
                                        visible: clipRow.modelData.transition !== undefined
                                        text: clipRow.modelData.transition || ""
                                        color: panel.textColor
                                        font.pixelSize: Math.round(12 * panel.visualScale)
                                    }
                                    Row {
                                        spacing: 6
                                        Label {
                                            text: qsTr("Duração (ms)")
                                            color: panel.mutedColor
                                            font.pixelSize: Math.round(11 * panel.visualScale)
                                            height: panel.minimumInteractiveTarget
                                            verticalAlignment: Text.AlignVCenter
                                        }
                                        AuthRangeSpinBox {
                                            objectName: "motionClipDuration_" + clipRow.index
                                            visible: clipRow.modelData.state !== undefined
                                            Accessible.name: qsTr("Duração do clip") + " " + (clipRow.index + 1)
                                            rangeMinimum: Number((panel.editorMotionSchema.duration || {}).minimum || 0)
                                            rangeMaximum: Number((panel.editorMotionSchema.duration || {}).maximum || 2000)
                                            rangeStep: Number((panel.editorMotionSchema.duration || {}).step || 1)
                                            rangeDecimals: 0
                                            fieldName: qsTr("Duração")
                                            requestedImplicitWidth: 72
                                            declaredValue: Number(clipRow.modelData.duration)
                                            onValueCommitted: function(nextValue) {
                                                panel.editMotion("set_clip", panel.motionTimelineName,
                                                    {index: clipRow.index, field: "duration", value: nextValue})
                                            }
                                        }
                                    }
                                    AuthButton {
                                        objectName: "motionClipUp_" + clipRow.index
                                        text: "↑"
                                        requestedImplicitWidth: 44
                                        enabled: clipRow.index > 0
                                        Accessible.name: qsTr("Mover clip para cima") + " " + (clipRow.index + 1)
                                        onClicked: panel.editMotion("move_clip", panel.motionTimelineName,
                                            {index: clipRow.index, value: clipRow.index - 1})
                                    }
                                    AuthButton {
                                        objectName: "motionClipDown_" + clipRow.index
                                        text: "↓"
                                        requestedImplicitWidth: 44
                                        enabled: clipRow.index < motionClipRepeater.count - 1
                                        Accessible.name: qsTr("Mover clip para baixo") + " " + (clipRow.index + 1)
                                        onClicked: panel.editMotion("move_clip", panel.motionTimelineName,
                                            {index: clipRow.index, value: clipRow.index + 1})
                                    }
                                    AuthButton {
                                        objectName: "motionClipRemove_" + clipRow.index
                                        text: qsTr("Remover")
                                        requestedImplicitHeight: 40
                                        Accessible.name: qsTr("Remover clip") + " " + (clipRow.index + 1)
                                        onClicked: panel.editMotion("remove_clip", panel.motionTimelineName, {index: clipRow.index})
                                    }
                                }
                            }
                        }
                    }

                    Rectangle {
                        id: editSectionBindings
                        objectName: "bindingInspector"
                        visible: panel.editorSessionId !== "" && !panel.editorReadOnly
                        color: panel.surfaceColor
                        radius: 8
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: tokenScroll.availableWidth
                        implicitHeight: visible ? bindingColumn.implicitHeight + 24 : 0
                        border.color: panel.borderColor
                        border.width: 1

                        ColumnLayout {
                            id: bindingColumn
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            readonly property var layouts: ((panel.editorDeclared.sceneLayouts || {}).layouts) || ({})
                            readonly property var layoutNames: Object.keys(layouts)
                            readonly property var template: (layouts[panel.bindingLayoutName] || {}).template || ({})
                            readonly property var boundProps: {
                                var props = template.properties || {}
                                return Object.keys(props).filter(function(k) {
                                    return typeof props[k] === "object" && props[k] !== null && props[k].binding !== undefined
                                })
                            }
                            onLayoutNamesChanged: {
                                if (layoutNames.length > 0 && layoutNames.indexOf(panel.bindingLayoutName) < 0)
                                    panel.bindingLayoutName = layoutNames[0]
                            }
                            Label {
                                text: qsTr("Bindings de layout — metadados públicos")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Label { text: qsTr("Master preservado · compartilhado entre temas"); color: panel.textColor; Layout.fillWidth: true; wrapMode: Text.WordWrap }
                            Flow {
                                Layout.fillWidth: true
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    id: masterSlot
                                    objectName: "nativeMasterSlot"
                                    model: ["logo", "background", "sidebar"]
                                    Accessible.name: qsTr("Papel da imagem no tema")
                                }
                                AuthField { width: Math.min(implicitWidth, parent.width)
                                    id: masterLicense
                                    objectName: "nativeMasterLicense"
                                    placeholderText: qsTr("Licença da imagem")
                                    Accessible.name: qsTr("Licença do master preservado")
                                }
                                AuthField { width: Math.min(implicitWidth, parent.width)
                                    id: masterOrigin
                                    objectName: "nativeMasterOrigin"
                                    placeholderText: qsTr("Origem da imagem")
                                    Accessible.name: qsTr("Origem do master preservado")
                                }
                                AuthField { width: Math.min(implicitWidth, parent.width)
                                    id: masterAttribution
                                    objectName: "nativeMasterAttribution"
                                    placeholderText: qsTr("Crédito da imagem")
                                    Accessible.name: qsTr("Crédito do master preservado")
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMasterImport"
                                    text: qsTr("Escolher imagem original")
                                    enabled: masterLicense.text.trim() !== ""
                                    onClicked: nativeMasterDialog.open()
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMasterRefresh"
                                    text: qsTr("Consultar biblioteca")
                                    onClicked: panel.requestEditorMutation("theme.editor.sources", {sessionId: panel.editorSessionId}, function(r) { panel.nativeSources = r.sources || [] })
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    id: masterPicker
                                    objectName: "nativeMasterPicker"
                                    Accessible.description: currentText
                                    ToolTip.visible: hovered || activeFocus
                                    ToolTip.text: currentText
                                    model: panel.nativeSources.map(function(s) { return s.filename + " · " + s.width + "×" + s.height + " · " + s.provenance.license })
                                    Accessible.name: qsTr("Master da biblioteca canônica")
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMasterBind"
                                    text: qsTr("Usar master")
                                    enabled: masterPicker.currentIndex >= 0 && panel.nativeSources.length > 0
                                    onClicked: panel.requestEditorMutation("theme.editor.set-source", {sessionId: panel.editorSessionId, slot: masterSlot.currentText, digest: panel.nativeSources[masterPicker.currentIndex].digest})
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMasterAssignGame"
                                    text: qsTr("Associar imagem a jogo")
                                    enabled: masterPicker.currentIndex >= 0
                                        && masterPicker.currentIndex < panel.nativeSources.length
                                        && panel.nativeSources[masterPicker.currentIndex].available === true
                                    Accessible.description: enabled ? "" : qsTr("Escolha uma imagem preservada disponível.")
                                    onClicked: sourceAssignmentDialog.begin(panel.nativeSources[masterPicker.currentIndex])
                                }
                            }
                            Label { text: qsTr("Composição nativa"); color: panel.textColor }
                            Flow {
                                Layout.fillWidth: true
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                AuthField { width: Math.min(implicitWidth, parent.width)
                                    id: nativeLayoutName
                                    objectName: "nativeLayoutName"
                                    placeholderText: qsTr("Nome da composição")
                                    Accessible.name: qsTr("Nome da composição nativa")
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    id: nativeLayoutKind
                                    objectName: "nativeLayoutKind"
                                    model: ["wheel", "grid", "list", "coverFlow", "carousel", "flow", "stack"]
                                    Accessible.name: qsTr("Organização dos itens")
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    id: nativeTemplateKind
                                    objectName: "nativeTemplateKind"
                                    model: ["image", "text", "badge"]
                                    Accessible.name: qsTr("Tipo dos itens")
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeLayoutCreate"
                                    text: qsTr("Criar composição")
                                    onClicked: {
                                        const layoutId = nativeLayoutName.text
                                        panel.requestEditorMutation("theme.editor.create-layout", {sessionId: panel.editorSessionId, layoutId: layoutId, kind: nativeLayoutKind.currentText, templateKind: nativeTemplateKind.currentText}, function(result) {
                                            panel._applyEditorResult(result)
                                            panel.bindingLayoutName = layoutId
                                        })
                                    }
                                }
                            }
                            Flow {
                                visible: bindingColumn.layoutNames.length > 0
                                Layout.fillWidth: true
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeLayoutPicker"
                                    model: bindingColumn.layoutNames
                                    currentIndex: model.indexOf(panel.bindingLayoutName)
                                    Accessible.name: qsTr("Composição em edição")
                                    onActivated: panel.bindingLayoutName = currentText
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeLayoutNormalRecipe"
                                    model: [""].concat(Object.keys(panel.assetRecipeRecipes))
                                    currentIndex: Math.max(0, model.indexOf(((bindingColumn.layouts[panel.bindingLayoutName] || {}).imageRecipes || {}).normal || ""))
                                    displayText: currentText || qsTr("Laterais: fonte original")
                                    Accessible.name: qsTr("Receita dos itens laterais")
                                    onActivated: panel.setNativeLayoutField("imageRecipes.normal", currentText || null)
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeLayoutFocusRecipe"
                                    model: [""].concat(Object.keys(panel.assetRecipeRecipes))
                                    currentIndex: Math.max(0, model.indexOf(((bindingColumn.layouts[panel.bindingLayoutName] || {}).imageRecipes || {}).focused || ""))
                                    displayText: currentText || qsTr("Centro: fonte original")
                                    Accessible.name: qsTr("Receita do item central")
                                    onActivated: panel.setNativeLayoutField("imageRecipes.focused", currentText || null)
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    id: nativeMediaRole
                                    objectName: "nativeLayoutMediaRole"
                                    model: panel.nativeMediaRoleOptions
                                    textRole: "label"
                                    valueRole: "value"
                                    currentIndex: model.findIndex(function(option) { return option.value === panel.nativeMediaRoleValue })
                                    onActivated: panel.nativeMediaRoleValue = String(currentValue)
                                    Accessible.name: qsTr("Fonte de imagem a aplicar")
                                }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeLayoutMediaApply"
                                    text: qsTr("Definir fonte")
                                    enabled: nativeMediaRole.currentIndex >= 0
                                    onClicked: {
                                        const role = String(nativeMediaRole.currentValue)
                                        if (role.startsWith("master:"))
                                            panel.setNativeLayoutField("template.properties.source", "asset:" + role.slice(7))
                                        else
                                            panel.requestEditorMutation("theme.editor.edit-binding", {sessionId: panel.editorSessionId, layoutId: panel.bindingLayoutName, prop: "source", binding: "item." + role, fallback: ""})
                                    }
                                }
                            }
                            Repeater {
                                model: bindingColumn.layoutNames.length ? [
                                    {field: "selected", label: qsTr("Seleção"), low: 0, high: 127, step: 1},
                                    {field: "item.width", label: qsTr("Largura"), low: 1, high: 2048, step: 1},
                                    {field: "item.height", label: qsTr("Altura"), low: 1, high: 2048, step: 1},
                                    {field: "gap", label: qsTr("Espaçamento"), low: 0, high: 256, step: 1},
                                    {field: "highlight.scale", label: qsTr("Escala central"), low: 0.5, high: 2, step: 0.05},
                                    {field: "offset.minScale", label: qsTr("Escala mínima lateral"), low: 0.25, high: 1, step: 0.05}
                                ] : []
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    Label { text: modelData.label; color: panel.mutedColor; Layout.fillWidth: true }
                                    AuthRangeSpinBox {
                                        objectName: "nativeLayout_" + modelData.field.replace(/\./g, "_")
                                        fieldName: modelData.label
                                        Accessible.name: modelData.label
                                        rangeMinimum: modelData.low
                                        rangeMaximum: modelData.high
                                        rangeStep: modelData.step
                                        rangeDecimals: modelData.step < 1 ? 2 : 0
                                        declaredValue: panel.nativeLayoutValue(modelData.field, modelData.field === "offset.minScale" ? 0.7 : modelData.field === "highlight.scale" ? 1 : 0)
                                        onValueCommitted: function(value) { panel.setNativeLayoutField(modelData.field, value) }
                                    }
                                }
                            }
                            Label { text: qsTr("Entrada, saída e movimento"); color: panel.textColor }
                            Flow {
                                Layout.fillWidth: true
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                AuthCombo { width: Math.min(implicitWidth, parent.width); id: nativeMotionEvent; objectName: "nativeMotionEvent"; model: ["enter", "exit", "move"]; Accessible.name: qsTr("Evento da transição") }
                                AuthCombo { width: Math.min(implicitWidth, parent.width); id: nativeMotionFrom; objectName: "nativeMotionFrom"; model: panel.motionStateOptions; Accessible.name: qsTr("Estado inicial") }
                                AuthCombo { width: Math.min(implicitWidth, parent.width); id: nativeMotionTo; objectName: "nativeMotionTo"; model: panel.motionStateOptions; currentIndex: 1; Accessible.name: qsTr("Estado final") }
                                AuthRangeSpinBox { width: Math.min(implicitWidth, parent.width); id: nativeMotionDuration; objectName: "nativeMotionDuration"; fieldName: qsTr("Duração em milissegundos"); rangeMinimum: 0; rangeMaximum: 2000; rangeStep: 1; rangeDecimals: 0; declaredValue: 240; property int chosen: 240; onValueCommitted: function(value) { chosen = value } }
                                AuthCombo { width: Math.min(implicitWidth, parent.width); id: nativeMotionEasing; objectName: "nativeMotionEasing"; model: panel.editorMotionSchema.easings || ["linear", "quadOut", "cubicOut"]; Accessible.name: qsTr("Curva da transição") }
                                AuthButton { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMotionApply"
                                    text: qsTr("Aplicar transição")
                                    enabled: panel.bindingLayoutName !== ""
                                    onClicked: {
                                        const name = "layout" + nativeMotionEvent.currentText
                                        panel.editMotion("set_transition", name, {value: {from: nativeMotionFrom.currentText, to: nativeMotionTo.currentText, duration: nativeMotionDuration.chosen, easing: nativeMotionEasing.currentText}})
                                        panel.setNativeLayoutField("motion." + nativeMotionEvent.currentText, name)
                                    }
                                }
                                AuthCombo { width: Math.min(implicitWidth, parent.width)
                                    objectName: "nativeMotionInterruption"
                                    model: ["retarget", "snap"]
                                    Accessible.name: qsTr("Interrupção durante navegação rápida")
                                    currentIndex: model.indexOf(panel.nativeLayoutValue("motion.interruption", "retarget"))
                                    onActivated: panel.setNativeLayoutField("motion.interruption", currentText)
                                }
                            }
                            Label {
                                objectName: "bindingEmpty"
                                visible: bindingColumn.layoutNames.length === 0
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                text: qsTr("Crie uma composição para organizar itens e ligar imagens ou metadados públicos.")
                                color: panel.mutedColor
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Flow {
                                visible: bindingColumn.layoutNames.length > 0
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.preferredWidth: bindingColumn.width
                                Layout.maximumWidth: bindingColumn.width
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                AuthCombo {
                                    objectName: "bindingLayout"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Layout")
                                    model: bindingColumn.layoutNames
                                    currentIndex: bindingColumn.layoutNames.indexOf(panel.bindingLayoutName)
                                    onActivated: panel.bindingLayoutName = currentText
                                }
                                AuthCombo {
                                    id: bindingPropCombo
                                    objectName: "bindingProp"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Propriedade")
                                    model: bindingColumn.boundProps
                                    onModelChanged: if (count > 0 && panel.bindingPropName === "") panel.bindingPropName = textAt(0)
                                    onActivated: panel.bindingPropName = currentText
                                    onCountChanged: if (count > 0 && bindingColumn.boundProps.indexOf(panel.bindingPropName) < 0) panel.bindingPropName = textAt(0)
                                }
                                AuthCombo {
                                    id: bindingFieldCombo
                                    objectName: "bindingField"
                                    requestedImplicitHeight: 40
                                    Accessible.name: qsTr("Metadado")
                                    model: panel.bindingPropName === "source"
                                        ? Object.keys(panel.editorBindingSchema.mediaFields || ({})).filter(function(field) { return panel.editorBindingSchema.mediaFields[field] === "image" })
                                        : ["title", "year", "developer", "publisher", "genre", "description", "rating", "players", "region", "language", "series"]
                                }
                                AuthField {
                                    id: bindingFallbackField
                                    objectName: "bindingFallback"
                                    requestedImplicitHeight: 40
                                    requestedImplicitWidth: 140
                                    placeholderText: qsTr("valor se ausente")
                                    Accessible.name: qsTr("Valor alternativo")
                                }
                                AuthButton {
                                    objectName: "bindingApply"
                                    requestedImplicitHeight: 40
                                    text: qsTr("Ligar")
                                    Accessible.name: qsTr("Ligar propriedade ao metadado")
                                    onClicked: panel.editBinding("item." + bindingFieldCombo.currentText, bindingFallbackField.text)
                                }
                                AuthButton {
                                    objectName: "bindingClear"
                                    requestedImplicitHeight: 40
                                    text: qsTr("Remover binding")
                                    Accessible.name: qsTr("Remover binding e usar valor fixo")
                                    onClicked: panel.editBinding(null, bindingFallbackField.text)
                                }
                            }
                            Repeater {
                                model: panel.authoringRevision < 0 ? [] : bindingColumn.boundProps
                                delegate: Label {
                                    required property string modelData
                                    objectName: "bindingCurrent_" + modelData
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: modelData + " ← " + bindingColumn.template.properties[modelData].binding
                                    color: panel.textColor
                                    font.pixelSize: Math.round(12 * panel.visualScale)
                                }
                            }
                        }
                    }

                    Item { Layout.minimumHeight: 40 }
                }
            }

            // RIGHT: live preview
            ScrollView {
                id: livePreviewScroll
                Layout.fillHeight: true
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.maximumWidth: Math.max(0,
                    panel.width - parent.x - x - 16)
                visible: !panel.compactLayout || compactPaneTabs.currentIndex === 1
                clip: true
                contentWidth: availableWidth
                contentHeight: livePreviewContent.implicitHeight + 48

                background: Rectangle {
                    color: panel._previewBridge.background
                }

                ColumnLayout {
                    id: livePreviewContent
                    x: 24
                    y: 24
                    width: Math.max(0, livePreviewScroll.availableWidth - 48)
                    spacing: 12

                    Label {
                        text: qsTr("Pré-visualização")
                        color: panel._previewBridge.textMuted
                        font.pixelSize: Math.round(12 * panel.visualScale)
                    }

                    Rectangle {
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: 180
                        border.color: panel._previewBridge.border
                        border.width: 1

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 16
                            spacing: 8

                            Label {
                                text: qsTr("Aparência do tema")
                                color: panel._previewBridge.text
                                font.pixelSize: Math.round(18 * panel.visualScale)
                                font.weight: Font.Bold
                            }

                            Label {
                                text: qsTr("Esta é uma amostra de como o tema ficará na interface.")
                                color: panel._previewBridge.textMuted
                                font.pixelSize: Math.round(13 * panel.visualScale)
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }

                            RowLayout {
                                spacing: 8
                                Rectangle {
                                    color: panel._previewBridge.accent
                                    radius: 6
                                    implicitWidth: 100
                                    implicitHeight: 32
                                    Label {
                                        anchors.centerIn: parent
                                        text: qsTr("Botão")
                                        color: "#071019"
                                        font.pixelSize: Math.round(13 * panel.visualScale)
                                        font.weight: Font.Medium
                                    }
                                }
                                Rectangle {
                                    color: panel._previewBridge.success
                                    radius: 6
                                    implicitWidth: 80
                                    implicitHeight: 32
                                    Label {
                                        anchors.centerIn: parent
                                        text: qsTr("Sucesso")
                                        color: "#071019"
                                        font.pixelSize: Math.round(13 * panel.visualScale)
                                    }
                                }
                                Rectangle {
                                    color: panel._previewBridge.warning
                                    radius: 6
                                    implicitWidth: 90
                                    implicitHeight: 32
                                    Label {
                                        anchors.centerIn: parent
                                        text: qsTr("Aviso")
                                        color: "#071019"
                                        font.pixelSize: Math.round(13 * panel.visualScale)
                                    }
                                }
                                Rectangle {
                                    color: panel._previewBridge.danger
                                    radius: 6
                                    implicitWidth: 80
                                    implicitHeight: 32
                                    Label {
                                        anchors.centerIn: parent
                                        text: qsTr("Erro")
                                        color: "#071019"
                                        font.pixelSize: Math.round(13 * panel.visualScale)
                                    }
                                }
                            }

                            Rectangle {
                                color: panel._previewBridge.surfaceRaised
                                radius: panel._previewBridge.radiusSmall
                                Layout.fillWidth: true
                                implicitHeight: 40
                                border.color: panel._previewBridge.border
                                border.width: 1
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    spacing: 8
                                    Rectangle {
                                        implicitWidth: 12
                                        implicitHeight: 12
                                        radius: 6
                                        color: panel._previewBridge.accent
                                    }
                                    Label {
                                        text: qsTr("Superfície elevada com borda")
                                        color: panel._previewBridge.text
                                        font.pixelSize: Math.round(12 * panel.visualScale)
                                        Layout.fillWidth: true
                                        elide: Text.ElideRight
                                    }
                                    Label {
                                        text: qsTr("muted")
                                        color: panel._previewBridge.textMuted
                                        font.pixelSize: Math.round(11 * panel.visualScale)
                                    }
                                }
                            }
                        }
                    }

                    Rectangle {
                        visible: panel.editorDiagnosticsActive
                        objectName: "editorDiagnosticsBanner"
                        color: panel.amberColor
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? 40 : 0
                        Label {
                            anchors.fill: parent
                            anchors.margins: 10
                            text: panel.editorDiagnosticCode
                            color: "#1a1a1a"
                            font.pixelSize: Math.round(12 * panel.visualScale)
                            elide: Text.ElideRight
                        }
                    }

                    Rectangle {
                        visible: panel.editorSessionId !== ""
                        // Os controles desta seção usavam a paleta do estilo do sistema e
                        // destoavam do cartão; passam a herdar as cores do tema em edição.
                        palette.window: panel._previewBridge.surface
                        palette.windowText: panel._previewBridge.text
                        palette.base: panel._previewBridge.surfaceRaised
                        palette.text: panel._previewBridge.text
                        palette.button: panel._previewBridge.surfaceRaised
                        palette.buttonText: panel._previewBridge.text
                        palette.placeholderText: panel._previewBridge.textMuted
                        palette.highlight: panel._previewBridge.accent
                        palette.mid: panel._previewBridge.border
                        palette.disabled.buttonText: panel._previewBridge.textDisabled
                        palette.disabled.text: panel._previewBridge.textDisabled
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.maximumWidth: parent.width
                        implicitHeight: visible ? assetRecipeColumn.implicitHeight + 28 : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        ColumnLayout {
                            id: assetRecipeColumn
                            anchors.fill: parent
                            anchors.margins: 14
                            spacing: 8

                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                Label {
                                    text: qsTr("Receitas de asset · variantes declarativas")
                                    color: panel._previewBridge.text
                                    font.pixelSize: Math.round(14 * panel.visualScale)
                                    font.weight: Font.Medium
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }
                                ComboBox {
                                    id: assetRecipePicker
                                    objectName: "assetRecipePicker"
                                    visible: panel.assetRecipeEditorActive
                                    model: Object.keys(panel.assetRecipeRecipes)
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipeSelection))
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.maximumWidth: parent.width
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Variante do asset")
                                    onActivated: function(index) {
                                        panel.assetRecipeSelection = model[index]
                                        panel.assetRecipeNodeIndex = 0
                                        panel._syncAssetRecipeSelection()
                                    }
                                }
                                Label {
                                    visible: !panel.assetRecipeEditorActive
                                    text: qsTr("Inicie o livro usando um asset existente.")
                                    color: panel._previewBridge.textMuted
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }
                            }

                            RowLayout {
                                visible: panel.assetRecipeCanInitialize
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                ComboBox {
                                    objectName: "assetRecipeSourceSlotPicker"
                                    model: panel.assetRecipeAvailableSlots
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipeNewSourceSlot))
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Asset-fonte das receitas")
                                    onActivated: function(index) {
                                        panel.assetRecipeNewSourceSlot = model[index]
                                    }
                                    Component.onCompleted: {
                                        if (!panel.assetRecipeNewSourceSlot && count > 0)
                                            panel.assetRecipeNewSourceSlot = model[0]
                                    }
                                }
                                Button {
                                    objectName: "assetRecipeInitializeButton"
                                    text: qsTr("Iniciar receitas")
                                    enabled: !panel.editorReadOnly && panel.assetRecipeNewSourceSlot !== ""
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: text
                                    onClicked: panel.editAssetRecipe("initialize", {
                                        sourceSlot: panel.assetRecipeNewSourceSlot
                                    })
                                }
                            }

                            RowLayout {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                TextField {
                                    objectName: "assetRecipeNewNameField"
                                    text: panel.assetRecipeNewName
                                    enabled: !panel.editorReadOnly
                                    placeholderText: qsTr("Nome da nova variante")
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Nome da nova variante")
                                    onTextChanged: panel.assetRecipeNewName = text.trim()
                                }
                                Button {
                                    objectName: "assetRecipeCreateRecipeButton"
                                    text: qsTr("Criar variante")
                                    enabled: !panel.editorReadOnly && panel.assetRecipeNewName !== ""
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: text
                                    onClicked: panel.editAssetRecipe("create-recipe", {
                                        name: panel.assetRecipeNewName
                                    })
                                }
                                Button {
                                    objectName: "assetRecipeRemoveRecipeButton"
                                    text: qsTr("Remover")
                                    enabled: !panel.editorReadOnly
                                        && Object.keys(panel.assetRecipeRecipes).length > 1
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Remover variante selecionada")
                                    onClicked: panel.editAssetRecipe("remove-recipe", {
                                        recipe: panel.assetRecipeSelection
                                    })
                                }
                            }

                            RowLayout {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                Label {
                                    text: qsTr("Alternativa")
                                    color: panel._previewBridge.textMuted
                                }
                                ComboBox {
                                    objectName: "assetRecipeFallbackProfilePicker"
                                    model: Object.keys(panel.assetRecipeRecipes)
                                    currentIndex: Math.max(0, model.indexOf(
                                        panel.assetRecipeProfiles.fallback
                                            || (panel.assetRecipeRecipes.original
                                                ? "original" : model[0])))
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    enabled: !panel.editorReadOnly
                                    Accessible.name: qsTr("Variante fallback do perfil")
                                    onActivated: function(index) {
                                        panel.editAssetRecipe("set-profile", {
                                            profileType: "fallback", recipe: model[index]
                                        })
                                    }
                                }
                            }

                            RowLayout {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                Label {
                                    text: qsTr("Nível gráfico")
                                    color: panel._previewBridge.textMuted
                                }
                                ComboBox {
                                    objectName: "assetRecipeTierProfilePicker"
                                    model: panel.editorAssetRecipeSchema.performanceTiers || []
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipeProfileTier))
                                    Layout.minimumWidth: 132
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    enabled: !panel.editorReadOnly
                                    Accessible.name: qsTr("Tier de desempenho para editar")
                                    onActivated: function(index) {
                                        panel.assetRecipeProfileTier = model[index]
                                    }
                                }
                                ComboBox {
                                    objectName: "assetRecipeTierVariantPicker"
                                    model: [qsTr("Herdar fallback")]
                                        .concat(Object.keys(panel.assetRecipeRecipes))
                                    currentIndex: {
                                        const assigned = panel.assetRecipeProfiles.tiers
                                            ? panel.assetRecipeProfiles.tiers[panel.assetRecipeProfileTier]
                                            : ""
                                        return assigned ? Math.max(1, model.indexOf(assigned)) : 0
                                    }
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    enabled: !panel.editorReadOnly
                                    Accessible.name: qsTr("Variante do tier selecionado")
                                    onActivated: function(index) {
                                        if (index === 0) {
                                            panel.editAssetRecipe("clear-tier-profile", {
                                                tier: panel.assetRecipeProfileTier
                                            })
                                        } else {
                                            panel.editAssetRecipe("set-profile", {
                                                profileType: "tier",
                                                tier: panel.assetRecipeProfileTier,
                                                recipe: Object.keys(panel.assetRecipeRecipes)[index - 1]
                                            })
                                        }
                                    }
                                }
                            }

                            ColumnLayout {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                spacing: 6
                                Label {
                                    text: qsTr("Breakpoints de resolução · prioridade maior vence")
                                    color: panel._previewBridge.textMuted
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.maximumWidth: assetRecipeColumn.width
                                    ComboBox {
                                        objectName: "assetRecipeBreakpointPicker"
                                        model: [qsTr("Novo breakpoint")].concat(
                                            panel.assetRecipeBreakpoints.map(function(entry) {
                                                return String(entry.id)
                                            }))
                                        currentIndex: panel.assetRecipeBreakpointIndex + 1
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Breakpoint de resolução")
                                        onActivated: function(index) {
                                            panel.selectAssetRecipeBreakpoint(index - 1)
                                        }
                                    }
                                    TextField {
                                        objectName: "assetRecipeBreakpointId"
                                        text: panel.assetRecipeBreakpointId
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("id do breakpoint")
                                        Layout.minimumWidth: 148
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("ID do breakpoint")
                                        onTextChanged: panel.assetRecipeBreakpointId = text.trim()
                                    }
                                    ComboBox {
                                        objectName: "assetRecipeBreakpointRecipePicker"
                                        model: Object.keys(panel.assetRecipeRecipes)
                                        currentIndex: Math.max(0, model.indexOf(
                                            panel.assetRecipeBreakpointRecipe))
                                        Layout.fillWidth: true
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        enabled: !panel.editorReadOnly
                                        Accessible.name: qsTr("Variante para este breakpoint")
                                        onActivated: function(index) {
                                            panel.assetRecipeBreakpointRecipe = model[index]
                                        }
                                    }
                                    TextField {
                                        objectName: "assetRecipeBreakpointPriority"
                                        text: panel.assetRecipeBreakpointPriority
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("prioridade")
                                        Layout.minimumWidth: 104
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Prioridade do breakpoint")
                                        validator: IntValidator { bottom: -1000; top: 1000 }
                                        onTextChanged: panel.assetRecipeBreakpointPriority = text
                                    }
                                }
                                Flow {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.maximumWidth: assetRecipeColumn.width
                                    Layout.preferredWidth: assetRecipeColumn.width
                                    spacing: 8
                                    TextField {
                                        objectName: "assetRecipeBreakpointMinWidth"
                                        text: panel.assetRecipeBreakpointMinWidth
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("largura mínima")
                                        width: 130
                                        height: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Largura mínima em pixels")
                                        validator: IntValidator { bottom: 1; top: 8192 }
                                        onTextChanged: panel.assetRecipeBreakpointMinWidth = text
                                    }
                                    TextField {
                                        objectName: "assetRecipeBreakpointMaxWidth"
                                        text: panel.assetRecipeBreakpointMaxWidth
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("largura máxima")
                                        width: 130
                                        height: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Largura máxima em pixels")
                                        validator: IntValidator { bottom: 1; top: 8192 }
                                        onTextChanged: panel.assetRecipeBreakpointMaxWidth = text
                                    }
                                    TextField {
                                        objectName: "assetRecipeBreakpointMinHeight"
                                        text: panel.assetRecipeBreakpointMinHeight
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("altura mínima")
                                        width: 130
                                        height: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Altura mínima em pixels")
                                        validator: IntValidator { bottom: 1; top: 8192 }
                                        onTextChanged: panel.assetRecipeBreakpointMinHeight = text
                                    }
                                    TextField {
                                        objectName: "assetRecipeBreakpointMaxHeight"
                                        text: panel.assetRecipeBreakpointMaxHeight
                                        enabled: !panel.editorReadOnly
                                        placeholderText: qsTr("altura máxima")
                                        width: 130
                                        height: panel.minimumInteractiveTarget
                                        Accessible.name: qsTr("Altura máxima em pixels")
                                        validator: IntValidator { bottom: 1; top: 8192 }
                                        onTextChanged: panel.assetRecipeBreakpointMaxHeight = text
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    Layout.maximumWidth: assetRecipeColumn.width
                                    Button {
                                        objectName: "assetRecipeBreakpointSaveButton"
                                        text: qsTr("Salvar breakpoint")
                                        enabled: !panel.editorReadOnly
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        Accessible.name: text
                                        onClicked: panel.saveAssetRecipeBreakpoint()
                                    }
                                    Button {
                                        objectName: "assetRecipeBreakpointRemoveButton"
                                        text: qsTr("Remover breakpoint")
                                        enabled: !panel.editorReadOnly
                                            && panel.assetRecipeBreakpointIndex >= 0
                                        Layout.minimumHeight: panel.minimumInteractiveTarget
                                        Accessible.name: text
                                        onClicked: panel.editAssetRecipe("remove-breakpoint", {
                                            breakpointId: panel.assetRecipeBreakpointId
                                        })
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                            }

                            Flow {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                Layout.preferredWidth: assetRecipeColumn.width
                                Layout.preferredHeight: childrenRect.height
                                spacing: 8
                                CheckBox {
                                    objectName: "assetRecipeProfilePreviewToggle"
                                    text: qsTr("Testar perfil")
                                    checked: panel.assetRecipeProfilePreviewActive
                                    enabled: !panel.editorReadOnly
                                    height: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Usar tier e resolução escolhidos no preview")
                                    onToggled: panel.requestAssetRecipeProfilePreview(checked)
                                }
                                ComboBox {
                                    objectName: "assetRecipePreviewTier"
                                    model: panel.editorAssetRecipeSchema.performanceTiers || []
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipePreviewTier))
                                    width: 132
                                    height: panel.minimumInteractiveTarget
                                    enabled: !panel.editorReadOnly
                                    Accessible.name: qsTr("Tier do preview")
                                    onActivated: function(index) {
                                        panel.assetRecipePreviewTier = model[index]
                                    }
                                }
                                TextField {
                                    objectName: "assetRecipePreviewWidth"
                                    text: panel.assetRecipePreviewWidth
                                    enabled: !panel.editorReadOnly
                                    width: 112
                                    height: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Largura do preview em pixels")
                                    validator: IntValidator { bottom: 1; top: 8192 }
                                    onTextChanged: panel.assetRecipePreviewWidth = text
                                }
                                TextField {
                                    objectName: "assetRecipePreviewHeight"
                                    text: panel.assetRecipePreviewHeight
                                    enabled: !panel.editorReadOnly
                                    width: 112
                                    height: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Altura do preview em pixels")
                                    validator: IntValidator { bottom: 1; top: 8192 }
                                    onTextChanged: panel.assetRecipePreviewHeight = text
                                }
                                Button {
                                    objectName: "assetRecipePreviewTargetButton"
                                    text: qsTr("Atualizar alvo")
                                    enabled: !panel.editorReadOnly
                                    height: panel.minimumInteractiveTarget
                                    Accessible.name: text
                                    onClicked: panel.requestAssetRecipeProfilePreview(true)
                                }
                            }

                            Label {
                                objectName: "assetRecipeProfileSelection"
                                visible: panel.assetRecipeProfilePreviewActive
                                text: panel.assetRecipeResolvedSelection
                                    ? qsTr("Selecionado: %1 · %2 · %3×%4")
                                        .arg(panel.assetRecipeResolvedSelection.recipe)
                                        .arg(panel.assetRecipeResolvedSelection.source)
                                        .arg(panel.assetRecipeResolvedSelection.width || "—")
                                        .arg(panel.assetRecipeResolvedSelection.height || "—")
                                    : qsTr("Nenhum perfil de receita resolvido")
                                color: panel._previewBridge.textMuted
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                            }

                            RowLayout {
                                visible: panel.assetRecipeEditorActive
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                ComboBox {
                                    objectName: "assetRecipeNodePicker"
                                    model: panel.assetRecipeNodes.map(function(node, index) {
                                        return panel.assetRecipeNodeLabel(node, index)
                                    })
                                    currentIndex: Math.max(0, Math.min(
                                        panel.assetRecipeNodeIndex, count - 1))
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Node selecionado da receita")
                                    onActivated: function(index) {
                                        panel.assetRecipeNodeIndex = index
                                        panel._syncAssetRecipeSelection()
                                    }
                                }
                                ComboBox {
                                    objectName: "assetRecipeNodeTypePicker"
                                    model: panel.editorAssetRecipeSchema.nodeTypes || []
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipeNewNodeType))
                                    Layout.minimumWidth: 120
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Tipo do novo node")
                                    onActivated: function(index) {
                                        panel.assetRecipeNewNodeType = model[index]
                                    }
                                }
                                Button {
                                    objectName: "assetRecipeAddNodeButton"
                                    text: qsTr("Adicionar")
                                    enabled: !panel.editorReadOnly && panel.assetRecipeCurrent !== null
                                        && panel.assetRecipeNodes.length
                                            < Number(panel.editorAssetRecipeSchema.maxNodes || 12)
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Adicionar node à receita")
                                    onClicked: panel.editAssetRecipe("add", {
                                        recipe: panel.assetRecipeSelection,
                                        nodeType: panel.assetRecipeNewNodeType,
                                        index: panel.assetRecipeNodes.length
                                    })
                                }
                                Button {
                                    objectName: "assetRecipeRemoveNodeButton"
                                    text: qsTr("Excluir node")
                                    enabled: !panel.editorReadOnly && panel.assetRecipeCurrentNode !== null
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Excluir node da receita")
                                    onClicked: panel.editAssetRecipe("remove", {
                                        recipe: panel.assetRecipeSelection,
                                        index: panel.assetRecipeNodeIndex
                                    })
                                }
                            }

                            RowLayout {
                                visible: panel.assetRecipeEditorActive && panel.assetRecipeCurrentNode !== null
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Layout.maximumWidth: assetRecipeColumn.width
                                Button {
                                    text: qsTr("Subir")
                                    enabled: !panel.editorReadOnly && panel.assetRecipeNodeIndex > 0
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Subir node")
                                    onClicked: panel.editAssetRecipe("move", {
                                        recipe: panel.assetRecipeSelection,
                                        index: panel.assetRecipeNodeIndex,
                                        toIndex: panel.assetRecipeNodeIndex - 1
                                    })
                                }
                                Button {
                                    text: qsTr("Descer")
                                    enabled: !panel.editorReadOnly
                                        && panel.assetRecipeNodeIndex < panel.assetRecipeNodes.length - 1
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Descer node")
                                    onClicked: panel.editAssetRecipe("move", {
                                        recipe: panel.assetRecipeSelection,
                                        index: panel.assetRecipeNodeIndex,
                                        toIndex: panel.assetRecipeNodeIndex + 1
                                    })
                                }
                                ComboBox {
                                    objectName: "assetRecipeFieldPicker"
                                    model: Object.keys(panel.assetRecipeCurrentFields)
                                    currentIndex: Math.max(0, model.indexOf(panel.assetRecipeFieldSelection))
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Parâmetro do node")
                                    onActivated: function(index) {
                                        panel.assetRecipeFieldSelection = model[index]
                                    }
                                }
                                Button {
                                    visible: panel.assetRecipeFieldSpec.kind === "color"
                                    objectName: "assetRecipeColorButton"
                                    text: panel.assetRecipeCurrentNode
                                        ? String(panel.assetRecipeCurrentNode[panel.assetRecipeFieldSelection]) : ""
                                    enabled: !panel.editorReadOnly
                                    Layout.minimumWidth: 112
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Escolher cor para %1")
                                        .arg(panel.assetRecipeFieldSelection)
                                    onClicked: panel.openAssetRecipeColor(
                                        panel.assetRecipeFieldSelection,
                                        panel.assetRecipeCurrentNode[panel.assetRecipeFieldSelection])
                                }
                                ComboBox {
                                    visible: panel.assetRecipeFieldSpec.kind === "choice"
                                    objectName: "assetRecipeChoiceEditor"
                                    model: panel.assetRecipeFieldSpec.choices || []
                                    currentIndex: Math.max(0, model.indexOf(String(panel.assetRecipeCurrentNode
                                        ? panel.assetRecipeCurrentNode[panel.assetRecipeFieldSelection] : "")))
                                    enabled: !panel.editorReadOnly
                                    Layout.minimumWidth: 112
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Valor de %1")
                                        .arg(panel.assetRecipeFieldSelection)
                                    onActivated: function(index) {
                                        panel.editSelectedAssetRecipeField(
                                            panel.assetRecipeFieldSelection, model[index])
                                    }
                                }
                                TextField {
                                    visible: panel.assetRecipeFieldSpec.kind === "number"
                                    objectName: "assetRecipeNumberEditor"
                                    text: panel.assetRecipeCurrentNode
                                        ? String(panel.assetRecipeCurrentNode[panel.assetRecipeFieldSelection]) : ""
                                    enabled: !panel.editorReadOnly
                                    Layout.minimumWidth: 112
                                    Layout.minimumHeight: panel.minimumInteractiveTarget
                                    Accessible.name: qsTr("Valor numérico de %1")
                                        .arg(panel.assetRecipeFieldSelection)
                                    // DoubleValidator segue a locale do sistema: em pt-BR
                                    // recusava "0.5" sem aviso. Aceita "." e "," e
                                    // valida o intervalo da receita ao confirmar.
                                    validator: RegularExpressionValidator {
                                        regularExpression: /^-?\d{0,6}([.,]\d{0,3})?$/
                                    }
                                    onEditingFinished: {
                                        const parsed = Number(text.replace(",", "."))
                                        const low = Number(panel.assetRecipeFieldSpec.minimum || 0)
                                        const high = Number(panel.assetRecipeFieldSpec.maximum || 999)
                                        if (text !== "" && Number.isFinite(parsed)
                                                && parsed >= low && parsed <= high) {
                                            panel.editSelectedAssetRecipeField(
                                                panel.assetRecipeFieldSelection, parsed)
                                            return
                                        }
                                        text = panel.assetRecipeCurrentNode
                                            ? String(panel.assetRecipeCurrentNode[panel.assetRecipeFieldSelection]) : ""
                                        panel.authoringNotice = qsTr("Valor fora do intervalo %1–%2; o valor anterior foi mantido.")
                                            .arg(low).arg(high)
                                    }
                                }
                            }

                            Label {
                                visible: panel.authoringNotice !== ""
                                objectName: "assetRecipeNotice"
                                text: panel.authoringNotice
                                color: panel.amberColor
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                            }

                            AssetRecipePreview {
                                id: assetRecipePreview
                                objectName: "assetRecipePreview"
                                visible: panel.assetRecipePreviewActive
                                Layout.fillWidth: true
                                Layout.preferredHeight: visible ? 112 : 0
                                Layout.margins: 4
                                source: panel.assetRecipeSource
                                recipe: panel.assetRecipePreviewRecipe || ({
                                        "source": panel.assetRecipeBook.sourceSlot || "logo",
                                        "nodes": [], "fallback": "source"
                                    })
                            }

                            Label {
                                visible: panel.assetRecipePreviewActive
                                text: !panel.assetRecipePreviewReady
                                    ? qsTr("Fonte indisponível para preview; receita permanece declarada.")
                                    : assetRecipePreview.fallbackActive
                                        ? qsTr("Efeito indisponível; fonte segura exibida")
                                        : panel.assetRecipeProfilePreviewActive
                                            ? qsTr("Perfil %1 · fonte %2 · %3×%4")
                                                .arg(panel.assetRecipePreviewRecipeName)
                                                .arg(panel.assetRecipeResolvedSelection
                                                    ? panel.assetRecipeResolvedSelection.source : "—")
                                                .arg(panel.assetRecipePreviewWidth)
                                                .arg(panel.assetRecipePreviewHeight)
                                            : qsTr("Fonte real · cache por hash e tier")
                                color: assetRecipePreview.fallbackActive
                                    ? panel.amberColor : panel._previewBridge.textMuted
                                font.pixelSize: Math.round(11 * panel.visualScale)
                                Layout.alignment: Qt.AlignHCenter
                            }
                        }
                    }

                    Rectangle {
                        id: nativeCompositionPreview
                        readonly property var viewport: panel._previewBridge.sceneLayoutPreview.viewport
                            || ({width: 640, height: 360})
                        readonly property real fitScale: Math.min(1, Math.max(0, width - 24) / viewport.width)
                        visible: panel.sceneLayoutPreviewActive
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? nativePreviewTitle.implicitHeight + 36
                            + viewport.height * fitScale : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        Label {
                            id: nativePreviewTitle
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            text: qsTr("Composição nativa · %1 · %2 · prévia %3×%4")
                                .arg(panel.bindingLayoutName)
                                .arg(panel._previewBridge.sceneLayoutPreview.contextSource === "published"
                                    ? qsTr("Dados publicados") : qsTr("Dados de exemplo"))
                                .arg(nativeCompositionPreview.viewport.width)
                                .arg(nativeCompositionPreview.viewport.height)
                            wrapMode: Text.WordWrap
                            color: panel._previewBridge.textMuted
                            font.pixelSize: Math.round(11 * panel.visualScale)
                        }

                        Item {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.top: nativePreviewTitle.bottom
                            anchors.margins: 12
                            clip: true
                            SceneRepeater {
                                id: sceneLayoutRepeater
                                objectName: "sceneLayoutRepeater"
                                x: (parent.width - width * scale) / 2
                                width: nativeCompositionPreview.viewport.width
                                height: nativeCompositionPreview.viewport.height
                                scale: nativeCompositionPreview.fitScale
                                transformOrigin: Item.TopLeft
                                layout: panel.sceneLayoutPreview
                                visualScale: panel.visualScale
                            }
                        }
                    }

                    Label {
                        objectName: "nativeLayoutRenderFeedback"
                        textFormat: Text.PlainText
                        visible: panel.sceneLayoutPreviewActive
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: sceneLayoutRepeater.renderFeedback.map(function(item) {
                            return item.element + ": " + item.state + (item.reason ? " · " + item.reason : "")
                        }).join("\n")
                        color: panel._previewBridge.textMuted
                    }

                    Rectangle {
                        visible: panel.dynamicPalettePreviewActive || panel.glassPreviewActive
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? 96 : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.margins: 12
                            text: qsTr("Paleta extraída · vidro com fallback")
                            color: panel._previewBridge.textMuted
                            font.pixelSize: Math.round(11 * panel.visualScale)
                        }

                        Row {
                            id: paletteSwatches
                            objectName: "paletteSwatches"
                            anchors.left: parent.left
                            anchors.bottom: parent.bottom
                            anchors.margins: 12
                            spacing: 6
                            Repeater {
                                model: panel.dynamicPalettePreviewActive
                                    ? ["accent", "vibrant", "muted", "background", "contrastText"]
                                    : []
                                delegate: Rectangle {
                                    required property string modelData
                                    width: 18
                                    height: 18
                                    radius: 4
                                    color: panel.dynamicPalettePreview[modelData]
                                    border.color: panel._previewBridge.border
                                    border.width: 1
                                }
                            }
                        }

                        GlassPanel {
                            id: glassPreviewPanel
                            objectName: "glassPreviewPanel"
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.margins: 12
                            width: 120
                            height: 48
                            visible: panel.glassPreviewActive
                            panel: panel.glassPreview
                        }
                    }

                    Rectangle {
                        visible: panel.sceneMotionPreviewActive
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? 112 : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.margins: 12
                            text: qsTr("Estados nativos · timeline materializada")
                            color: panel._previewBridge.textMuted
                            font.pixelSize: Math.round(11 * panel.visualScale)
                        }

                        SceneMotionPreview {
                            id: sceneMotionNormal
                            objectName: "sceneMotionNormal"
                            anchors.left: parent.left
                            anchors.bottom: parent.bottom
                            anchors.margins: 12
                            width: 88
                            height: 56
                            motion: panel.sceneMotionPreview
                            stateName: "normal"
                        }

                        SceneMotionPreview {
                            id: sceneMotionFocused
                            objectName: "sceneMotionFocused"
                            anchors.left: sceneMotionNormal.right
                            anchors.leftMargin: 16
                            anchors.bottom: parent.bottom
                            anchors.margins: 12
                            width: 88
                            height: 56
                            motion: panel.sceneMotionPreview
                            stateName: "focused"
                        }
                    }

                    Rectangle {
                        visible: panel.sceneSurfacePreviewActive
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? 112 : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.margins: 12
                            text: qsTr("Saves e OSD por contrato")
                            color: panel._previewBridge.textMuted
                            font.pixelSize: Math.round(11 * panel.visualScale)
                        }

                        SceneSurfacePreview {
                            id: sceneSurfaceRepeater
                            objectName: "sceneSurfaceRepeater"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.top: parent.top
                            anchors.margins: 12
                            anchors.topMargin: 32
                            surfaces: panel.sceneSurfacePreview
                            visualScale: panel.visualScale
                        }
                    }

                    Rectangle {
                        visible: panel.studioGraphActive
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: visible ? 180 : 0
                        border.color: panel._previewBridge.border
                        border.width: 1

                        Label {
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.margins: 12
                            text: qsTr("Theme Studio · árvore e inspector")
                            color: panel._previewBridge.textMuted
                            font.pixelSize: Math.round(11 * panel.visualScale)
                        }

                        ThemeStudioCanvas {
                            id: studioCanvas
                            objectName: "studioCanvas"
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            anchors.top: parent.top
                            anchors.margins: 12
                            anchors.topMargin: 32
                            graph: panel.studioGraph
                            visualScale: panel.visualScale
                            readOnly: panel.editorReadOnly
                            onLayoutEditRequested: function(layoutId, field, value) {
                                panel.editorDirty = true
                                panel.requestEditorMutation("theme.editor.set-layout", {
                                    sessionId: panel.editorSessionId,
                                    layoutId: layoutId,
                                    field: field,
                                    value: value
                                }, function(r) {
                                    if (r.history)
                                        panel.editorHistory = r.history
                                    if (r.preview) {
                                        panel.editorPreviewObject = r.preview
                                        panel.editorTokens = r.preview.resolved || {}
                                    }
                                })
                            }
                            // A mesma cena resolvida que a interface desenha:
                            // o canvas do Studio não recebe uma versão própria.
                            scene: panel._previewBridge.sceneLayoutPreview
                            inspectorTextColor: panel.textColor
                            inspectorMutedColor: panel.mutedColor
                            inspectorSuccessColor: panel.greenColor
                            inspectorWarningColor: panel.amberColor
                        }
                    }

                    // token summary
                    Rectangle {
                        color: panel._previewBridge.surface
                        radius: panel._previewBridge.radiusMedium
                        Layout.fillWidth: true
                        implicitHeight: 80
                        border.color: panel._previewBridge.border
                        border.width: 1

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 14
                            spacing: 4
                            Label {
                                text: qsTr("Tokens ativos")
                                color: panel._previewBridge.textMuted
                                font.pixelSize: Math.round(11 * panel.visualScale)
                            }
                            Label {
                                text: {
                                    var c = panel.editorTokens.color || {}
                                    var g = panel.editorTokens.geometry || {}
                                    var parts = []
                                    if (Object.keys(c).length)
                                        parts.push(Object.keys(c).length + " cores")
                                    if (Object.keys(g).length)
                                        parts.push(Object.keys(g).length + " geometria")
                                    return parts.length ? parts.join(" · ") : qsTr("Padrão")
                                }
                                color: panel._previewBridge.text
                                font.pixelSize: Math.round(13 * panel.visualScale)
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }
                }
            }
        }
    }

    // =====================================================================
    // THEME EXPORT
    // =====================================================================
    FileDialog {
        id: exportDialog
        title: qsTr("Salvar tema exportado")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("Pacote de tema (*.zip)")]
        defaultSuffix: "zip"
        onAccepted: {
            const destination = panel.localPath(selectedFile)
            if (!destination)
                return
            panel.requestEditorMutation("theme.editor.export", {
                "sessionId": panel.editorSessionId,
                "destination": destination
            }, function(response) {
                panel.exportPlan = Object.assign({}, response.plan || {}, {
                    "destination": destination,
                    "filename": response.filename || destination.split("/").pop(),
                    "size": response.size || 0
                })
                exportPreviewDialog.open()
            })
        }
    }

    FileDialog {
        id: nativeMasterDialog
        title: qsTr("Escolher master colorido preservado")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Imagens (*.png *.jpg *.jpeg *.webp *.avif)")]
        onAccepted: panel.requestEditorMutation("theme.editor.preserve-source", {
            sessionId: panel.editorSessionId, slot: masterSlot.currentText,
            source: panel.localPath(selectedFile), license: masterLicense.text.trim(),
            origin: masterOrigin.text.trim(), attribution: masterAttribution.text.trim()
        }, function(result) {
            panel._applyEditorResult(result)
            panel.requestEditorMutation("theme.editor.sources", {sessionId: panel.editorSessionId}, function(r) { panel.nativeSources = r.sources || [] })
        })
    }

    ThemedDialog {
        id: sourceAssignmentDialog
        objectName: "nativeSourceAssignmentDialog"
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        title: qsTr("Associar imagem a jogo")
        modal: true
        width: Math.min(Math.max(panel.width - 32, 1), 620)
        x: (panel.width - width) / 2
        y: Math.max((panel.height - height) / 2, 0)
        standardButtons: Dialog.NoButton
        closePolicy: busy ? Popup.NoAutoClose : Popup.CloseOnEscape

        property var master: null
        property var games: []
        property var roles: []
        property var plan: null
        property string notice: ""
        property bool busy: false
        property int generation: 0
        readonly property string editBlockedReason: busy ? qsTr("Aguarde a resposta da biblioteca.")
            : plan ? qsTr("Confirme a associação ou feche a revisão.")
            : qsTr("Nenhuma opção está disponível.")
        readonly property var filteredGames: {
            const query = assignmentSearch.text.trim().toLocaleLowerCase()
            return games.filter(function(game) {
                return !query || (game.title + " " + game.platformName).toLocaleLowerCase().indexOf(query) >= 0
            })
        }

        function roleLabel(role) {
            switch (role) {
            case "logo": return qsTr("Logotipo")
            case "cover": return qsTr("Capa")
            case "fanart": return qsTr("Arte de fundo")
            case "icon": return qsTr("Ícone")
            case "marquee": return qsTr("Letreiro")
            case "screenshot": return qsTr("Captura de tela")
            default: return ""
            }
        }

        function request(actionId, payload, success) {
            const activeGeneration = generation
            busy = true
            panel.requestEditorMutation(actionId,
                Object.assign({sessionId: panel.editorSessionId}, payload), function(result) {
                    if (generation !== activeGeneration)
                        return
                    busy = false
                    success(result)
                }, function(message) {
                    if (generation !== activeGeneration)
                        return
                    busy = false
                    plan = null
                    notice = String(message)
                })
        }

        function begin(source) {
            master = source
            games = []
            roles = []
            plan = null
            assignmentSearch.text = ""
            notice = qsTr("Consultando jogos…")
            open()
            request("theme.editor.source-assignment.targets", {}, function(result) {
                games = result.games || []
                roles = result.roles || []
                notice = games.length ? "" : qsTr("A biblioteca ainda não tem jogos disponíveis para associar.")
                assignmentSearch.forceActiveFocus()
            })
        }

        function review() {
            const game = filteredGames[assignmentGame.currentIndex]
            const role = roles[assignmentRole.currentIndex]
            if (!game || !role || !master)
                return
            notice = ""
            request("theme.editor.source-assignment.plan", {gameId: game.gameId, platformId: game.platformId,
                role: role, digest: master.digest}, function(result) {
                if (result.status === "unchanged") {
                    notice = qsTr("Esta imagem já está associada ao jogo e ao papel escolhidos.")
                    return
                }
                plan = {gameId: game.gameId, platformId: game.platformId,
                    planId: result.planId, confirmToken: result.confirmToken}
                notice = (result.replacing
                    ? qsTr("Substituir %1 em %2?") : qsTr("Associar %1 a %2?"))
                    .arg(roleLabel(role)).arg(result.title)
                assignmentConfirm.forceActiveFocus()
            })
        }

        onClosed: {
            generation += 1
            busy = false
            plan = null
        }

        Connections {
            target: panel
            function onEditorSessionIdChanged() { sourceAssignmentDialog.close() }
        }

        contentItem: ColumnLayout {
            spacing: 10
            Label {
                Layout.fillWidth: true
                text: sourceAssignmentDialog.master ? sourceAssignmentDialog.master.filename : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: panel.textColor
                font.pixelSize: Math.round(13 * panel.visualScale)
            }
            Label {
                Layout.fillWidth: true
                text: qsTr("A associação é compartilhada pelos temas que usam a imagem do jogo.")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: panel.mutedColor
                font.pixelSize: Math.round(13 * panel.visualScale)
            }
            AuthField {
                id: assignmentSearch
                objectName: "nativeSourceAssignmentSearch"
                Layout.fillWidth: true
                placeholderText: qsTr("Buscar jogo ou plataforma")
                Accessible.name: placeholderText
                enabled: !sourceAssignmentDialog.busy && !sourceAssignmentDialog.plan
                Accessible.description: enabled ? "" : sourceAssignmentDialog.editBlockedReason
            }
            AuthCombo {
                id: assignmentGame
                objectName: "nativeSourceAssignmentGame"
                Layout.fillWidth: true
                model: sourceAssignmentDialog.filteredGames.map(function(game) {
                    return game.title + " · " + game.platformName
                })
                Accessible.name: qsTr("Jogo da biblioteca")
                enabled: count > 0 && !sourceAssignmentDialog.busy && !sourceAssignmentDialog.plan
                Accessible.description: enabled ? "" : sourceAssignmentDialog.editBlockedReason
            }
            AuthCombo {
                id: assignmentRole
                objectName: "nativeSourceAssignmentRole"
                Layout.fillWidth: true
                model: sourceAssignmentDialog.roles.map(sourceAssignmentDialog.roleLabel)
                Accessible.name: qsTr("Papel da imagem no jogo")
                enabled: count > 0 && !sourceAssignmentDialog.busy && !sourceAssignmentDialog.plan
                Accessible.description: enabled ? "" : sourceAssignmentDialog.editBlockedReason
            }
            Label {
                objectName: "nativeSourceAssignmentNotice"
                Layout.fillWidth: true
                text: sourceAssignmentDialog.notice
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: panel.textColor
                font.pixelSize: Math.round(13 * panel.visualScale)
                visible: text.length > 0
                Accessible.name: text
            }
            RowLayout {
                Layout.fillWidth: true
                AuthButton {
                    objectName: "nativeSourceAssignmentClose"
                    Layout.fillWidth: true
                    text: qsTr("Fechar")
                    enabled: !sourceAssignmentDialog.busy
                    Accessible.description: enabled ? "" : sourceAssignmentDialog.editBlockedReason
                    onClicked: sourceAssignmentDialog.close()
                }
                AuthButton {
                    id: assignmentConfirm
                    objectName: "nativeSourceAssignmentConfirm"
                    Layout.fillWidth: true
                    text: sourceAssignmentDialog.plan ? qsTr("Confirmar associação") : qsTr("Revisar associação")
                    enabled: !sourceAssignmentDialog.busy && assignmentGame.currentIndex >= 0
                        && assignmentRole.currentIndex >= 0
                    Accessible.description: enabled ? "" : sourceAssignmentDialog.busy
                        ? sourceAssignmentDialog.editBlockedReason : qsTr("Escolha um jogo e um papel para a imagem.")
                    onClicked: {
                        if (!sourceAssignmentDialog.plan) {
                            sourceAssignmentDialog.review()
                            return
                        }
                        sourceAssignmentDialog.request("theme.editor.source-assignment.apply", sourceAssignmentDialog.plan, function(_result) {
                            sourceAssignmentDialog.plan = null
                            sourceAssignmentDialog.notice = qsTr("Imagem associada. O Histórico permite desfazer a operação.")
                        })
                    }
                }
            }
        }
    }

    FileDialog {
        id: bezelAssetDialog
        title: qsTr("Escolher imagem PNG do bezel")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("Imagens PNG (*.png)")]
        onAccepted: {
            const source = panel.localPath(selectedFile)
            if (!source) {
                panel.authoringNotice = qsTr("O seletor não retornou um arquivo local.")
                panel.authoringRevision += 1
                return
            }
            panel.importRetroarchBezelAsset(source)
        }
    }

    ThemedDialog {
        id: exportPreviewDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        title: qsTr("Revisar exportação do tema")
        modal: true
        width: Math.min(panel.width > 0 ? panel.width - 32 : 720, 620)
        x: panel.width > 0 ? (panel.width - width) / 2 : 0
        y: panel.height > 0 ? Math.max((panel.height - height) / 2, 24) : 24
        standardButtons: Dialog.NoButton

        background: Rectangle {
            color: panel.raisedColor
            radius: 12
            border.color: panel.cyanDarkColor
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("O pacote será gravado somente após a confirmação.")
                color: panel.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            TextArea {
                readOnly: true
                text: panel.exportPlan
                    ? qsTr("Arquivo: %1\nTamanho: %2\nGarantia: %3")
                        .arg(panel.exportPlan.filename || "tema.zip")
                        .arg(Sizes.bytes(panel.exportPlan.size))
                        .arg(panel.exportPlan.rollbackGuarantee || "G-FULL")
                    : ""
                color: panel.textColor
                wrapMode: TextEdit.WrapAnywhere
                Layout.fillWidth: true
                Layout.minimumHeight: 92
                background: Rectangle {
                    color: panel.backgroundColor
                    radius: 8
                    border.color: panel.borderColor
                }
                Accessible.name: qsTr("Prévia da exportação do tema")
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    onClicked: {
                        panel.exportPlan = null
                        exportPreviewDialog.close()
                    }
                }
                Button {
                    text: qsTr("Confirmar exportação")
                    enabled: panel.exportPlan !== null
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    onClicked: panel.confirmExport()
                }
            }
        }
    }

    // =====================================================================
    // DRAFT EXIT CONFIRMATION
    // =====================================================================
    ThemedDialog {
        id: draftExitDialog
        objectName: "themeEditorDraftExitDialog"
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        title: qsTr("Alterações não salvas")
        modal: true
        width: Math.min(panel.width > 0 ? panel.width - 32 : 720, 560)
        x: panel.width > 0 ? (panel.width - width) / 2 : 0
        y: panel.height > 0 ? Math.max((panel.height - height) / 2, 24) : 24
        standardButtons: Dialog.NoButton
        // Escape equivale a Continuar editando; durante o save ninguém fecha por engano.
        closePolicy: panel.editorCloseSaving ? Popup.NoAutoClose : Popup.CloseOnEscape
        onOpened: draftExitContinue.forceActiveFocus()

        background: Rectangle {
            color: panel.raisedColor
            radius: 12
            border.color: panel.cyanDarkColor
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("O tema “%1” tem alterações que ainda não foram salvas.")
                    .arg(panel.editorManifest.name || qsTr("Sem nome"))
                color: panel.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Label {
                objectName: "themeEditorDraftExitNotice"
                visible: text !== ""
                text: panel.editorCloseSaving ? qsTr("Salvando…") : panel.editorCloseNotice
                color: panel.editorCloseSaving ? panel.mutedColor : panel.amberColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                Accessible.name: text
            }
            GridLayout {
                Layout.fillWidth: true
                columns: draftExitDialog.width < 480 ? 1 : 3
                columnSpacing: 12
                rowSpacing: 8
                Button {
                    id: draftExitContinue
                    objectName: "themeEditorDraftContinue"
                    text: qsTr("Continuar editando")
                    enabled: !panel.editorCloseSaving
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 48)
                    Accessible.name: text
                    onClicked: draftExitDialog.close()
                }
                Button {
                    objectName: "themeEditorDraftDiscard"
                    text: qsTr("Descartar")
                    enabled: !panel.editorCloseSaving
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 48)
                    Accessible.name: qsTr("Descartar alterações e fechar")
                    onClicked: panel.discardDraftAndClose()
                }
                Button {
                    objectName: "themeEditorDraftSave"
                    text: qsTr("Salvar")
                    enabled: !panel.editorCloseSaving
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 48)
                    Accessible.name: qsTr("Salvar alterações e fechar")
                    onClicked: panel.saveDraftAndClose()
                }
            }
        }
    }

    // =====================================================================
    // APPLY THEME CONFIRMATION
    // =====================================================================
    ThemedDialog {
        id: applyDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        title: qsTr("Aplicar tema")
        modal: true
        width: Math.min(panel.width > 0 ? panel.width - 32 : 720, 560)
        x: panel.width > 0 ? (panel.width - width) / 2 : 0
        y: panel.height > 0 ? Math.max((panel.height - height) / 2, 24) : 24
        standardButtons: Dialog.NoButton

        background: Rectangle {
            color: panel.raisedColor
            radius: 12
            border.color: panel.cyanDarkColor
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: 14

            Label {
                text: qsTr("Revise o plano antes de ativar o tema. A preferência é gravada com rollback.")
                color: panel.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            ScrollView {
                Layout.fillWidth: true
                Layout.minimumHeight: 120
                Layout.preferredHeight: 160
                clip: true
                TextArea {
                    text: panel.applyPlan ? String(panel.applyPlan.preview || "") : ""
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere
                    color: panel.textColor
                    background: Rectangle {
                        color: panel.backgroundColor
                        radius: 8
                        border.color: panel.borderColor
                    }
                    Accessible.name: qsTr("Prévia da aplicação do tema")
                }
            }

            Label {
                visible: panel.applyPlan && panel.applyPlan.rollbackGuarantee
                text: qsTr("Rollback: %1").arg(
                    panel.applyPlan ? (panel.applyPlan.rollbackGuarantee || "") : "")
                color: panel.mutedColor
                font.pixelSize: Math.round(12 * panel.visualScale)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    Accessible.name: text
                    onClicked: {
                        panel.applyPlan = null
                        applyDialog.close()
                    }
                    background: Rectangle {
                        color: panel.surfaceColor
                        radius: 8
                        border.color: panel.borderColor
                        border.width: 1
                    }
                    contentItem: Label {
                        text: parent.text
                        color: panel.textColor
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
                Button {
                    id: applyConfirmButton
                    objectName: "themeApplyConfirm"
                    text: qsTr("Confirmar aplicação")
                    enabled: panel.applyPlan !== null
                        && panel.applyPlan.planId
                        && panel.applyPlan.confirmToken
                    Layout.fillWidth: true
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    Accessible.name: text
                    onClicked: panel.confirmApply()
                    background: Rectangle {
                        color: parent.enabled ? panel.cyanColor : panel.borderColor
                        radius: 8
                        border.color: parent.activeFocus ? panel.textColor : "transparent"
                        border.width: parent.activeFocus ? 2 : 0
                    }
                    contentItem: Label {
                        text: parent.text
                        color: parent.enabled ? "#071019" : panel.mutedColor
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        font.weight: parent.enabled ? Font.Medium : Font.Normal
                    }
                }
            }
        }
    }

    // =====================================================================
    // CREATE DIALOG
    // =====================================================================
    ThemedDialog {
        id: createDialog
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
        visualScale: panel.visualScale
        title: qsTr("Criar Novo Tema")
        modal: true
        width: Math.min(panel.width > 0 ? panel.width : 800, 420)
        x: panel.width > 0 ? (panel.width - width) / 2 : 0
        y: panel.height > 0 ? Math.max((panel.height - height) / 2, 40) : 40
        standardButtons: Dialog.NoButton

        background: Rectangle {
            color: panel.raisedColor
            radius: 12
            border.color: panel.cyanDarkColor
            border.width: 1
        }

        contentItem: ColumnLayout {
            spacing: 16
            Layout.margins: 20

            Label {
                text: qsTr("Nome do novo tema")
                color: panel.mutedColor
                font.pixelSize: Math.round(12 * panel.visualScale)
            }
            TextField {
                id: createNameField
                placeholderText: qsTr("Meu Tema Personalizado")
                Layout.fillWidth: true
                Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                color: panel.textColor
                background: Rectangle {
                    color: panel.backgroundColor
                    radius: 6
                    border.color: panel.borderColor
                    border.width: 1
                }
                onAccepted: createConfirmButton.clicked()
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Item { Layout.fillWidth: true }
                Button {
                    text: qsTr("Cancelar")
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    Layout.preferredWidth: 120
                    onClicked: createDialog.close()
                    background: Rectangle {
                        color: panel.surfaceColor
                        radius: 8
                        border.color: panel.borderColor
                        border.width: 1
                    }
                    contentItem: Label {
                        text: parent.text
                        color: panel.textColor
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                }
                Button {
                    id: createConfirmButton
                    text: qsTr("Criar")
                    enabled: createNameField.text.trim().length > 0
                    Layout.minimumHeight: Math.max(panel.minimumInteractiveTarget, 44)
                    Layout.preferredWidth: 120
                    onClicked: {
                        const generation = ++panel.editorLoadGeneration
                        panel.requestAction("theme.editor.create",
                            {name: createNameField.text.trim()},
                            function(r) {
                                if (generation !== panel.editorLoadGeneration)
                                    return
                                panel._openEditor(r.sessionId, r.manifest, r.preview, r.declared,
                                                  r.effectSchema, r.motionSchema,
                                                  r.assetRecipeSchema)
                                createDialog.close()
                                createNameField.text = ""
                            }, function(message) {
                                if (generation === panel.editorLoadGeneration)
                                    panel.notice = String(message)
                            })
                    }
                    background: Rectangle {
                        color: parent.enabled ? panel.cyanColor : panel.borderColor
                        radius: 8
                        border.color: parent.activeFocus ? panel.textColor : "transparent"
                        border.width: parent.activeFocus ? 2 : 0
                    }
                    contentItem: Label {
                        text: parent.text
                        color: parent.enabled ? "#071019" : panel.mutedColor
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        font.weight: parent.enabled ? Font.Medium : Font.Normal
                    }
                }
            }
        }
    }

    // =====================================================================
    // INLINE CATEGORY SECTION COMPONENT
    // =====================================================================
    component CategorySection: Rectangle {
        id: catSection
        property string title: ""
        property string categoryKey: ""
        property int tokenCount: 0
        property var tokens: ({})
        property bool readOnly: false
        property color textColor: "#f2f6fb"
        property color mutedColor: "#9eabba"
        property color surfaceColor: "#0d1924"
        property color borderColor: "#2a3a49"
        property color cyanColor: "#13bdf2"

        signal tokenChanged(var newValues)

        property bool _expanded: false
        color: "transparent"
        implicitHeight: _header.height + (_expanded ? _body.implicitHeight + 8 : 0)
        Layout.fillWidth: true
        Layout.leftMargin: 12
        Layout.rightMargin: 12

        // header
        Rectangle {
            id: _header
            height: 40
            radius: 8
            color: catSection._expanded ? catSection.surfaceColor : "transparent"
            border.color: catSection._expanded ? catSection.borderColor : "transparent"
            border.width: 1
            anchors.left: parent.left
            anchors.right: parent.right

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 8
                spacing: 8
                Label {
                    text: catSection.title
                    color: catSection.textColor
                    font.pixelSize: Math.round(14 * panel.visualScale)
                    font.weight: Font.Medium
                    Layout.fillWidth: true
                }
                Label {
                    text: "%1 tokens".arg(catSection.tokenCount)
                    color: catSection.mutedColor
                    font.pixelSize: Math.round(11 * panel.visualScale)
                }
                Label {
                    text: catSection._expanded ? "▾" : "▸"
                    color: catSection.mutedColor
                    font.pixelSize: Math.round(14 * panel.visualScale)
                }
            }

            TapHandler {
                onTapped: catSection._expanded = !catSection._expanded
            }
        }

        // body
        ColumnLayout {
            id: _body
            anchors.top: _header.bottom
            anchors.topMargin: 4
            anchors.left: parent.left
            anchors.right: parent.right
            spacing: 6
            visible: catSection._expanded

            // category-specific editors
            Loader {
                Layout.fillWidth: true
                sourceComponent: {
                    if (catSection.categoryKey === "color") return ColorEditorComp
                    if (catSection.categoryKey === "geometry") return GeometryEditorComp
                    if (catSection.categoryKey === "typography") return TypoEditorComp
                    if (catSection.categoryKey === "motion") return MotionEditorComp
                    return null
                }
            }
        }
    }

    // -- color editor -------------------------------------------------------
    component ColorEditorComp: ColumnLayout {
        spacing: 6
        Flow {
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: Object.keys(catSection.tokens).length > 0
                    ? Object.keys(catSection.tokens) : _COLOR_KEYS
                delegate: Rectangle {
                    required property string modelData
                    implicitWidth: 86
                    implicitHeight: 52
                    radius: 6
                    color: catSection.tokens[modelData]
                        ? Qt.darker(catSection.tokens[modelData], 1.0) : catSection.surfaceColor
                    border.color: catSection.readOnly ? catSection.borderColor : catSection.cyanColor
                    border.width: 1
                    Accessible.name: modelData
                    Accessible.role: Accessible.Button

                    Rectangle {
                        anchors.top: parent.top
                        anchors.left: parent.left
                        anchors.right: parent.right
                        height: 22
                        radius: 6
                        color: catSection.tokens[modelData] || "#000000"
                    }
                    Label {
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 3
                        anchors.left: parent.left
                        anchors.leftMargin: 5
                        text: {
                            var label = modelData
                            return label.charAt(0).toUpperCase() + label.slice(1)
                        }
                        color: catSection.textColor
                        font.pixelSize: Math.round(9 * panel.visualScale)
                        elide: Text.ElideRight
                        width: parent.width - 10
                    }

                    TapHandler {
                        enabled: !catSection.readOnly
                        onTapped: {
                            var d = colorPickerComponent.createObject(panel, {
                                initialColor: catSection.tokens[modelData] || "#000000",
                                backgroundColor: panel.backgroundColor,
                                surfaceColor: panel.surfaceColor,
                                raisedColor: panel.raisedColor,
                                borderColor: panel.borderColor,
                                textColor: panel.textColor,
                                mutedColor: panel.mutedColor,
                                cyanColor: panel.cyanColor,
                                cyanDarkColor: panel.cyanDarkColor,
                                visualScale: panel.visualScale
                            })
                            d.colorPicked.connect(function(color) {
                                var vals = {}
                                vals[modelData] = color
                                catSection.tokenChanged(vals)
                            })
                            d.open()
                        }
                    }
                }
            }
        }
    }

    // -- geometry editor ----------------------------------------------------
    component GeometryEditorComp: ColumnLayout {
        spacing: 4
        Repeater {
            model: Object.keys(catSection.tokens).length > 0
                ? Object.keys(catSection.tokens) : _GEOMETRY_KEYS
            delegate: RowLayout {
                required property string modelData
                spacing: 8
                Layout.fillWidth: true
                Layout.minimumHeight: panel.minimumInteractiveTarget

                Label {
                    text: {
                        var label = modelData
                        return label.charAt(0).toUpperCase() + label.slice(1)
                    }
                    color: catSection.textColor
                    font.pixelSize: Math.round(12 * panel.visualScale)
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                AuthRangeSpinBox {
                    enabled: !catSection.readOnly
                    Accessible.name: modelData
                    rangeMinimum: 0
                    rangeMaximum: 120
                    rangeStep: 1
                    rangeDecimals: 0
                    fieldName: modelData
                    requestedImplicitWidth: 90
                    declaredValue: catSection.tokens[modelData] !== undefined
                        ? Number(catSection.tokens[modelData]) : 0
                    onValueCommitted: function(nextValue) {
                        var vals = {}
                        vals[modelData] = nextValue
                        catSection.tokenChanged(vals)
                    }
                }
                Label {
                    text: "px"
                    color: catSection.mutedColor
                    font.pixelSize: Math.round(11 * panel.visualScale)
                }
            }
        }
    }

    // -- typography editor --------------------------------------------------
    component TypoEditorComp: ColumnLayout {
        spacing: 6
        Repeater {
            model: Object.keys(catSection.tokens).length > 0
                ? Object.keys(catSection.tokens) : _TYPO_KEYS
            delegate: RowLayout {
                required property string modelData
                spacing: 8
                Layout.fillWidth: true
                Layout.minimumHeight: panel.minimumInteractiveTarget

                Label {
                    text: {
                        var label = modelData
                        return label.charAt(0).toUpperCase() + label.slice(1)
                    }
                    color: catSection.textColor
                    font.pixelSize: Math.round(12 * panel.visualScale)
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }

                Loader {
                    Layout.preferredWidth: 120
                    Layout.minimumHeight: panel.minimumInteractiveTarget
                    sourceComponent: {
                        if (modelData === "scale")
                            return TypoScaleEditorComp
                        if (modelData === "family")
                            return TypoFamilyEditorComp
                        return TypoDefaultEditorComp
                    }
                }
            }
        }
    }

    component TypoScaleEditorComp: AuthRangeSpinBox {
        enabled: !catSection.readOnly
        Accessible.name: qsTr("Escala tipográfica")
        rangeMinimum: 0.5
        rangeMaximum: 2
        rangeStep: 0.01
        rangeDecimals: 2
        fieldName: qsTr("Escala tipográfica")
        requestedImplicitWidth: 90
        declaredValue: catSection.tokens.scale !== undefined
            ? Number(catSection.tokens.scale) : 1
        onValueCommitted: function(nextValue) {
            var vals = {}
            vals.scale = nextValue
            catSection.tokenChanged(vals)
        }
        Label {
            anchors.right: parent.right
            anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            text: "%"
            color: catSection.mutedColor
            font.pixelSize: Math.round(11 * panel.visualScale)
        }
    }

    // Controles do editor (chrome do Studio): usam as cores do PAINEL, nunca as do tema
    // em edição — senão a interface do editor mudaria de aparência com o tema editado.
    component AuthField: TextField {
        id: authField
        property int requestedImplicitWidth: 0
        property int requestedImplicitHeight: 0
        // `declaredText` é o valor aceito pelo documento. Enter e perda de foco disparam
        // editingFinished; `committed` evita enviar a mesma edição duas vezes, e uma edição
        // recusada (authoringRevision) devolve o campo ao valor declarado.
        property string declaredText: ""
        property string committed: declaredText
        text: declaredText
        onDeclaredTextChanged: { text = declaredText; committed = declaredText }
        Connections {
            target: panel
            function onAuthoringRevisionChanged() { text = declaredText; committed = declaredText }
        }
        function submit(send) {
            if (text === committed)
                return
            committed = text
            send(text)
        }
        implicitWidth: Math.max(panel.minimumInteractiveTarget, requestedImplicitWidth,
            authField.contentItem
                ? authField.contentItem.implicitWidth + leftPadding + rightPadding : 0)
        implicitHeight: Math.max(panel.minimumInteractiveTarget, requestedImplicitHeight,
            authField.contentItem
                ? authField.contentItem.implicitHeight + topPadding + bottomPadding : 0)
        Layout.minimumWidth: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        color: panel.textColor
        placeholderTextColor: panel.mutedColor
        selectedTextColor: "#071019"
        selectionColor: panel.cyanColor
        leftPadding: 10
        rightPadding: 10
        background: Rectangle {
            color: panel.surfaceColor
            radius: 8
            border.color: parent.activeFocus ? panel.cyanColor : panel.borderColor
            border.width: parent.activeFocus ? 2 : 1
        }
    }

    component AuthButton: Button {
        id: authButton
        property int requestedImplicitWidth: 0
        property int requestedImplicitHeight: 0
        property bool wrapText: false
        implicitWidth: Math.max(panel.minimumInteractiveTarget, requestedImplicitWidth,
            authButton.contentItem
                ? authButton.contentItem.implicitWidth + leftPadding + rightPadding : 0)
        implicitHeight: Math.max(panel.minimumInteractiveTarget, requestedImplicitHeight,
            authButton.contentItem
                ? authButton.contentItem.implicitHeight + topPadding + bottomPadding : 0)
        Layout.minimumWidth: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        leftPadding: 12
        rightPadding: 12
        Accessible.name: text
        background: Rectangle {
            color: !authButton.enabled ? panel.surfaceColor
                : (authButton.checked ? panel.cyanDarkColor : panel.raisedColor)
            radius: 8
            border.color: authButton.activeFocus ? panel.textColor
                : (authButton.checked ? panel.cyanColor : panel.borderColor)
            border.width: authButton.activeFocus ? 2 : 1
        }
        contentItem: Label {
            text: authButton.text
            color: authButton.enabled ? panel.textColor : panel.mutedColor
            font.pixelSize: Math.round(13 * panel.visualScale)
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            wrapMode: authButton.wrapText ? Text.WordWrap : Text.NoWrap
        }
    }

    component AuthCombo: SteamComboBox {
        id: authCombo
        property int requestedImplicitWidth: 0
        property int requestedImplicitHeight: 0
        implicitWidth: Math.max(panel.minimumInteractiveTarget, requestedImplicitWidth,
            authCombo.contentItem
                ? authCombo.contentItem.implicitWidth + leftPadding + rightPadding : 0)
        implicitHeight: Math.max(panel.minimumInteractiveTarget, requestedImplicitHeight,
            authCombo.contentItem
                ? authCombo.contentItem.implicitHeight + topPadding + bottomPadding : 0)
        Layout.minimumWidth: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        surfaceColor: panel.surfaceColor
        raisedColor: panel.raisedColor
        borderColor: panel.borderColor
        textColor: panel.textColor
        mutedColor: panel.mutedColor
        accentColor: panel.cyanColor
    }

    component AuthRangeSpinBox: SpinBox {
        id: rangeSpin
        property int requestedImplicitWidth: 0
        property int requestedImplicitHeight: 0
        property real rangeMinimum: 0
        property real rangeMaximum: 100
        property real rangeStep: 1
        property int rangeDecimals: 2
        property real declaredValue: 0
        property string fieldName: qsTr("Valor")
        readonly property real precisionFactor: Math.pow(10, rangeDecimals)
        signal valueCommitted(real value)

        from: Math.ceil(rangeMinimum * precisionFactor - 0.000001)
        to: Math.floor(rangeMaximum * precisionFactor + 0.000001)
        value: Math.max(from, Math.min(to, Math.round(Number(declaredValue) * precisionFactor)))
        stepSize: Math.max(1, Math.round(rangeStep * precisionFactor))
        editable: true
        inputMethodHints: Qt.ImhFormattedNumbersOnly
        implicitWidth: Math.max(
            panel.minimumInteractiveTarget + leftPadding + rightPadding,
            requestedImplicitWidth + 2 * panel.minimumInteractiveTarget,
            rangeSpin.contentItem
                ? rangeSpin.contentItem.implicitWidth + leftPadding + rightPadding : 0)
        implicitHeight: Math.max(panel.minimumInteractiveTarget, requestedImplicitHeight,
            rangeSpin.contentItem
                ? rangeSpin.contentItem.implicitHeight + topPadding + bottomPadding : 0)
        Layout.minimumWidth: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        leftPadding: 8 + panel.minimumInteractiveTarget
        rightPadding: 8 + panel.minimumInteractiveTarget
        Accessible.description: qsTr("Permitido de %1 a %2; passo %3")
            .arg(rangeMinimum).arg(rangeMaximum).arg(rangeStep)

        up.indicator: Rectangle {
            objectName: rangeSpin.objectName + "_incrementTarget"
            Accessible.name: qsTr("Incrementar %1").arg(rangeSpin.fieldName)
            Accessible.role: Accessible.Button
            x: rangeSpin.mirrored ? 0 : rangeSpin.width - width
            y: 0
            implicitWidth: panel.minimumInteractiveTarget
            implicitHeight: panel.minimumInteractiveTarget
            width: implicitWidth
            height: rangeSpin.height
            color: rangeSpin.up.pressed ? panel.cyanDarkColor : panel.raisedColor
            border.color: rangeSpin.activeFocus ? panel.cyanColor : panel.borderColor
            radius: 4
            Rectangle {
                anchors.centerIn: parent
                width: Math.max(14, parent.width / 3)
                height: 2
                color: rangeSpin.up.enabled ? panel.textColor : panel.mutedColor
            }
            Rectangle {
                anchors.centerIn: parent
                width: 2
                height: Math.max(14, parent.width / 3)
                color: rangeSpin.up.enabled ? panel.textColor : panel.mutedColor
            }
        }

        down.indicator: Rectangle {
            objectName: rangeSpin.objectName + "_decrementTarget"
            Accessible.name: qsTr("Diminuir %1").arg(rangeSpin.fieldName)
            Accessible.role: Accessible.Button
            x: rangeSpin.mirrored ? rangeSpin.width - width : 0
            y: 0
            implicitWidth: panel.minimumInteractiveTarget
            implicitHeight: panel.minimumInteractiveTarget
            width: implicitWidth
            height: rangeSpin.height
            color: rangeSpin.down.pressed ? panel.cyanDarkColor : panel.raisedColor
            border.color: rangeSpin.activeFocus ? panel.cyanColor : panel.borderColor
            radius: 4
            Rectangle {
                anchors.centerIn: parent
                width: Math.max(14, parent.width / 3)
                height: 2
                color: rangeSpin.down.enabled ? panel.textColor : panel.mutedColor
            }
        }

        // Exibição e entrada seguem a locale (inclusive agrupamento); "." como
        // decimal também é aceito quando a locale não o lê. DoubleValidator em
        // pt-BR bloqueava "1.35" sem aviso. O intervalo é verificado ao confirmar.
        validator: RegularExpressionValidator { regularExpression: /^-?[0-9.,]{0,14}$/ }
        textFromValue: function(raw, locale) {
            return panel.formatEffectNumber(raw / rangeSpin.precisionFactor,
                locale, rangeSpin.rangeDecimals)
        }
        valueFromText: function(text, locale) {
            let parsed = NaN
            try { parsed = Number.fromLocaleString(locale, text) } catch (error) { parsed = NaN }
            if (!Number.isFinite(parsed) && /^-?\d+[.,]\d+$/.test(String(text)))
                parsed = Number(String(text).replace(",", "."))
            if (!Number.isFinite(parsed) || parsed < rangeSpin.rangeMinimum
                    || parsed > rangeSpin.rangeMaximum
                    || (rangeSpin.rangeDecimals === 0 && !Number.isInteger(parsed))) {
                panel.rejectEditorNumber(rangeSpin.fieldName,
                    rangeSpin.rangeMinimum, rangeSpin.rangeMaximum)
                return rangeSpin.value
            }
            return Math.round(parsed * rangeSpin.precisionFactor)
        }
        onValueModified: valueCommitted(value / precisionFactor)

        background: Rectangle {
            color: panel.surfaceColor
            radius: 8
            border.color: rangeSpin.activeFocus ? panel.cyanColor : panel.borderColor
            border.width: rangeSpin.activeFocus ? 2 : 1
        }
        contentItem: TextInput {
            text: rangeSpin.displayText
            font: rangeSpin.font
            color: panel.textColor
            selectionColor: panel.cyanColor
            selectedTextColor: panel.backgroundColor
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            readOnly: !rangeSpin.editable
            validator: rangeSpin.validator
            inputMethodHints: rangeSpin.inputMethodHints
            selectByMouse: true
        }
    }

    component TypoFamilyEditorComp: TextField {
        text: catSection.tokens.family || ""
        placeholderText: qsTr("Fonte (ex: Noto Sans)")
        enabled: !catSection.readOnly
        implicitHeight: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        color: catSection.textColor
        background: Rectangle {
            color: catSection.surfaceColor
            radius: 6
            border.color: catSection.borderColor
            border.width: 1
        }
        onEditingFinished: {
            var vals = {}
            vals.family = text
            catSection.tokenChanged(vals)
        }
    }

    component TypoDefaultEditorComp: TextField {
        text: catSection.tokens[modelData] !== undefined
            ? String(catSection.tokens[modelData]) : ""
        enabled: !catSection.readOnly
        implicitHeight: panel.minimumInteractiveTarget
        Layout.minimumHeight: panel.minimumInteractiveTarget
        color: catSection.textColor
        background: Rectangle {
            color: catSection.surfaceColor
            radius: 6
            border.color: catSection.borderColor
            border.width: 1
        }
        onEditingFinished: {
            var vals = {}
            vals[modelData] = text
            catSection.tokenChanged(vals)
        }
    }

    // -- motion editor ------------------------------------------------------
    component MotionEditorComp: ColumnLayout {
        spacing: 4
        Repeater {
            model: Object.keys(catSection.tokens).length > 0
                ? Object.keys(catSection.tokens) : _MOTION_KEYS
            delegate: RowLayout {
                required property string modelData
                spacing: 8
                Layout.fillWidth: true
                Layout.minimumHeight: panel.minimumInteractiveTarget

                Label {
                    text: {
                        var label = modelData
                        return label.charAt(0).toUpperCase() + label.slice(1)
                    }
                    color: catSection.textColor
                    font.pixelSize: Math.round(12 * panel.visualScale)
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }
                AuthRangeSpinBox {
                    enabled: !catSection.readOnly
                    Accessible.name: modelData
                    rangeMinimum: 0
                    rangeMaximum: 2000
                    rangeStep: 1
                    rangeDecimals: 0
                    fieldName: modelData
                    requestedImplicitWidth: 90
                    declaredValue: catSection.tokens[modelData] !== undefined
                        ? Number(catSection.tokens[modelData]) : 0
                    onValueCommitted: function(nextValue) {
                        var vals = {}
                        vals[modelData] = nextValue
                        catSection.tokenChanged(vals)
                    }
                }
                Label {
                    text: modelData.indexOf("Duration") >= 0 || modelData.indexOf("duration") >= 0 ? "ms" : ""
                    color: catSection.mutedColor
                    font.pixelSize: Math.round(11 * panel.visualScale)
                }
            }
        }
    }

    // =====================================================================
    // STATIC DEFAULTS
    // =====================================================================
    readonly property var _COLOR_KEYS: [
        "background", "sidebar", "surface", "surfaceRaised", "surfaceSelected",
        "border", "text", "textMuted", "textDisabled",
        "accent", "accentStrong",
        "success", "successSurface", "warning", "warningSurface",
        "danger", "dangerSurface", "focus"
    ]
    readonly property var _GEOMETRY_KEYS: [
        "radiusSmall", "radiusMedium", "radiusLarge",
        "borderWidth", "focusWidth", "minimumTarget",
        "spacingSmall", "spacingMedium", "spacingLarge"
    ]
    readonly property var _TYPO_KEYS: ["scale", "weightBody", "weightStrong", "weightHeading", "family"]
    readonly property var _MOTION_KEYS: ["durationFast", "durationNormal", "durationLong", "hoverIntensity", "focusIntensity"]

    // =====================================================================
    // COLOR PICKER COMPONENT (dynamic creation)
    // =====================================================================
    Component {
        id: colorPickerComponent
        ColorPickerDialog {
            id: effectPicker
            onClosed: {
                if (panel.effectColorDialogControl === effectPicker)
                    panel.effectColorDialogControl = null
                destroy()
            }
        }
    }
}
