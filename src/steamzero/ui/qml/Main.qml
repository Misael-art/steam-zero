// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts
import "readiness.js" as Readiness
import "sizes.js" as Sizes
import "job_result_presentation.js" as JobResultPresentation

ApplicationWindow {
    id: root
    width: Math.min(1600, Screen.desktopAvailableWidth)
    height: Math.min(1000, Screen.desktopAvailableHeight)
    minimumWidth: 720
    minimumHeight: 480
    visible: true
    title: qsTr("SteamZero — Central de jogos")
    color: backgroundColor
    palette.window: backgroundColor
    palette.windowText: textColor
    palette.base: surfaceColor
    palette.alternateBase: raisedColor
    palette.text: textColor
    palette.button: raisedColor
    palette.buttonText: textColor
    palette.highlight: cyanDarkColor
    palette.highlightedText: textColor
    palette.toolTipBase: raisedColor
    palette.toolTipText: textColor
    palette.disabled.buttonText: "#8b93a8"
    palette.disabled.text: "#8b93a8"

    // Bridge de tema: lê do dashboard JSON se disponível, fallback para tokens
    // embutidos. Tema e alto contraste coexist: highContrast sobrepõe o tema
    // tanto no backend (apply_accessibility) quanto no fallback inline.
    // Quando não há tema, a acessibilidade é lida do dashboard.accessibility.
    readonly property var _themeBridge: ThemeBridge {
        _source: desktopStatus.dashboard
            && desktopStatus.dashboard.theme
            ? desktopStatus.dashboard.theme : null
        _fallbackAccessibility: desktopStatus.dashboard
            && desktopStatus.dashboard.accessibility
            ? desktopStatus.dashboard.accessibility : null
    }

    ActiveThemeSurface {
        id: activeThemeSurface
        assetUris: root._themeBridge.assetUris
        fallbackColor: root.backgroundColor
        highContrast: root._themeBridge.highContrast
    }

    // Resolução allowlisted dos assets empacotados. Caminho vindo de manifesto
    // é dado externo e nunca vai direto para Image.source.
    readonly property var packagedAssets: PackagedAssets {}
    function assetSource(declared) {
        return packagedAssets.resolve(declared)
    }

    readonly property color backgroundColor: _themeBridge.background
    readonly property color sidebarColor: _themeBridge.sidebar
    readonly property color surfaceColor: _themeBridge.surface
    readonly property color raisedColor: _themeBridge.surfaceRaised
    readonly property color borderColor: _themeBridge.border
    readonly property color textColor: _themeBridge.text
    readonly property color mutedColor: _themeBridge.textMuted
    readonly property color cyanColor: _themeBridge.accent
    readonly property color cyanDarkColor: _themeBridge.accentStrong
    readonly property color amberColor: _themeBridge.warning
    readonly property color greenColor: _themeBridge.success
    readonly property color redColor: _themeBridge.danger
    readonly property bool compactLayout: width <= 1366 || height <= 850
    readonly property bool handheldLayout: width <= 1024 || height <= 640
    readonly property var accessibility: desktopStatus.dashboard
        && desktopStatus.dashboard.accessibility
        ? desktopStatus.dashboard.accessibility : null
    readonly property bool reducedMotion: _themeBridge.reducedMotion
    readonly property int motionDuration: _themeBridge.motionDuration
    readonly property bool highContrast: _themeBridge.highContrast
    readonly property real visualScale: _themeBridge.hostVisualScale

    // Todos os tamanhos de texto desta superfície passam por este ponto. A
    // escala vem do host por leitura; valores ausentes/invalidos já chegam
    // normalizados pelo ThemeBridge e nunca podem encolher a fonte abaixo de
    // um pixel.
    function scaledTextSize(value) {
        return Math.max(1, Math.round(Number(value) * visualScale))
    }

    readonly property int bottomSafeInset: compactLayout ? 60 : 24
    readonly property bool ultrawideLayout: width >= 2200
    readonly property int responsiveGutter: compactLayout ? 12 : 28
    readonly property int contentMaxWidth: ultrawideLayout ? 1400 : 1920
    readonly property int navigationWidth: compactLayout ? 72
        : width >= 1400 ? 264 : 228

    // Fonte única das seções. A ordem define o índice usado por sectionIndex,
    // pelos dois modelos de navegação e pelo argumento --steamzero-section.
    // Acrescentar seção aqui é suficiente: nada mais precisa ser sincronizado.
    readonly property var navigationSections: [
        {"id": "overview", "label": qsTr("Visão geral"), "icon": "view-dashboard"},
        {"id": "emulators", "label": qsTr("Emulação"), "icon": "input-gaming"},
        {"id": "steam", "label": qsTr("Steam"), "icon": "steam"},
        {"id": "profiles", "label": qsTr("Perfis"), "icon": "preferences-system"},
        {"id": "sync", "label": qsTr("Saves e Sync"), "icon": "folder-sync"},
        {"id": "cast", "label": qsTr("Transmissão"), "icon": "video-display"},
        {"id": "system", "label": qsTr("Sistema"), "icon": "configure"},
        {"id": "themes", "label": qsTr("Temas"), "icon": "preferences-desktop-theme"},
        {"id": "library", "label": qsTr("Biblioteca"), "icon": "applications-games"}
    ]

    function sectionIndexOf(sectionId) {
        for (let i = 0; i < navigationSections.length; i++) {
            if (navigationSections[i].id === sectionId)
                return i
        }
        return -1
    }
    property alias responsiveShell: appShell
    //: Oferta de retry da faixa de fase. Exposta pelo mesmo motivo dos outros
    //: aliases: o harness da RC-01 cobra a tinta do rótulo na fase em que ele
    //: aparece, que é justamente onde a faixa é escura em qualquer tema.
    property alias statusBandRetryButton: statusRetryButton
    //: Item capturavel que carrega conteudo E fundo do shell.
    property alias shellSurfaceControl: shellSurface
    property alias responsiveNavigation: navRepeater
    property alias responsiveDrawer: navigationDrawer
    property alias responsiveDrawerNavigation: drawerNavRepeater
    property alias responsiveTaskDrawer: taskDrawer
    property alias responsiveHeader: compactHeader
    property alias navigationMenuControl: navigationMenuButton
    property alias taskMenuControl: compactTaskButton
    property alias responsiveContent: contentStack
    property alias responsiveFooter: handheldFooter
    property alias overviewScrollControl: overviewScroll
    property alias playtimeRepeaterControl: playtimeRepeater
    property alias profilesScrollControl: profilesScroll
    property alias syncScrollControl: syncScroll
    property alias castScrollControl: castScroll
    property alias systemScrollControl: systemScroll
    property alias doctorChecksControl: doctorChecksRepeater
    property alias syncProviderControl: providerStatusCard
    property alias syncUpdateControl: syncUpdateButton
    property alias profilePickerControl: profilePicker
    property alias profilePlanControl: planButton
    property alias emulationControl: emulationPage
    property alias steamGameplayControl: steamGameplayPage
    property alias diagnosticsPreviewControl: diagnosticsPreviewDialog
    property alias operationRollbackControl: operationRollbackDialog
    property alias collectionManagerControl: collectionManageDialog
    property alias libraryHealthPlanControl: libraryHealthPlanDialog
    property alias credentialDialogControl: credentialDialog
    // Alias para os dialogs que a auditoria de jornada precisa alcancar. Ids
    // declarados dentro de Main nao sao visiveis de um harness que estende
    // Main, entao sem isto nao ha como provar foco inicial, trap, cancelamento
    // sem mutacao nem retorno de foco.
    property alias emulationPlanDialogControl: emulationDialog
    property alias componentPlanDialogControl: componentDialog
    property alias safeResetDialogControl: resetDialog
    property alias conflictDialogControl: conflictDialog
    property alias recoveryDialogControl: recoveryDialog
    // Os quatro que faltavam para a auditoria alcancar TODOS os modais do shell.
    // Sem alias, um harness que estende Main nao enxerga o id e o modal ficava
    // fora do denominador sem ninguem perceber.
    property alias gamemodeDialogControl: gamemodeDialog
    property alias lsfgDialogControl: lsfgDialog
    property alias collectionPlanDialogControl: collectionPlanDialog
    property alias castPinDialogControl: castPinDialog
    property alias esdeImportDialogControl: esdeImportDialog
    property alias credentialScrollControl: credentialScroll
    property alias credentialProviderRepeaterControl: credentialProviderRepeater
    property alias credentialCloseControl: credentialCloseButton
    // Exposto para harness de auditoria visual (tools/ui_audit_capture.qml)
    property alias editorialLibraryControl: editorialLibraryPage
    // Exposto para o harness de fase da Central (check_central_loading.qml): a
    // Home precisa declarar que ainda não há medição, e isso tem de ser legível
    // de fora sem expor estado mutável novo ao produto.
    property alias editorialHomeControl: editorialHome

    property var desktopStatus: ({
        "truthState": "unapplied",
        "desiredProfile": "handheld-desktop",
        "appliedProfile": null,
        "observedProfile": null,
        "effectiveProfile": null,
        "recommendedProfile": "handheld-desktop",
        "observation": {"checkedEffects": [], "unavailableEffects": [], "ambiguousCandidates": [], "errors": []},
        "statusReasons": [],
        "recoveryRequired": false,
        "independentRuntime": true,
        "context": {"deviceKind": "deck-lcd", "displays": [], "capabilities": [], "conflicts": []},
        "dashboard": {
            "components": [], "steam": [], "sync": {}, "doctor": {"checks": []},
            "playtime": {"schemaVersion": 1, "totalPlayedSeconds": 0, "games": []},
            "libraryHealth": {"schemaVersion": 1, "state": "unchecked",
                "counts": {"verified": 0, "suspect": 0, "missing": 0,
                    "error": 0, "unavailable": 0, "unchecked": 0}},
            "uiContracts": {"schemaVersion": 1, "states": [], "actions": [], "byId": {}}
        }
    })
    property Item dialogInvoker: null
    property var fallbackComponents: [
        {
            "id": "dolphin", "name": "Dolphin", "description": "Emulador de Wii e GameCube",
            "iconName": "dolphin-emu", "systems": ["Wii", "GameCube"], "state": "missing",
            "statusLabel": "Não instalado", "versionLabel": "—", "targetVersion": "—",
            "detail": "O status será atualizado quando a bridge local responder.",
            "blockedReason": "", "action": {"kind": "detail", "label": "Bridge indisponível", "enabled": false,
                "reason": "A bridge local ainda não publicou uma ação operacional."}
        },
        {
            "id": "duckstation", "name": "DuckStation", "description": "Emulador de PlayStation",
            "iconName": "duckstation", "systems": ["PlayStation"], "state": "unsupported",
            "statusLabel": "Fonte descontinuada", "versionLabel": "—", "targetVersion": "—",
            "detail": "A origem validada está descontinuada.",
            "blockedReason": "", "action": {"kind": "detail", "label": "Indisponível", "enabled": false}
        },
        {
            "id": "retroarch", "name": "RetroArch", "description": "Plataforma multi-emulador",
            "iconName": "retroarch", "systems": ["Múltiplos"], "state": "missing",
            "statusLabel": "Não instalado", "versionLabel": "—", "targetVersion": "—",
            "detail": "O status será atualizado quando a bridge local responder.",
            "blockedReason": "", "action": {"kind": "detail", "label": "Bridge indisponível", "enabled": false,
                "reason": "A bridge local ainda não publicou uma ação operacional."}
        }
    ]
    property var fallbackSteam: [
        {
            "id": "steam-client", "name": "Cliente Steam", "description": "Cliente oficial e modo Big Picture",
            "iconName": "steam", "state": "missing", "statusLabel": "Verificando", "versionLabel": "—",
            "detail": "O estado do Steam será atualizado pela bridge local.",
            "action": {"kind": "detail", "label": "Bridge indisponível", "enabled": false,
                "reason": "A bridge local ainda não publicou uma ação operacional."}
        }
    ]
    property var fallbackSteamGameplay: ({
        "games": [],
        "environment": [
            {"id": "steam", "name": "Steam", "detail": "Contexto de jogo e runtime", "owner": "Steam", "required": true, "state": "missing", "statusLabel": "ausente"},
            {"id": "gamescope", "name": "Gamescope", "detail": "Composição e limite de quadros", "owner": "SteamZero", "required": true, "state": "missing", "statusLabel": "ausente"},
            {"id": "gamemode", "name": "Feral GameMode", "detail": "Prioridade de CPU e processos", "owner": "Steam", "required": true, "state": "missing", "statusLabel": "ausente", "cause": "A bridge local ainda não publicou a verificação do GameMode.", "remediation": "Abrir Sistema para diagnosticar a instalação do Feral GameMode.", "requiresOperator": false},
            {"id": "mangohud", "name": "MangoHud", "detail": "Métricas durante o jogo", "owner": "SteamZero", "required": false, "state": "missing", "statusLabel": "ausente, opcional"},
            {"id": "mangoapp", "name": "MangoApp", "detail": "Overlay compatível com Gamescope", "owner": "Sistema", "required": false, "state": "missing", "statusLabel": "ausente, opcional"},
            {"id": "vkbasalt", "name": "vkBasalt", "detail": "Pós-processamento Vulkan", "owner": "Sistema", "required": false, "state": "missing", "statusLabel": "ausente, opcional"},
            {"id": "lsfg", "name": "LSFG-VK", "detail": "Geração de quadros configurada por jogo", "owner": "Sistema", "required": false, "state": "missing", "statusLabel": "ausente, opcional"}
        ],
        "readiness": Readiness.notInspected("Ambiente Steam indisponível",
            "Abra Sistema para diagnosticar"),
        "hardware": {"deviceLabel": "Linux", "tdpMin": null, "tdpMax": null, "gpuMin": null, "gpuMax": null, "refreshHz": null, "memoryGb": null, "withinSafeLimits": false},
        "context": {"device": "Linux", "battery": null, "mode": "Modo Desktop"},
        "currentProfile": {"gameId": "", "scope": "global", "profile": "balanced", "fps": 40, "tdp": null, "gpuMode": "auto", "gpuClock": null, "gamescope": false, "gameMode": false, "mangoHud": "off", "vkBasalt": "off", "upscaling": "native", "frameGeneration": "off", "controllerLayout": "steam-recommended"},
        "vkBasalt": {
            "schemaVersion": 1, "available": false, "scope": "game", "defaultMode": "off",
            "costBasis": "qualitative", "costNotice": "O impacto real depende do jogo, resolução e GPU.",
            "presets": [
                {"id": "off", "label": "Desligado", "effect": "none", "gpuCost": "none", "costLabel": "Sem custo adicional", "completeOff": true, "requiresCapability": false},
                {"id": "cas", "label": "Nitidez CAS", "effect": "cas", "gpuCost": "low", "costLabel": "Custo baixo estimado", "completeOff": false, "requiresCapability": true},
                {"id": "fxaa", "label": "Antisserrilhado FXAA", "effect": "fxaa", "gpuCost": "medium", "costLabel": "Custo médio estimado", "completeOff": false, "requiresCapability": true},
                {"id": "smaa", "label": "Antisserrilhado SMAA", "effect": "smaa", "gpuCost": "high", "costLabel": "Custo alto estimado", "completeOff": false, "requiresCapability": true}
            ]
        },
        "launcher": {"state": "unconfigured", "statusLabel": "Selecione um jogo", "launchOption": "", "recoveryRequired": false, "configuration": {"state": "unavailable", "statusLabel": "Configuração Steam indisponível", "managed": false, "lastOperationId": null}},
        "impact": {"battery": "—", "resolution": "1280×800", "fluidity": "40 FPS estáveis"},
        "lsfgInstaller": {"id": "lsfg-vk", "state": "missing", "statusLabel": "Não instalado", "detail": "Camada Vulkan LSFG-VK ainda não preparada.", "version": null, "source": "PancakeTAS/lsfg-vk", "archiveSha256": "", "losslessScalingInstalled": false, "supportedHardware": true, "installable": false, "lastOperationId": null}
    })
    property var fallbackCast: ({
        "state": "unavailable",
        "status": null,
        "activeSessions": [],
        "detail": "O orquestrador de compartilhamento não foi configurado."
    })
    property var fallbackResources: ({
        "schemaVersion": 1,
        "readOnly": true,
        "complete": false,
        "reason": "bridge-unavailable",
        "classes": [],
        "totals": {
            "attributed": {"displayName": "Consumo atribuído", "processCount": 0,
                "pssBytes": 0, "swapBytes": 0, "processesWithUnknownMemory": 0},
            "unattributable": {"displayName": "Não atribuível", "processCount": 0,
                "pssBytes": 0, "swapBytes": 0, "processesWithUnknownMemory": 0}
        },
        "processes": []
    })
    readonly property var emulatorItems: desktopStatus.dashboard && desktopStatus.dashboard.components
        ? desktopStatus.dashboard.components
        : (statusHasData ? fallbackComponents : pendingRows(fallbackComponents))
    readonly property var minecraftComponents: desktopStatus.dashboard
        ? (desktopStatus.dashboard.minecraftComponents || []) : []
    readonly property var emulationData: desktopStatus.dashboard
        && desktopStatus.dashboard.emulation
        ? desktopStatus.dashboard.emulation : ({
            "schemaVersion": 1,
            "truthState": "unverified",
            "contextLabel": root.deviceSummary(),
            "platforms": []
        })
    readonly property var steamItems: desktopStatus.dashboard && desktopStatus.dashboard.steam
        ? desktopStatus.dashboard.steam
        : (statusHasData ? fallbackSteam : pendingRows(fallbackSteam))
    readonly property var steamGameplayData: desktopStatus.dashboard
        && desktopStatus.dashboard.steamGameplay
        ? desktopStatus.dashboard.steamGameplay : fallbackSteamGameplay
    readonly property var playtimeData: desktopStatus.dashboard
        && desktopStatus.dashboard.playtime
        ? desktopStatus.dashboard.playtime
        : ({"schemaVersion": 1, "totalPlayedSeconds": 0, "games": []})
    readonly property var collectionData: desktopStatus.dashboard
        && desktopStatus.dashboard.collections
        ? desktopStatus.dashboard.collections
        : ({"schemaVersion": 1, "favorites": [], "tags": [], "collections": []})
    readonly property var libraryHealthData: desktopStatus.dashboard
        && desktopStatus.dashboard.libraryHealth?.counts
        ? desktopStatus.dashboard.libraryHealth
        : ({"schemaVersion": 1, "state": "unchecked",
            "counts": {"verified": 0, "suspect": 0, "missing": 0,
                "error": 0, "unavailable": 0, "unchecked": 0}})
    readonly property var lsfgSystemData: steamGameplayData && steamGameplayData.lsfgInstaller
        ? steamGameplayData.lsfgInstaller : fallbackSteamGameplay.lsfgInstaller
    readonly property var castData: desktopStatus.dashboard && desktopStatus.dashboard.cast
        ? desktopStatus.dashboard.cast : fallbackCast
    readonly property var resourcesData: desktopStatus.dashboard
        && desktopStatus.dashboard.resources?.totals?.attributed
        && desktopStatus.dashboard.resources.totals.unattributable
        ? desktopStatus.dashboard.resources : fallbackResources
    property var liveTasks: null
    property bool taskLoading: false
    property string taskLoadError: ""
    property int taskRequestGeneration: 0
    property string auditJobId: ""
    property bool auditRunning: false
    property string libraryScanJobId: ""
    property bool libraryScanPollPending: false
    readonly property var taskItems: liveTasks !== null ? liveTasks
        : emulationData && emulationData.jobs ? emulationData.jobs : []
    readonly property var uiContracts: desktopStatus.dashboard
        && desktopStatus.dashboard.uiContracts
        ? desktopStatus.dashboard.uiContracts : ({"actions": [], "byId": {}})
    readonly property bool hasConflicts: Boolean(desktopStatus.context
        && desktopStatus.context.conflicts && desktopStatus.context.conflicts.length > 0)
    // O veredito de atenção só pode sair de uma leitura real. O fallback inicial
    // traz truthState "unapplied", e antes disto a Home abria afirmando "Nenhum
    // perfil foi aplicado" antes de a central ter respondido uma vez sequer.
    readonly property bool desktopTruthNeedsAttention: statusHasData && ["stale", "degraded",
        "unapplied"].indexOf(desktopStatus.truthState) >= 0
    // Banner de atenção: o utilizador pode reconhecer na sessão sem mentir o truth.
    property bool attentionBannerDismissed: false
    readonly property bool showLegacyOverview: false
    readonly property bool showAttentionBanner: (hasConflicts || desktopTruthNeedsAttention)
        && (!attentionBannerDismissed || hasConflicts)
    readonly property bool needsAttention: Boolean(hasConflicts || desktopTruthNeedsAttention
        || desktopStatus.recoveryRequired)
    readonly property bool syncProviderPresent: Boolean(
        desktopStatus.dashboard && desktopStatus.dashboard.sync
        && desktopStatus.dashboard.sync.provider
        && desktopStatus.dashboard.sync.provider.id)
    readonly property bool touchMode: desktopStatus.current && desktopStatus.current.profile
        ? desktopStatus.current.profile.touchMode : false

    // A primeira experiência deve ser jogar e descobrir, não administrar.
    // Argumentos explícitos e ações internas continuam selecionando as demais
    // seções pela fonte única `navigationSections`.
    property int sectionIndex: 0
    onSectionIndexChanged: {
        if (sectionIndex === sectionIndexOf("themes") && !closeAfterThemeDraft)
            themeTabs.currentIndex = 0
    }
    // Fechar a janela com um tema em edição perderia o rascunho sem aviso. O
    // fechamento espera a escolha do diálogo do editor e só então prossegue.
    property bool closeAfterThemeDraft: false
    onClosing: function(close) {
        if (!themeEditorPanel.editorHasUnsavedDraft)
            return
        close.accepted = false
        root.closeAfterThemeDraft = true
        root.sectionIndex = root.sectionIndexOf("themes")
        themeTabs.currentIndex = 2
        themeEditorPanel.requestCloseEditor()
    }
    Connections {
        target: themeEditorPanel
        function onEditorSessionIdChanged() {
            if (themeEditorPanel.editorSessionId === "" && root.closeAfterThemeDraft) {
                root.closeAfterThemeDraft = false
                root.close()
            }
        }
        function onDraftExitDialogOpenChanged() {
            // Continuar editando: a janela fica, e o próximo fechar pergunta de novo.
            if (!themeEditorPanel.draftExitDialogOpen && themeEditorPanel.editorSessionId !== "")
                root.closeAfterThemeDraft = false
        }
    }
    property int emulatorFilter: 0
    property int steamFilter: 0
    property string steamArea: "performance"
    property var selectedEmulator: null
    property var selectedSteam: null
    property string selectedProfile: "auto"
    property var currentPlan: null
    property var conflictPlan: null
    property var componentPlan: null
    property var emulationPlan: null
    property var lsfgPlan: null
    property string lsfgLastOperationId: ""
    property var diagnosticsPlan: null
    property var diagnosticsPreview: ({})
    property var operationDetail: null
    property var operationRollbackPlan: null
    property var collectionPlan: null
    property var libraryHealthPlan: null
    property string diagnosticsKind: "state"
    property string apiUrl: ""
    property string apiToken: ""
    property string lastRequest: ""
    property bool lastRequestIsError: false
    property int pendingRequests: 0
    // Mutacoes confirmadas podem demorar (o backend faz verificacao e rollback).
    // A chave fica no shell, e nao no botao, para que dois controles que
    // representam a mesma acao nao possam publicar a mesma requisicao.
    property var pendingActionKeys: ({})
    property bool bridgeUnavailable: false
    // RC-01 (UX-02): o primeiro frame não pode parecer um estado medido. Antes
    // destas fases a Home abria com os fallbacks ("Não instalado", "0 títulos
    // publicados") e não havia como distinguir "a central ainda não respondeu"
    // de "a central mediu zero".
    property string statusPhase: "loading"
    property bool statusInFlight: false
    /// RC-01: no máximo UMA re-consulta espera a leitura em andamento terminar.
    /// A fila é de um único pedido por desenho: dez mutações durante uma leitura
    /// lenta viram uma relênia, não dez. É o que permite coerçar sem abrir a
    /// porta ao empilhamento que o guarda de sobreposição existe para evitar.
    property bool statusRefreshQueued: false
    property bool statusStale: false
    /// RC-01 (oitava fatia): o código que a faixa de fase reporta. Através do voo
    /// de uma renovação o cartão correspondente mantém a forma compacta — sem
    /// isto ele respiraria expandir-e-colapsar a cada renovação da mesma falha.
    property string statusBandFailureCode: ""
    property int statusAttempt: 0
    property real statusStartedAt: 0
    property real statusElapsedMs: 0
    property var statusFailure: null
    readonly property bool statusIsLoading: statusPhase === "loading"
    readonly property bool statusHasFailed: statusPhase === "error"
    readonly property bool statusHasData: statusPhase === "ready"
    // Acima disto, o carregamento deixa de ser esperado e passa a ser um
    // problema do operador: o retry fica oferecido com o tempo decorrido à vista.
    readonly property int statusPatienceMs: 20000
    readonly property bool statusIsSlow: statusInFlight && statusElapsedMs > statusPatienceMs
    readonly property bool statusNeedsRetry: !statusInFlight
        && (statusPhase === "error" || statusStale)
    // Sem bridge não existe consulta possível: a faixa própria de
    // "Central desconectada" já diz isso, e duplicar seria dois alertas para a
    // mesma causa.
    readonly property bool statusBandIsError: statusPhase === "error" && !bridgeUnavailable
    readonly property bool statusBandVisible: statusIsLoading || statusStale
        || statusBandIsError
    // Oitavo elo: `request` anuncia uma falha de /status em duas superfícies — a
    // faixa de fase e o cartão de erro. Medido: com as três ativas, o chrome fixo
    // consome 264 px da dobra e nenhum alvo acionável da Home cabe. A faixa é a
    // superfície persistente; o cartão duplicado entra em forma compacta e leva a
    // orientação para dentro do "Ver detalhes", que já existia.
    function cardDuplicaAFaixa(errorObj) {
        if (!statusBandVisible || statusBandFailureCode === "")
            return false
        const code = errorObj && errorObj.code ? String(errorObj.code) : ""
        return code !== "" && code === statusBandFailureCode
    }
    readonly property bool statusBandRetry: statusNeedsRetry && apiUrl !== ""
        && apiToken !== ""
    readonly property color statusBandBackground: statusBandIsError ? "#352020"
        : statusStale ? "#24180b" : surfaceColor
    readonly property color statusBandAccent: statusBandIsError ? "#d45454"
        : statusStale ? amberColor : borderColor
    readonly property color statusBandText: _contrastTextColor(statusBandBackground)
    readonly property string statusBandTitle: statusIsLoading
        ? qsTr("Consultando a central local")
        : statusStale
            ? qsTr("Última leitura preservada; a renovação falhou")
            : statusFailure && statusFailure.code === "BRIDGE-UNAVAILABLE"
                ? qsTr("Nenhuma central local foi informada")
                : qsTr("A central local não respondeu")
    readonly property string statusBandDetail: statusIsLoading
        ? (statusIsSlow
            ? qsTr("A consulta já dura %1 s. Nenhuma ausência listada abaixo foi medida.")
                .arg(Math.round(statusElapsedMs / 1000))
            : qsTr("Os cartões abaixo ainda são valores de referência, não medições."))
        : statusFailureText()

    function statusFailureText() {
        const failure = statusFailure
        if (!failure || typeof failure !== "object")
            return String(failure || "")
        return failure.detail || failure.title || failure.code || ""
    }

    function pendingRows(rows) {
        // Um fallback ainda não verificado não pode afirmar ausência. O estado
        // "pending" cai no neutro de stateColor() de propósito: nem verde, nem
        // alerta.
        return (rows || []).map(function(row) {
            const copy = Object.assign({}, row)
            copy.state = "pending"
            copy.statusLabel = statusIsLoading ? qsTr("Consultando") : qsTr("Não medido")
            copy.detail = statusIsLoading
                ? qsTr("A central local ainda não publicou este estado.")
                : qsTr("Nenhuma leitura da central foi concluída; referência, não medição.")
            return copy
        })
    }

    function retryStatus() {
        // O retry não empilha consultas: se há uma em andamento, ela já é a
        // tentativa mais recente do mesmo read model.
        if (statusInFlight)
            return
        // De "error" volta a "loading"; de um estado preservado mas desatualizado
        // fica no lugar — os dados na tela continuam sendo a última verdade.
        if (statusPhase === "error")
            statusPhase = "loading"
        statusFailure = null
        refreshStatus("")
    }

    property var activeErrors: []
    // V1 / AC-134-06: com vários erros ativos só o primeiro ocupa a dobra; os
    // demais ficam agrupados numa linha que expande. Nenhum é descartado por
    // timer: o agrupamento só muda o espaço, não a informação.
    property bool errorsExpanded: false
    property var castReceivers: []
    property string selectedReceiverId: ""
    property string selectedReceiverName: ""
    property string castCaptureScope: "monitor"

    function pushError(errorObj) {
        if (!errorObj || typeof errorObj !== "object" || !errorObj.code)
            return
        var opId = errorObj.operationId || ""
        for (var i = 0; i < activeErrors.length; i++) {
            if (opId.length > 0 && activeErrors[i].operationId === opId)
                return
            if (!opId && activeErrors[i].code === errorObj.code
                    && !activeErrors[i].operationId)
                return
        }
        var copy = activeErrors.slice()
        copy.unshift(errorObj)
        activeErrors = copy.slice(0, 8)
    }

    function dismissError(code) {
        var remaining = []
        for (var i = 0; i < activeErrors.length; i++) {
            if (activeErrors[i].code !== code)
                remaining.push(activeErrors[i])
        }
        activeErrors = remaining
    }

    function isCatalogError(code) {
        return code && typeof code === "string" && code.startsWith("E-")
    }

    //: Jornada de importação ES-DE: o `inspect` devolve os esquemas, o `apply`
    //: recebe o escolhido. Estado vive aqui para o modal poder ser fechado sem
    //: deixar nada pendurado.
    property var esdeImportSchemes: []
    property int esdeImportSchemeIndex: -1
    property bool esdeImportBusy: false
    property string esdeImportNotice: ""
    /// Geração do pedido no diálogo RAIZ de importação ES-DE. O painel tem a sua
    /// (`ThemeEditorPanel.qml`), e o vínculo é o mesmo: cada disparo e cada
    /// fechamento incrementam, e a resposta só escreve se carregar a geração
    /// corrente. O pedido em voo não é cancelado — o que se descarta é o efeito
    /// dele. Sem isto o `notify` do apply, em `esdeApplyButton`, anuncia sucesso
    /// numa superfície que o usuário já fechou, e o `onClosed` de
    /// `esdeImportDialog` vê seu estado reescrito.
    property int esdeImportGeneration: 0
    property bool recoveryPromptShown: false
    property bool keyboardVisible: false

    function sectionLabel(index) {
        const section = navigationSections[index]
        return section ? section.label : qsTr("Central")
    }

    function activeTaskCount() {
        return taskItems.filter(function(job) {
            return job.state === "queued" || job.state === "running"
        }).length
    }

    function taskStateLabel(state) {
        return ({
            "queued": qsTr("Na fila"), "running": qsTr("Em andamento"),
            "succeeded": qsTr("Concluída"), "failed": qsTr("Falhou"),
            "cancelled": qsTr("Cancelada")
        })[state] || qsTr("Estado desconhecido")
    }

    function taskLabel(type) {
        return ({
            "library.scan": qsTr("Varredura da biblioteca"),
            "library.bitrot": qsTr("Verificação anti-bitrot"),
            "rom.scan": qsTr("Descoberta de ROMs"),
            "media.search": qsTr("Busca de mídia"),
            "component.apply": qsTr("Operação de componente"),
            "ui.action": qsTr("Ação da interface"),
            "content.import": qsTr("Importação de conteúdo"),
            "nsz.convert": qsTr("Conversão NSZ"),
            "steam.publish": qsTr("Publicação na Steam")
        })[type] || type
    }

    function taskProgress(job) {
        const progress = job && job.progress ? job.progress : {}
        const current = Number(progress.current || 0)
        const total = Number(progress.total || 0)
        return total > 0 ? Math.max(0, Math.min(1, current / total)) : 0
    }

    function playtimeLabel(seconds) {
        const totalMinutes = Math.floor(Math.max(0, Number(seconds || 0)) / 60)
        if (totalMinutes < 60)
            return qsTr("%1 min").arg(totalMinutes)
        const hours = Math.floor(totalMinutes / 60)
        const minutes = totalMinutes % 60
        return minutes > 0 ? qsTr("%1 h %2 min").arg(hours).arg(minutes)
            : qsTr("%1 h").arg(hours)
    }

    function continueStateLabel(state) {
        return ({
            "ready": qsTr("Pronto"),
            "interrupted": qsTr("Sessão anterior interrompida"),
            "in-progress": qsTr("Em andamento"),
            "unavailable": qsTr("Indisponível")
        })[state] || qsTr("Estado desconhecido")
    }

    function performContinueGame(game) {
        if (!game || !game.action || game.action.enabled !== true) {
            notify(game && game.action && game.action.reason
                ? game.action.reason : qsTr("Este jogo não pode ser retomado agora."), true)
            return
        }
        const contractId = game.action.kind === "steam-continue"
            ? "playtime.continue.steam"
            : game.action.kind === "steam-recover"
                ? "playtime.recover.steam"
            : game.action.kind === "emulation-continue"
                ? "playtime.continue.emulation" : ""
        if (contractId === "") {
            notify(qsTr("A origem desta sessão não possui launcher seguro."), true)
            return
        }
        requestAction(contractId, {"gameId": game.gameId}, function() {
            notify(game.action.kind === "steam-recover"
                ? qsTr("Sessão de %1 recuperada; já pode ser iniciada novamente.").arg(game.title)
                : qsTr("%1 foi iniciado").arg(game.title), false)
            refreshStatus("")
        })
    }

    function planFavorite(game) {
        if (!game || !game.gameRef)
            return
        planCollectionAction({
            "actionId": "favorite.set",
            "gameRef": game.gameRef,
            "value": game.favorite !== true
        })
    }

    function planCollectionAction(action) {
        requestAction("collections.plan", {"action": action}, function(response) {
            root.collectionPlan = response
            collectionPlanDialog.open()
        })
    }

    function planLibraryHealth() {
        requestAction("library.health.plan", {}, function(response) {
            root.libraryHealthPlan = response.plan
            libraryHealthPlanDialog.open()
        })
    }

    // A linha da quarentena é lida em massa pelo delegate; separada aqui para que
    // o gate de unidades a verifique sem abrir o diálogo.
    function auditItemLabel(item) {
        const label = qsTr("%1 · %2 · %3")
            .arg(item.category).arg(item.relativePath).arg(Sizes.bytes(item.sizeBytes))
        return item.ownerPath ? label + qsTr(" · origem: %1").arg(item.ownerPath) : label
    }

    function taskTraceSummary(job) {
        const trace = JobResultPresentation.componentJobTrace(job)
        const parts = []
        if (trace.identity)
            parts.push(qsTr("Componente: %1").arg(trace.identity))
        if (trace.artifact)
            parts.push(qsTr("Artefato: %1").arg(trace.artifact))
        if (trace.targetVersion)
            parts.push(qsTr("Alvo: %1").arg(trace.targetVersion))
        if (trace.sourceRevision)
            parts.push(qsTr("Revisão da fonte: %1").arg(trace.sourceRevision))
        if (trace.artifactDigest)
            parts.push(qsTr("SHA-256: %1…").arg(trace.artifactDigest.slice(0, 12)))
        if (trace.correlationId)
            parts.push(qsTr("Pedido: %1").arg(trace.correlationId))
        if (trace.jobId)
            parts.push(qsTr("Tarefa: %1").arg(trace.jobId))
        if (trace.planId)
            parts.push(qsTr("Plano: %1").arg(trace.planId))
        if (trace.operationId)
            parts.push(qsTr("Operação: %1").arg(trace.operationId))
        return parts.join(" · ")
    }

    function taskResultSummary(job) {
        if (job && job.type === "component.apply") {
            const outcome = JobResultPresentation.componentJobOutcome(job)
            const code = String(job.errorCode || qsTr("sem código"))
            if (outcome === "rollback-complete")
                return job.errorCode === "E-TX-VERIFY-FAILED"
                    ? qsTr("A verificação falhou; o rollback foi concluído. Código: %1.").arg(code)
                    : qsTr("A aplicação falhou; o rollback foi concluído. Código: %1.").arg(code)
            if (outcome === "rollback-failed")
                return qsTr("O rollback falhou; o estado anterior não foi confirmado. Código: %1.").arg(code)
            if (outcome === "failure-unlinked")
                return qsTr("Falhou sem operação transacional vinculada. Confira o estado antes de repetir. Código: %1.").arg(code)
            if (outcome === "failed")
                return qsTr("Falhou. Código: %1.").arg(code)
            if (outcome === "succeeded")
                return qsTr("Aplicação e verificação concluídas.")
            if (outcome === "cancelled")
                return qsTr("Cancelada; confira o estado do componente antes de repetir.")
            if (outcome === "running") {
                const progress = job.progress || {}
                if (String(job.rawState || "") === "rolling-back")
                    return qsTr("Rollback em andamento; aguarde a confirmação do estado final.")
                if (progress.stage === "downloading")
                    return Number(progress.total || 0) > 0
                        ? qsTr("Baixando: %1 de %2 bytes.").arg(progress.current || 0).arg(progress.total)
                        : qsTr("Baixando; o tamanho total ainda não foi informado.")
                if (progress.stage === "verified")
                    return qsTr("Verificação concluída; finalizando a tarefa.")
                if (progress.stage === "installing")
                    return qsTr("Aplicando o deployment do componente.")
                if (progress.stage === "protecting-rollback")
                    return qsTr("Guardando a versão atual para poder restaurá-la.")
                if (progress.stage === "preparing")
                    return qsTr("Preparando a aplicação do componente.")
            }
        }
        const result = job && job.result ? job.result : {}
        const progress = job && job.progress ? job.progress : {}
        if (job.state === "running" && Number(progress.total || 0) > 0)
            return qsTr("%1 de %2 %3").arg(progress.current || 0)
                .arg(progress.total).arg(progress.unit || qsTr("itens"))
        if (job.state === "queued")
            return qsTr("Aguardando recursos; pode ser cancelada com segurança.")
        if (job.type === "library.scan")
            return qsTr("%1 jogo(s); %2 sem identificação; %3 erro(s)")
                .arg(result.games || 0).arg(result.unidentified || 0)
                .arg(result.errors ? result.errors.length : 0)
        if (job.type === "library.bitrot")
            return qsTr("%1 arquivo(s), %2, %3 suspeito(s)")
                .arg(result.checked || 0).arg(Sizes.bytes(result.bytesRead))
                .arg(result.suspect || 0)
        if (job.type === "media.search") {
            const providerErrors = result.provider_errors || {}
            const degraded = Object.keys(providerErrors).length
            const media = degraded > 0
                ? qsTr("%1 candidato(s); %2 provider(s) degradado(s)")
                    .arg(result.candidate_count || 0).arg(degraded)
                : qsTr("%1 candidato(s) encontrado(s)").arg(result.candidate_count || 0)
            return media + " · " + mediaSearchMetadataSummary(result.metadata || {})
        }
        if (job.type === "media.global") {
            const outcome = result.outcome || "success"
            if (outcome === "degraded") {
                const interrupted = result.interrupted_providers || []
                return interrupted.length > 0
                    ? qsTr("Busca encerrada: %1 atingiu a quota e foi interrompido")
                        .arg(interrupted.join(", "))
                    : qsTr("Busca encerrada com provider(s) degradado(s); %1 jogo(s) atualizado(s)")
                        .arg(result.updated || 0)
            }
            if (outcome === "partial")
                return qsTr("Busca encerrada; %1 jogo(s) sem candidato remoto")
                    .arg(result.no_candidates || 0)
            return qsTr("Busca encerrada; %1 jogo(s) atualizado(s)").arg(result.updated || 0)
        }
        if (result.message)
            return String(result.message)
        if (job.errorCode)
            return qsTr("Código: %1. Abra os detalhes para tentar novamente.").arg(job.errorCode)
        return taskStateLabel(job.state)
    }

    // O que a busca fez com ano, gênero, desenvolvedor e descrição: o
    // resultado parcial diz o que faltou em vez de parecer sucesso.
    function mediaSearchMetadataSummary(metadata) {
        const conflicts = (metadata.conflicts || []).length
        const preserved = conflicts > 0
            ? qsTr("; %1 valor(es) manual(is) preservado(s)").arg(conflicts) : ""
        if (metadata.state === "updated")
            return qsTr("dados: %1 campo(s) atualizado(s)").arg((metadata.changed || []).length) + preserved
        if (metadata.state === "unchanged")
            return qsTr("dados sem mudança") + preserved
        if (metadata.state === "skipped-no-path")
            return qsTr("dados não gravados: jogo sem caminho")
        return qsTr("nenhum dado descritivo recebido; os existentes foram mantidos")
    }

    function refreshTasks() {
        const generation = ++taskRequestGeneration
        taskLoading = true
        taskLoadError = ""
        requestAction("jobs.list", {}, function(response) {
            if (generation !== root.taskRequestGeneration)
                return
            liveTasks = response.jobs || []
            taskLoading = false
        }, function(message) {
            if (generation !== root.taskRequestGeneration)
                return
            liveTasks = []
            taskLoadError = String(message || qsTr("Não foi possível carregar as tarefas"))
            taskLoading = false
        })
    }

    function trackLibraryScan(response) {
        // A scan that already finished answers with its result instead of a task.
        if (response && !response.jobId && typeof response.games === "number") {
            refreshStatus(qsTr("Biblioteca atualizada: %1 jogo(s)").arg(response.games))
            return
        }
        if (!response || !response.jobId) {
            notify(qsTr("A biblioteca não confirmou o início da varredura."), true)
            return
        }
        libraryScanJobId = String(response.jobId)
        refreshTasks()
        notify(qsTr("Varredura iniciada. Acompanhe em Tarefas."), false)
    }

    function pollLibraryScan() {
        if (!libraryScanJobId || libraryScanPollPending) return
        const jobId = libraryScanJobId
        libraryScanPollPending = true
        requestAction("job.status", {"jobId": jobId}, function(job) {
            libraryScanPollPending = false
            if (libraryScanJobId !== jobId) return
            if (!["completed", "failed", "cancelled", "rolled-back", "rollback-failed"].includes(String(job.rawState || ""))) return
            libraryScanJobId = ""
            refreshTasks()
            if (job.rawState === "completed")
                refreshStatus(qsTr("Biblioteca atualizada: %1 jogo(s)").arg(job.result?.games || 0))
            else
                notify(qsTr("A varredura não foi concluída. Confira Tarefas."), true)
        }, function(message) {
            libraryScanPollPending = false
            if (libraryScanJobId === jobId) libraryScanJobId = ""
            notify(message, true)
        })
    }

    function pollLibraryAudit() {
        if (root.auditJobId === "")
            return
        requestAction("job.status", {"jobId": root.auditJobId}, function(response) {
            const terminal = ["completed", "failed", "cancelled", "rolled-back",
                "rollback-failed"].indexOf(String(response.rawState || "")) >= 0
            if (!terminal)
                return
            const succeeded = String(response.rawState || "") === "completed"
                && response.result && response.result.auditPreview
            const jobId = root.auditJobId
            root.auditJobId = ""
            root.auditRunning = false
            if (succeeded && root.emulationPlan) {
                const next = Object.assign({}, root.emulationPlan, {
                    "auditPending": false,
                    "auditPreview": response.result.auditPreview
                })
                root.emulationPlan = next
                root.notify(qsTr("Auditoria concluída; revise os itens antes de higienizar."), false)
                return
            }
            if (root.emulationPlan)
                root.emulationPlan = null
            if (emulationDialog.visible)
                emulationDialog.close()
            root.notify(qsTr("A auditoria %1 não foi concluída; verifique Tarefas.").arg(jobId), true)
        }, function(message) {
            root.auditJobId = ""
            root.auditRunning = false
            if (root.emulationPlan)
                root.emulationPlan = null
            if (emulationDialog.visible)
                emulationDialog.close()
            root.notify(message, true)
        })
    }

    /// Scroll mais próximo que uma revelação por foco ajustou. Existe porque a
    /// revelação é, sozinha, um instantâneo: ver `revalidateFocusedReveal`.
    property var focusedRevealScroll: null

    function ensureFocusedItemVisible(item) {
        if (!item)
            return
        let revelado = null
        let ancestor = item.parent
        while (ancestor && ancestor !== root.contentItem) {
            if (ancestor.contentY !== undefined && ancestor.contentItem
                    && ancestor.height !== undefined) {
                if (!revelado)
                    revelado = ancestor
                const point = item.mapToItem(ancestor.contentItem, 0, 0)
                const top = point.y - 12
                const bottom = point.y + item.height + 12
                if (top < ancestor.contentY)
                    ancestor.contentY = Math.max(0, top)
                else if (bottom > ancestor.contentY + ancestor.height)
                    ancestor.contentY = Math.min(
                        Math.max(0, ancestor.contentHeight - ancestor.height),
                        bottom - ancestor.height
                    )
            }
            ancestor = ancestor.parent
        }
        // Registrado sempre, mesmo quando não houve rolagem: o que tem de voltar a
        // validar é o foco que está AQUI, e a banda dele pode mudar depois.
        root.focusedRevealScroll = revelado
    }

    /// Revelar pelo foco é o mecanismo, e ele é um instantâneo:
    /// `onActiveFocusItemChanged` só dispara quando o foco MUDA. Se a banda do
    /// scroll muda com o foco já instalado — a faixa de atenção aparece quando o
    /// `/status` chega (94 px medidos na janela do Deck), os cartões de diagnóstico
    /// crescem a coluna, ou a janela é redimensionada no Modo Desktop, o controle
    /// focado sai da área que clipa e nenhum sinal o traz de volta, com o `contentY`
    /// ainda tendo folga para rolar. Medido: banda 337 → 217 px com o alvo inteiro
    /// em 277..325, ou seja 108 px abaixo do pé da tela, e parado ali por 4 000 ms.
    /// Quem segura o foco revalida, então; a banda é que avisa.
    function revalidateFocusedReveal() {
        if (!root.activeFocusItem)
            return
        Qt.callLater(function() {
            root.ensureFocusedItemVisible(root.activeFocusItem)
        })
    }

    /// Guarda de navegação do importador ES-DE: o passo do D-pad só anda entre
    /// controles deste diálogo. São duas pontas porque o rodapé fixo não é
    /// descendente do corpo rolável — percorrer só o corpo deixaria Cancelar e
    /// Importar fora do alcance, e percorrer sem guarda atravessaria para a tela
    /// atrás do modal.
    function itemInEsdeImportDialog(item) {
        let current = item
        while (current) {
            if (current === esdeImportScroll || current === esdeImportFooter)
                return true
            current = current.parent
        }
        return false
    }

    function rememberDialogInvoker() {
        const active = root.activeFocusItem
        if (active)
            dialogInvoker = active
    }

    // Um modal que abre sem levar o foco deixa quem navega por teclado ou pelo
    // controle do lado de fora: o Tab segue percorrendo a tela atras do modal, e
    // nao ha focus trap nenhum porque o foco nunca entrou.
    function focusDialogContent(dialog) {
        if (!dialog)
            return
        Qt.callLater(function() {
            if (!dialog.visible || !dialog.contentItem)
                return
            const target = firstFocusableIn(dialog.contentItem, 0)
            if (target)
                target.forceActiveFocus(Qt.TabFocusReason)
            else
                dialog.contentItem.forceActiveFocus(Qt.TabFocusReason)
        })
    }

    function firstFocusableIn(item, depth) {
        if (!item || depth > 30)
            return null
        if (item.enabled === true && item.visible === true
                && item.activeFocusOnTab === true)
            return item
        const kids = item.children
        if (!kids)
            return null
        for (let i = 0; i < kids.length; i++) {
            const found = firstFocusableIn(kids[i], depth + 1)
            if (found)
                return found
        }
        return null
    }

    function restoreDialogFocus() {
        const invoker = dialogInvoker
        Qt.callLater(function() {
            if (invoker && invoker.visible && invoker.enabled)
                invoker.forceActiveFocus(Qt.TabFocusReason)
        })
    }

    Connections {
        target: root
        function onActiveFocusItemChanged() {
            const item = root.activeFocusItem
            if (item)
                Qt.callLater(function() {
                    root.ensureFocusedItemVisible(item)
                })
        }
    }

    // A banda que clipa é o que muda debaixo do foco: altura do scroll (faixa de
    // atenção, redimensionamento) e extento do conteúdo (cartões que chegam do
    // `/status`). Os dois sinais revalidam o mesmo instantâneo.
    Connections {
        target: root.focusedRevealScroll
        function onHeightChanged() {
            root.revalidateFocusedReveal()
        }
        function onContentHeightChanged() {
            root.revalidateFocusedReveal()
        }
    }

    signal planRequested(string profile)
    signal recoveryRequested()
    signal keyboardRequested(string language)

    function parseArguments() {
        const args = Qt.application.arguments
        const marker = args.indexOf("--steamzero-status")
        let seeded = false
        if (marker >= 0 && marker + 1 < args.length) {
            try {
                desktopStatus = JSON.parse(args[marker + 1])
                seeded = true
            } catch (error) {
                notify(qsTr("Status inválido; modo observador mantido"), true)
            }
        }
        const apiMarker = args.indexOf("--steamzero-api")
        const tokenMarker = args.indexOf("--steamzero-token")
        const sectionMarker = args.indexOf("--steamzero-section")
        const steamAreaMarker = args.indexOf("--steamzero-steam-area")
        if (apiMarker >= 0 && apiMarker + 1 < args.length)
            apiUrl = args[apiMarker + 1]
        if (tokenMarker >= 0 && tokenMarker + 1 < args.length)
            apiToken = args[tokenMarker + 1]
        if (sectionMarker >= 0 && sectionMarker + 1 < args.length) {
            const section = args[sectionMarker + 1]
            const requested = sectionIndexOf(section === "library-add" ? "emulators" : section)
            if (requested >= 0)
                sectionIndex = requested
            if (section === "library-add")
                Qt.callLater(function() { emulationPage.openLibraryFolder() })
        }
        if (steamAreaMarker >= 0 && steamAreaMarker + 1 < args.length
                && ["performance", "controls", "library", "desktop"]
                    .indexOf(args[steamAreaMarker + 1]) >= 0)
            steamArea = args[steamAreaMarker + 1]
        ensureSelections()
        if (apiUrl !== "" && apiToken !== "") {
            Qt.callLater(function() { refreshStatus("") })
        } else if (seeded) {
            // Um status semeado na linha de comando É o estado medido: tratá-lo
            // como "carregando para sempre" esconderia dados reais.
            statusPhase = "ready"
        } else {
            // Sem bridge e sem seed não há consulta possível: é erro declarável,
            // e a faixa de "Central desconectada" continua informando o operador.
            statusPhase = "error"
            statusFailure = {"code": "BRIDGE-UNAVAILABLE",
                "detail": qsTr("Nenhuma central local foi informada ao iniciar a interface.")}
        }
        if (desktopStatus.recoveryRequired) {
            recoveryPromptShown = true
            Qt.callLater(recoveryDialog.open)
        }
    }

    function notify(message, isError, errorObj) {
        if (errorObj && typeof errorObj === "object" && errorObj.code) {
            pushError(errorObj)
            return
        }
        if (isError && typeof message === "string" && root.isCatalogError(message)) {
            pushError({"code": message, "title": message, "what": "", "impact": "",
                "autoAction": "", "manualAction": "", "probableCause": "", "operationId": ""})
            return
        }
        lastRequest = message
        lastRequestIsError = isError === true
        feedbackTimer.restart()
    }

    function recordActionFailure(actionId, message) {
        const current = liveTasks !== null ? liveTasks.slice()
            : (emulationData && emulationData.jobs ? emulationData.jobs.slice() : [])
        const now = new Date().toISOString()
        current.unshift({
            "jobId": "ui-" + Date.now() + "-" + current.length,
            "type": "ui.action",
            "state": "failed",
            "rawState": "failed",
            "priority": "interactive",
            "progress": null,
            "errorCode": "E-UI-ACTION",
            "result": {"message": String(message), "actionId": actionId},
            "canCancel": false,
            "canRetry": false,
            "createdAt": now,
            "updatedAt": now
        })
        liveTasks = current.slice(0, 20)
    }

    function errorObject(response) {
        if (!response || response.error === undefined)
            return null
        if (typeof response.error === "object" && response.error !== null)
            return response.error
        return null
    }

    function errorMessage(response, fallback) {
        if (!response || response.error === undefined)
            return fallback
        if (typeof response.error === "string")
            return response.error
        const err = response.error
        return err.title || err.detail || err.code || fallback
    }

    function request(method, path, payload, callback, errorCallback) {
        if (!apiUrl || !apiToken) {
            var msg = qsTr("Bridge local indisponível; nenhuma mudança foi feita")
            bridgeUnavailable = true
            if (!errorCallback || errorCallback(msg, 0) !== true)
                notify(msg, true)
            return
        }
        bridgeUnavailable = false
        const xhr = new XMLHttpRequest()
        let completed = false
        pendingRequests += 1
        // GET não carrega corpo: o payload vira query string codificada. Sem
        // isto, ações declaradas com method=GET precisariam montar a URL à mão
        // e escapariam do envelope de ações.
        const isGet = String(method).toUpperCase() === "GET"
        const query = isGet ? queryStringFor(payload) : ""
        xhr.open(method, apiUrl + path + query)
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.setRequestHeader("X-SteamZero-Token", apiToken)
        xhr.timeout = 60000

        function finish() {
            if (completed)
                return false
            completed = true
            root.pendingRequests = Math.max(0, root.pendingRequests - 1)
            return true
        }

        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE || !finish())
                return
            try {
                const response = JSON.parse(xhr.responseText)
                if (xhr.status < 200 || xhr.status >= 300) {
                    var errObj = root.errorObject(response)
                    var msg = root.errorMessage(response, qsTr("Ação recusada"))
                    if (!errorCallback || errorCallback(errObj ? errObj : msg, xhr.status) !== true)
                        root.notify(msg, true, errObj)
                    return
                }
                callback(response)
            } catch (error) {
                var msg = qsTr("Resposta inválida; nenhuma mudança adicional foi feita")
                if (!errorCallback || errorCallback(msg, xhr.status) !== true)
                    root.notify(msg, true)
            }
        }
        xhr.onerror = function() {
            if (finish()) {
                const message = qsTr("A central local não respondeu; o estado foi preservado")
                if (!errorCallback || errorCallback(message, 0) !== true)
                    root.notify(message, true)
            }
        }
        xhr.ontimeout = function() {
            if (finish()) {
                const message = qsTr("A operação excedeu o tempo esperado; verifique o estado antes de repetir")
                if (!errorCallback || errorCallback(message, 0) !== true)
                    root.notify(message, true)
            }
        }
        xhr.send(isGet ? "" : JSON.stringify(payload || {}))
    }

    function queryStringFor(payload) {
        if (!payload || typeof payload !== "object")
            return ""
        const parts = []
        for (const key in payload) {
            const value = payload[key]
            if (value === undefined || value === null)
                continue
            parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(String(value)))
        }
        return parts.length > 0 ? "?" + parts.join("&") : ""
    }

    function backendAction(actionId) {
        const actions = uiContracts && uiContracts.byId ? uiContracts.byId : {}
        return actions[actionId] || null
    }

    function stableActionValue(value) {
        if (value === null)
            return "null"
        if (Array.isArray(value)) {
            return "[" + value.map(function(item) {
                const serialized = stableActionValue(item)
                return serialized === undefined ? "null" : serialized
            }).join(",") + "]"
        }
        if (typeof value === "object") {
            const keys = Object.keys(value).sort()
            const fields = []
            keys.forEach(function(key) {
                const serialized = stableActionValue(value[key])
                if (serialized !== undefined)
                    fields.push(JSON.stringify(key) + ":" + serialized)
            })
            return "{" + fields.join(",") + "}"
        }
        return JSON.stringify(value)
    }

    function actionRequestKey(actionId, payload) {
        return String(actionId) + ":" + stableActionValue(payload || {})
    }

    function actionIsPending(actionId, payload) {
        return pendingActionKeys[actionRequestKey(actionId, payload)] === true
    }

    function setActionPending(actionId, payload, pending) {
        const key = actionRequestKey(actionId, payload)
        const next = Object.assign({}, pendingActionKeys)
        if (pending)
            next[key] = true
        else
            delete next[key]
        pendingActionKeys = next
    }

    function openLauncher() {
        root.requestAction("launcher.open", {}, function(response) {
            if (response.status === "already-open")
                root.notify(qsTr("O Launcher já está aberto."), false)
        })
    }

    function minecraftPreparationResult(componentId, response) {
        emulationPage.minecraftRows.updatePreparation(componentId, response)
        if (response.status === "preparing")
            return
        if (response.status === "requested") {
            root.refreshStatus(qsTr("Cliente aberto para este perfil."))
        } else {
            root.notify(response.message || qsTr("O cliente não ficou pronto."), true)
            root.refreshStatus("")
        }
    }

    function applyRobloxView(response) {
        emulationPage.robloxPending = false
        if (response && Array.isArray(response.favorites))
            emulationPage.robloxView = response
    }

    function refreshRobloxFavorites() {
        emulationPage.robloxPending = true
        if (!root.requestAction("roblox.favorites", {}, function(response) {
            root.applyRobloxView(response)
        }, function() {
            emulationPage.robloxPending = false
            return false
        }))
            emulationPage.robloxPending = false
    }

    function submitRoblox(actionId, payload) {
        emulationPage.robloxPending = true
        const started = root.requestAction(actionId, payload, function(response) {
            if (actionId === "roblox.favorite.save")
                emulationPage.robloxLinkDraft = ""
            if (response && Array.isArray(response.favorites))
                root.applyRobloxView(response)
            else if (emulationPage.servicePlatformId === "roblox")
                root.refreshRobloxFavorites()
            else
                emulationPage.robloxPending = false
            if (response && response.status === "requested")
                root.notify(response.route === "client"
                    ? qsTr("Cliente Roblox solicitado.")
                    : qsTr("Página do Roblox solicitada."))
        }, function() {
            emulationPage.robloxPending = false
            return false
        })
        if (!started)
            emulationPage.robloxPending = false
    }

    function requestAction(actionId, payload, callback, errorCallback) {
        const action = backendAction(actionId)
        if (!action || action.applicability !== "applicable" || action.enabled !== true
                || !action.endpoint || !action.method) {
            const message = action && action.reason
                ? action.reason
                : qsTr("A bridge não publicou o contrato %1; nenhuma mudança foi feita.").arg(actionId)
            recordActionFailure(actionId, message)
            if (errorCallback)
                errorCallback(message)
            notify(message, true)
            return false
        }
        const mutation = String(action.method).toUpperCase() !== "GET"
        if (mutation && actionIsPending(actionId, payload))
            return false
        if (mutation)
            setActionPending(actionId, payload, true)
        request(action.method, action.endpoint, payload, function(response) {
            if (mutation)
                setActionPending(actionId, payload, false)
            if (response && response.library && response.library.status === "queued")
                root.trackLibraryScan(response.library)
            else if (response && response.library && response.library.status === "not-started")
                root.notify(qsTr("Alteração salva. Atualize a biblioteca em seguida: %1")
                    .arg(response.library.reason || ""), true)
            callback(response)
        }, function(errArg, status) {
            if (mutation)
                setActionPending(actionId, payload, false)
            var errObj = (errArg && typeof errArg === "object" && errArg.code) ? errArg : null
            var msg = errObj
                ? root.errorMessage({"error": errObj}, qsTr("Ação recusada"))
                : (typeof errArg === "string" ? errArg : qsTr("Ação recusada"))
            if (errorCallback && errorCallback(msg, status) === true)
                return true
            root.recordActionFailure(actionId, msg)
            if (errObj)
                root.pushError(errObj)
            else
                root.notify(msg, true)
            return false
        })
        return true
    }

    function localPath(url) {
        const value = String(url || "")
        if (!value.startsWith("file://"))
            return ""
        return decodeURIComponent(value.replace(/^file:\/\/(?:localhost)?/, ""))
    }

    function beginDiagnosticsExport(kind) {
        diagnosticsKind = kind
        diagnosticsExportDialog.open()
    }

    function openDoctorAction(check) {
        const action = check && check.action ? check.action : null
        if (!action || action.enabled !== true)
            return
        if (action.target === "system.operations") {
            taskDrawer.open()
            return
        }
        if (action.target === "system.diagnostics.export") {
            beginDiagnosticsExport("state")
            return
        }
        notify(qsTr("Esta orientação não possui uma rota segura publicada."), true)
    }

    function drainStatusRefresh() {
        // A leitura que acabou de resolver era mais antiga que a última mutação.
        // Relê uma vez — e só uma, porque a fila não cresce.
        if (!statusRefreshQueued)
            return
        statusRefreshQueued = false
        refreshStatus("")
    }

    function refreshStatus(message) {
        // RC-01: duas consultas sobrepostas deixariam "o último estado"
        // indefinido — a mais lenta poderia chegar por último e regravar uma
        // leitura mais nova. A consulta em andamento vale; a nova não é emitida.
        if (statusInFlight) {
            // Mas a nova também não pode ser jogada fora: uma mutação confirmada
            // precisa chegar ao estado apresentado, senão a tela afirma "feito"
            // com os dados de antes. Fica um pedido coerçado para quando a
            // leitura em andamento resolver — sucesso ou falha dela.
            statusRefreshQueued = true
            // Descartar a re-consulta não podia descartar a confirmação de uma
            // mutação: a operação já aconteceu e o usuário precisa saber. Sai
            // agora, uma vez; a relênia não a repete.
            if (message)
                notify(message, false)
            return
        }
        statusInFlight = true
        statusAttempt += 1
        statusStartedAt = Date.now()
        statusElapsedMs = 0
        // /status é o único bootstrap: ele entrega o próprio catálogo de contratos.
        request("GET", "/status", {}, function(response) {
            statusInFlight = false
            statusElapsedMs = Date.now() - statusStartedAt
            statusPhase = "ready"
            statusStale = false
            statusFailure = null
            statusBandFailureCode = ""
            desktopStatus = response
            liveTasks = null
            currentPlan = null
            ensureSelections()
            if (desktopStatus.recoveryRequired && !recoveryPromptShown) {
                recoveryPromptShown = true
                recoveryDialog.open()
            }
            if (message)
                notify(message, false)
            drainStatusRefresh()
        }, function(failure) {
            statusInFlight = false
            statusElapsedMs = Date.now() - statusStartedAt
            statusFailure = failure && typeof failure === "object"
                ? failure : {"code": "", "detail": String(failure)}
            statusBandFailureCode = String(statusFailure.code || "")
            // Uma falha depois de já ter dados reais não apaga a última verdade:
            // o shell continua mostrando o estado medido, agora marcado como
            // desatualizado. Sem resposta bem-sucedida anterior não há o que
            // preservar — os fallbacks nunca viram "dados".
            if (statusHasData)
                statusStale = true
            else
                statusPhase = "error"
            drainStatusRefresh()
        })
    }

    function ensureSelections() {
        if (emulatorItems.length > 0) {
            const emulatorId = selectedEmulator ? selectedEmulator.id : ""
            selectedEmulator = emulatorItems.find(function(row) { return row.id === emulatorId })
                || emulatorItems[0]
        }
        if (steamItems.length > 0) {
            const steamId = selectedSteam ? selectedSteam.id : ""
            selectedSteam = steamItems.find(function(row) { return row.id === steamId })
                || steamItems[0]
        }
    }

    function filterRows(rows, filter) {
        if (filter === 1)
            return rows.filter(function(row) {
                return ["attention", "unsupported", "blocked", "missing"].indexOf(row.state) >= 0
            })
        if (filter === 2)
            return rows.filter(function(row) {
                return ["installed", "available", "running"].indexOf(row.state) >= 0
            })
        return rows
    }

    function attentionCount(rows) {
        return rows.filter(function(row) {
            return ["attention", "unsupported", "blocked", "missing"].indexOf(row.state) >= 0
        }).length
    }

    function readyCount(rows) {
        return rows.filter(function(row) {
            return ["installed", "available", "running"].indexOf(row.state) >= 0
        }).length
    }

    function stateColor(state) {
        if (["installed", "available", "running", "healthy"].indexOf(state) >= 0)
            return greenColor
        if (["attention", "unsupported", "blocked", "missing"].indexOf(state) >= 0)
            return amberColor
        if (state === "failed")
            return redColor
        return mutedColor
    }

    function _channelLuminance(value) {
        return value <= 0.03928 ? value / 12.92
                                : Math.pow((value + 0.055) / 1.055, 2.4)
    }

    // Os parâmetros são tipados como `color` de propósito: um literal "#24180b"
    // chega como texto, `value.r` é indefinido e a razão vira NaN. Com NaN toda
    // comparação abaixo falha em silêncio e `_contrastTextColor` devolvia
    // `backgroundColor` — escuro sobre escuro em tema escuro. Era o aviso de
    // perfil e o rodapé "quase indistinguíveis do fundo" da auditoria UX-01.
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

    // Mantém a cor preferida quando já é legível sobre a superfície.
    function _readableOn(preferred: color, surface: color): color {
        return _contrastRatio(preferred, surface) >= 4.5 ? preferred : _contrastTextColor(surface)
    }

    function _contrastTextColor(surface: color): color {
        return _contrastRatio(textColor, surface)
            >= _contrastRatio(backgroundColor, surface)
            ? textColor : backgroundColor
    }

    function stateIcon(state) {
        if (["installed", "available", "running", "healthy"].indexOf(state) >= 0)
            return "dialog-ok-apply"
        if (["attention", "unsupported", "blocked", "missing"].indexOf(state) >= 0)
            return "dialog-warning"
        if (state === "failed")
            return "dialog-error"
        return "dialog-information"
    }

    function truthStateLabel(state) {
        if (state === "ready" || state === "applied")
            return qsTr("pronto")
        if (state === "degraded")
            return qsTr("degradado")
        if (state === "stale")
            return qsTr("desatualizado")
        if (state === "unapplied")
            return qsTr("não aplicado")
        return qsTr("desconhecido")
    }

    function brandAsset(iconName) {
        const assets = {
            "dolphin-emu": "../assets/dolphin-emu.svg",
            "duckstation": "../assets/duckstation.svg",
            "retroarch": "../assets/retroarch.svg",
            "steam": "../assets/steam.svg"
        }
        return assets[iconName] || ""
    }

    function commandPreview(plan) {
        if (!plan || !plan.action || !plan.action.commands)
            return ""
        return plan.action.commands.map(function(command) { return command.join(" ") }).join("\n")
    }

    function deviceSummary() {
        const context = desktopStatus.context || {}
        const parts = []
        parts.push(context.deviceKind && context.deviceKind.indexOf("deck-") === 0 ? "Deck LCD" : "Linux")
        const displays = context.displays || []
        const external = displays.find(function(display) { return display.connected && !display.internal })
        if (external)
            parts.push(qsTr("Monitor %1 conectado").arg(external.name))
        parts.push(qsTr("Modo Desktop"))
        return parts.join("  •  ")
    }

    function formatBytes(value) {
        return Sizes.bytes(value)
    }

    function resourceClassDetail(row) {
        if (!row)
            return ""
        const parts = []
        const lifecycle = row.lifecycle || {}
        const running = Number(lifecycle.running || 0)
        const zombies = Number(lifecycle.zombie || 0)
        if (running > 0)
            parts.push(qsTr("%1 em execução").arg(running))
        if (zombies > 0)
            parts.push(qsTr("%1 zumbi").arg(zombies))
        const swap = Number(row.swapBytes || 0)
        if (swap > 0)
            parts.push(qsTr("swap %1").arg(formatBytes(swap)))
        if (row.memoryMetric === "unavailable")
            parts.push(qsTr("memória indisponível"))
        else if (row.memoryMetric === "rss-fallback")
            parts.push(qsTr("PSS indisponível; RSS usado"))
        return parts.join("  •  ")
    }

    function performRowAction(row) {
        if (!row || !row.action)
            return
        if (row.action.enabled === false) {
            notify(row.action.reason
                ? row.action.reason
                : qsTr("Esta ação ainda não está disponível."), true)
            return
        }
        const action = row.action
        // Workspace de emulação publica action.id (ex.: emulator.install:dolphin)
        // sem action.kind. O caminho canônico é performEmulationAction.
        if (action.id && (!action.kind || action.kind === "")) {
            performEmulationAction(action)
            return
        }
        const kind = action.kind
        if (kind === "component-plan") {
            requestAction("component.plan", {
                "componentId": row.id,
                "action": action.operation || "install"
            }, function(response) {
                componentPlan = response.plan
                componentDialog.open()
            })
        } else if (kind === "component-verify") {
            requestAction("component.verify", {"componentId": row.id}, function(response) {
                notify(response.verified
                    ? qsTr("%1 está íntegro").arg(row.name)
                    : qsTr("%1 exige atenção").arg(row.name), !response.verified)
                refreshStatus("")
            })
        } else if (kind === "component-launch") {
            requestAction("component.launch", {"componentId": row.id}, function(response) {
                notify(qsTr("%1 foi aberto").arg(row.name), false)
            })
        } else if (kind === "steam-open") {
            requestAction("steam.open", {"target": action.target}, function(response) {
                notify(qsTr("Steam aberto com segurança"), false)
                refreshStatus("")
            })
        } else if (kind === "steamzero-frontend-shortcut") {
            // Publica ou remove o atalho que abre a própria central pela Steam.
            // Passa pelo fluxo de plano+confirmação como toda mutação: escrever
            // no shortcuts.vdf de alguém sem revisão seria a única ação da tela
            // a mudar arquivo do usuário sem ele ver o que muda.
            performEmulationAction({
                "id": "steam.frontend-shortcut.sync",
                "enabled": true,
                "selected": action.selected === true
            })
        } else if (kind === "keyboard") {
            openKeyboard()
        } else {
            notify(qsTr("Ação %1 não tem rota na central; nenhuma mudança foi feita.")
                .arg(kind || action.id || qsTr("desconhecida")), true)
        }
    }

    function performEmulationAction(action) {
        if (!action || action.enabled !== true) {
            notify(action && action.reason
                ? action.reason : qsTr("Esta ação de emulação ainda não está disponível."), true)
            return
        }
        if (action.id === "emulation.refresh") {
            refreshStatus(qsTr("Ambiente de emulação atualizado"))
            return
        }
        if (action.id === "requirements.verify") {
            // D-27: nada de sucesso presumido. A verificação é uma leitura real
            // (o mesmo caminho que apura prontidão no servidor); a tela mostra o
            // veredito efetivamente apurado, não o rótulo que gostaríamos de ver.
            requestAction("requirements.verify", {}, function(response) {
                const state = response && response.state ? response.state : "unverified"
                const label = response && response.statusLabel
                    ? response.statusLabel : qsTr("Verificação não concluída")
                const cause = response && response.readiness && response.readiness.cause
                notify(cause ? label + ": " + cause : label, state !== "ready")
                refreshStatus("")
            })
            return
        }
        // Navegação para a plataforma. É tratada aqui, e não só no clique do
        // card, para que a ação publicada tenha rota de verdade: qualquer
        // superfície que despache o payload chega ao mesmo lugar.
        if (action.id.indexOf("platform.open:") === 0) {
            const platformId = action.id.slice("platform.open:".length)
            sectionIndex = sectionIndexOf("emulators")
            if (!emulationControl.openPlatformFromGlobal(platformId))
                notify(qsTr("A plataforma %1 não está no workspace publicado; "
                    + "nada foi alterado.").arg(platformId), true)
            return
        }
        if (action.id === "open-credential-dialog") {
            credentialDialog.refresh()
            credentialDialog.open()
            return
        }
        if (action.id === "library.scan") {
            requestAction("library.scan", {}, function(response) {
                root.trackLibraryScan(response)
            })
            return
        }
        if (action.id.indexOf("emulator.launch:") === 0) {
            const emulatorId = action.id.split(":")[1]
            requestAction("emulator.launch", {"emulatorId": emulatorId},
                    function(response) {
                notify(qsTr("Emulador aberto"), false)
            })
            return
        }
        if (action.id.indexOf("game.launch:") === 0) {
            const gameId = action.id.split(":")[1]
            requestAction("game.launch", {"gameId": gameId},
                    function(response) {
                notify(qsTr("Jogo iniciado com %1").arg(response.emulatorId), false)
            })
            return
        }
        if (action.id.indexOf("cloud.launch:") === 0) {
            const platformId = action.id.slice("cloud.launch:".length)
            requestAction("cloud.launch", {"platformId": platformId},
                    function() {
                notify(qsTr("Serviço cloud aberto; conta e rede não verificadas."), false)
            })
            return
        }
        if (action.id.indexOf("emulator.stop:") === 0) {
            const emulatorId = action.id.split(":")[1]
            requestAction("emulator.stop", {"emulatorId": emulatorId},
                    function() {
                refreshStatus(qsTr("Emulador encerrado"))
            })
            return
        }
        if (action.id.indexOf("emulator.install:") === 0
                || action.id.indexOf("emulator.update:") === 0
                || action.id.indexOf("emulator.uninstall:") === 0
                || action.id.indexOf("emulator.repair:") === 0) {
            const parts = action.id.split(":")
            let lifecycleAction = parts[0].split(".")[1]
            if (lifecycleAction === "repair")
                lifecycleAction = "update"
            requestAction("emulator.plan", {
                "emulatorId": parts[1], "action": lifecycleAction
            }, function(response) {
                emulationPlan = response.plan
                emulationDialog.open()
            })
            return
        }
        if (["library.root.add", "keys.import", "keys.repair", "firmware.import", "firmware.download", "nsz.install", "nsz.convert",
                "content.update.import", "content.dlc.import", "content.save.import",
                "content.shader.import", "storage.recover", "game.emulator.set", "game.atari-presentation.set",
                "game.atari-controller.set", "game.mega-drive-controller.set", "game.master-system-controller.set",
                "game.nes-presentation.set", "game.nes-hd-pack.set",
                "game.gba-solar.set",
                "game.game-gear-screen.set",
                "game.game-boy-display.set",
                "mod.import", "cheat.import",
                "game.steam.set", "steam.shortcuts.sync", "cloud.shortcuts.sync",
                "steam.frontend-shortcut.sync"]
            .indexOf(action.id) >= 0
                || action.id.indexOf("content.state:") === 0
                || action.id.indexOf("mod.state:") === 0
                || action.id.indexOf("mod.remove:") === 0
                || action.id.indexOf("cheat.state:") === 0
                || action.id.indexOf("cheat.remove:") === 0
                || action.id.indexOf("cheat.catalog.install:") === 0
                || action.id.indexOf("mod.catalog.prepare:") === 0
                || action.id.indexOf("mod.catalog.install:") === 0
                || action.id.indexOf("extras.catalog.search:") === 0
                || action.id.indexOf("game.delete:") === 0
                || action.id.indexOf("game.media.search:") === 0
                || action.id.indexOf("game.media.import:") === 0
                || action.id.indexOf("game.media.select:") === 0
                || action.id.indexOf("game.media.clear:") === 0
                || action.id.indexOf("game.media.publish-steam:") === 0
                || action.id.indexOf("game.media.unpublish-steam:") === 0
                || action.id.indexOf("media.") === 0
                || action.id.indexOf("library.root.") === 0
                || action.id.indexOf("library.file.") === 0
                || action.id.indexOf("game.save.") === 0
                || action.id.indexOf("game.shader.") === 0
                || action.id === "game.emulator.default"
                || action.id === "game.emulator.clear_default"
                || action.id === "emulation.global.set-auto-publish-steam"
                || action.id === "emulation.global.set-prefer-native-nca"
                || action.id === "steam.frontend-shortcut.sync") {
            const payload = {
                "actionId": action.id,
                "path": action.path || "",
                "titleId": action.titleId || "",
                "emulatorId": action.emulatorId || "",
                "version": action.version || "",
                "gameId": action.gameId || (action.id.indexOf("game.delete:") === 0
                    ? action.id.split(":")[1] : ""),
                "selected": action.selected === true,
                "value": action.value === true,
                "overwrite": action.overwrite === true,
                "approvedPaths": action.approvedPaths || [],
                "deferAudit": action.id.indexOf("library.root.audit:") === 0,
                "steamUserId": action.steamUserId || "",
                "mediaKinds": action.mediaKinds || []
            }
            if (action.id === "library.file.add")
                payload.platformId = action.platformId || ""
            if (["game.atari-presentation.set", "game.nes-presentation.set", "game.nes-hd-pack.set", "game.gba-solar.set",
                    "game.game-gear-screen.set", "game.game-boy-display.set"].includes(action.id))
                payload.presentationId = action.presentationId
            if (["game.atari-controller.set", "game.mega-drive-controller.set",
                    "game.master-system-controller.set"].includes(action.id)) {
                payload.controllerId = action.controllerId
                payload.port = action.port
            }
            requestAction("emulation.action.plan", payload, function(response) {
                emulationPage.setActionMessage(action.id, "")
                root.auditJobId = ""
                root.auditRunning = false
                emulationPlan = response.plan
                emulationDialog.open()
            }, function(message) {
                emulationPage.setActionMessage(action.id, message)
            })
            return
        }
        notify(action.reason || qsTr("Ação de emulação não reconhecida; nada foi alterado."), true)
    }

    function beginConflictResolution() {
        if (!desktopStatus.conflictActions || desktopStatus.conflictActions.length === 0) {
            notify(qsTr("Este conflito não possui correção automática allowlisted"), true)
            return
        }
        const action = desktopStatus.conflictActions[0]
        requestAction("desktop.conflict.plan", {"actionId": action.actionId}, function(response) {
            conflictPlan = response.plan
            conflictDialog.open()
        })
    }

    property var gamemodePlan: null

    function beginGamemodeReturn() {
        requestAction("session.select", {"target": "steam"}, function(response) {
            gamemodePlan = response
            gamemodeDialog.open()
        })
    }

    function beginQuickReset() {
        requestAction("desktop.profile.plan", {"profile": "safe"}, function(response) {
            currentPlan = response.plan
            resetDialog.open()
        })
    }

    function beginLsfgInstall() {
        requestAction("lsfg.plan", {}, function(response) {
            lsfgPlan = response.plan
            lsfgDialog.open()
        })
    }

    function openKeyboard(language) {
        keyboardRequested(language || "")
        requestAction("keyboard.toggle", {"action": "toggle", "language": language || ""}, function(response) {
            keyboardVisible = response.action === "show"
            notify(qsTr("Teclado %1 por %2").arg(
                keyboardVisible ? qsTr("aberto") : qsTr("fechado")
            ).arg(response.provider || "steamzero"), false)
        })
    }

    Timer {
        id: statusElapsedTimer
        interval: 1000
        repeat: true
        running: root.statusInFlight
        triggeredOnStart: true
        onTriggered: root.statusElapsedMs = Date.now() - root.statusStartedAt
    }

    Component.onCompleted: parseArguments()

    Timer {
        id: feedbackTimer
        interval: root.lastRequestIsError ? 10000 : 5000
        onTriggered: root.lastRequest = ""
    }

    Dialog {
        id: conflictDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(conflictDialog)
        onClosed: {
            // Fechar por Escape ou pelo botao B tem de deixar o estado tao
            // limpo quanto o botao Cancelar deixa.
            root.conflictPlan = null
            root.restoreDialogFocus()
        }
        title: qsTr("Resolver conflito de controle")
        modal: true
        width: Math.min(root.width - 48, 720)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton

        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.amberColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("O SteamZero continuará em modo observador até o watcher deixar de controlar display e entrada.")
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Label {
                text: root.conflictPlan ? root.conflictPlan.action.unit : ""
                color: root.amberColor
                font.bold: true
                wrapMode: Text.WrapAnywhere
                Layout.fillWidth: true
                Accessible.name: qsTr("Serviço conflitante: %1").arg(text)
            }
            TextArea {
                text: root.commandPreview(root.conflictPlan)
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.WrapAnywhere
                inputMethodHints: Qt.ImhNone
                onActiveFocusChanged: { if (activeFocus && root.touchMode) Qt.inputMethod.show() }
                color: root.textColor
                background: Rectangle { color: root.backgroundColor; radius: 8; border.color: root.borderColor }
                Layout.fillWidth: true
                Layout.minimumHeight: 96
                Accessible.name: qsTr("Comandos exatos que serão executados")
            }
            Label {
                text: qsTr("Se uma etapa falhar, o estado anterior será restaurado.")
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: conflictDialog.close()
                }
                Button {
                    text: qsTr("Desativar e verificar novamente")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: {
                        if (!root.conflictPlan)
                            return
                        root.requestAction("desktop.conflict.apply", {
                            "planId": root.conflictPlan.planId,
                            "confirmToken": root.conflictPlan.confirmToken
                        }, function(response) {
                            root.conflictPlan = null
                            conflictDialog.close()
                            root.refreshStatus(qsTr("Serviço conflitante desativado; Desktop liberado"))
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: componentDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(componentDialog)
        onClosed: {
            // Fechar por Escape ou pelo botao B tem de deixar o estado tao
            // limpo quanto o botao Cancelar deixa.
            root.componentPlan = null
            root.restoreDialogFocus()
        }
        title: root.componentPlan
            ? (root.componentPlan.action === "install" ? qsTr("Revisar instalação") : qsTr("Revisar atualização"))
            : qsTr("Revisar componente")
        modal: true
        width: Math.min(root.width - 48, 720)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.cyanDarkColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("O plano usa Flatpak do usuário, commit pinado, verificação e rollback.")
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            TextArea {
                text: root.componentPlan ? root.componentPlan.preview : ""
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.WrapAnywhere
                color: root.textColor
                background: Rectangle { color: root.backgroundColor; radius: 8; border.color: root.borderColor }
                Layout.fillWidth: true
                Layout.minimumHeight: 132
                Accessible.name: qsTr("Prévia da operação")
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: componentDialog.close()
                }
                Button {
                    objectName: "component-plan-apply"
                    readonly property var applyPayload: root.componentPlan ? ({
                        "planId": root.componentPlan.planId,
                        "confirmToken": root.componentPlan.confirmToken
                    }) : ({})
                    readonly property bool applying: root.actionIsPending("component.apply", applyPayload)
                    text: applying ? qsTr("Iniciando tarefa…")
                        : root.componentPlan && root.componentPlan.action === "install"
                            ? qsTr("Instalar com rollback") : qsTr("Aplicar atualização")
                    enabled: root.componentPlan !== null && !applying
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: {
                        if (!root.componentPlan)
                            return
                        root.requestAction("component.apply", applyPayload, function(response) {
                            if (!response.jobId) {
                                root.notify(qsTr("A central não publicou a tarefa; verifique o estado antes de repetir"), true)
                                return
                            }
                            componentDialog.close()
                            root.componentPlan = null
                            root.refreshStatus(qsTr("Tarefa iniciada; acompanhe o progresso em Tarefas"))
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: emulationDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(emulationDialog)
        onClosed: {
            auditSelections = []
            root.auditJobId = ""
            root.auditRunning = false
            // Sair por Escape deixava o plano pendurado como uma confirmacao
            // sem dono, pronta para ser reaproveitada pela proxima abertura.
            root.emulationPlan = null
            root.restoreDialogFocus()
        }
        property var auditSelections: []

        function auditItems() {
            if (!root.emulationPlan || !root.emulationPlan.auditPreview
                    || root.emulationPlan.quarantineId)
                return []
            const categories = root.emulationPlan.auditPreview.categories || {}
            const result = []
            const selectable = ["update", "dlc", "related", "duplicate", "incompatible", "corrupted", "unknown"]
            for (let categoryIndex = 0; categoryIndex < selectable.length; categoryIndex++) {
                const category = selectable[categoryIndex]
                const items = categories[category] || []
                for (let itemIndex = 0; itemIndex < items.length; itemIndex++) {
                    result.push({
                        "relativePath": items[itemIndex].relativePath,
                        "category": category,
                        "sizeBytes": items[itemIndex].sizeBytes || 0,
                        "ownerPath": items[itemIndex].ownerPath || ""
                    })
                }
            }
            return result
        }

        function setAuditSelected(relativePath, selected) {
            const next = auditSelections.filter(function(value) {
                return value !== relativePath
            })
            if (selected)
                next.push(relativePath)
            auditSelections = next
        }

        function prepareQuarantine() {
            if (!root.emulationPlan || auditSelections.length === 0)
                return
            root.requestAction("emulation.action.plan", {
                "actionId": root.emulationPlan.action,
                "approvedPaths": auditSelections,
                "deferAudit": false
            }, function(response) {
                root.emulationPlan = response.plan
                root.notify(qsTr("Quarentena preparada; revise os movimentos antes de aplicar."),
                            false)
            })
        }

        title: qsTr("Revisar operação de emulação")
        modal: true
        width: Math.min(root.width - 48, 720)
        height: Math.min(root.height - 48, 720)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.cyanDarkColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("Confira a origem, os arquivos afetados e a garantia de rollback antes de aplicar.")
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            ScrollView {
                id: emulationPreviewScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 150
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                ScrollBar.vertical.policy: ScrollBar.AlwaysOn
                background: Rectangle {
                    color: root.backgroundColor
                    radius: 8
                    border.color: root.borderColor
                }
                Column {
                    width: emulationPreviewScroll.availableWidth
                    spacing: 8
                    TextArea {
                        width: parent.width
                        text: root.emulationPlan ? root.emulationPlan.preview : ""
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.WrapAnywhere
                        color: root.textColor
                        background: null
                        Accessible.name: qsTr("Prévia da operação de emulação")
                    }
                    Label {
                        width: parent.width
                        visible: root.auditRunning
                        text: qsTr("Auditoria em andamento… acompanhe o progresso em Tarefas.")
                        color: root.cyanColor
                        wrapMode: Text.WordWrap
                    }
                    ProgressBar {
                        visible: root.auditRunning
                        width: parent.width
                        from: 0
                        to: 1
                        value: root.taskProgress(root.taskItems.find(function(job) {
                            return String(job.jobId || "") === root.auditJobId
                        }) || ({"progress": null}))
                        indeterminate: value === 0
                    }
                    Label {
                        width: parent.width
                        visible: emulationDialog.auditItems().length > 0
                        text: qsTr("Selecione os arquivos relacionados ou derivados que deseja mover à quarentena. A origem dos derivados será preservada.")
                        color: root.amberColor
                        wrapMode: Text.WordWrap
                    }
                    Repeater {
                        model: emulationDialog.auditItems()
                        delegate: CheckBox {
                            required property var modelData
                            width: parent.width
                            implicitHeight: Math.max(48, contentItem.implicitHeight + 12)
                            text: root.auditItemLabel(modelData)
                            onToggled: emulationDialog.setAuditSelected(
                                modelData.relativePath, checked)
                            Accessible.name: text
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        emulationPage.cancelPendingEmulatorSelection()
                        root.emulationPlan = null
                        emulationDialog.close()
                    }
                }
                Button {
                    visible: root.emulationPlan
                        && root.emulationPlan.auditPreview
                        && !root.emulationPlan.quarantineId
                    text: qsTr("Preparar quarentena (%1)")
                        .arg(emulationDialog.auditSelections.length)
                    enabled: emulationDialog.auditSelections.length > 0
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: emulationDialog.prepareQuarantine()
                }
                Button {
                    objectName: "emulation-plan-apply"
                    readonly property var applyPayload: root.emulationPlan ? ({
                        "planId": root.emulationPlan.planId,
                        "confirmToken": root.emulationPlan.confirmToken
                    }) : ({})
                    readonly property string actionId: root.emulationPlan
                        && String(root.emulationPlan.action).indexOf("emulator.") === 0
                        ? "emulator.apply" : "emulation.action.apply"
                    readonly property bool applying: root.actionIsPending(actionId, applyPayload)
                    text: root.auditRunning ? qsTr("Auditando…")
                        : applying ? qsTr("Aplicando e verificando…")
                        : qsTr("Aplicar com rollback")
                    enabled: root.emulationPlan !== null && !applying && !root.auditRunning
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        if (!root.emulationPlan)
                            return
                        const emulatorLifecycle = String(root.emulationPlan.action)
                            .indexOf("emulator.") === 0
                        const applyAction = emulatorLifecycle
                            ? "emulator.apply" : "emulation.action.apply"
                        root.requestAction(applyAction, applyPayload, function(response) {
                            const isScan = root.emulationPlan
                                && String(root.emulationPlan.action).indexOf("library.root.scan:") === 0
                            if (isScan) {
                                emulationDialog.close()
                                root.emulationPlan = null
                                root.trackLibraryScan(response)
                                return
                            }
                            const isAudit = root.emulationPlan
                                && String(root.emulationPlan.action).indexOf("library.root.audit:") === 0
                            if (isAudit && response.jobId) {
                                root.auditJobId = String(response.jobId)
                                root.auditRunning = true
                                root.refreshTasks()
                                root.notify(qsTr("Auditoria iniciada; a central permanece disponível."), false)
                                return
                            }
                            const isMediaSearch = root.emulationPlan
                                && String(root.emulationPlan.action).indexOf("game.media.search:") === 0
                            emulationDialog.close()
                            root.emulationPlan = null
                            if (isMediaSearch && response.jobId) {
                                // A busca roda como tarefa: "aplicada e verificada"
                                // anunciava sucesso antes de existir resultado.
                                root.refreshTasks()
                                root.refreshStatus(qsTr("Busca de dados e mídias iniciada; o resultado aparece em Tarefas."))
                                return
                            }
                            root.refreshStatus(qsTr("Operação aplicada e verificada"))
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: gamemodeDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(gamemodeDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Voltar ao Game Mode")
        modal: true
        width: Math.min(root.width - 48, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.amberColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("A sessão desktop será encerrada e o dispositivo volta ao Game Mode. Salve o que estiver aberto antes de confirmar.")
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: gamemodeDialog.close()
                }
                Button {
                    text: qsTr("Encerrar e voltar ao Game Mode")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: root.gamemodePlan !== null
                    Accessible.name: text
                    onClicked: {
                        root.requestAction("session.select", {
                            "target": root.gamemodePlan.target,
                            "planId": root.gamemodePlan.planId,
                            "confirmToken": root.gamemodePlan.confirmToken
                        }, function(response) {
                            gamemodeDialog.close()
                            root.notify(qsTr("Encerrando sessão desktop..."), false)
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: resetDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(resetDialog)
        onClosed: {
            // Fechar por Escape ou pelo botao B tem de deixar o estado tao
            // limpo quanto o botao Cancelar deixa.
            root.currentPlan = null
            root.restoreDialogFocus()
        }
        title: qsTr("Quick Reset")
        modal: true
        width: Math.min(root.width - 48, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.amberColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("Restaura somente o perfil Desktop seguro. Jogos, saves, BIOS e configurações dos emuladores não são apagados.")
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Label {
                text: root.currentPlan ? root.currentPlan.changes.join("\n") : ""
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: resetDialog.close()
                }
                Button {
                    text: qsTr("Restaurar perfil seguro")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: root.currentPlan !== null && root.currentPlan.blockers.length === 0
                    Accessible.name: text
                    onClicked: {
                        root.requestAction("desktop.profile.reset", {
                            "planId": root.currentPlan.planId,
                            "confirmToken": root.currentPlan.confirmToken
                        }, function(response) {
                            resetDialog.close()
                            root.refreshStatus(qsTr("Quick Reset concluído"))
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: lsfgDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(lsfgDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Preparar LSFG-VK")
        modal: true
        width: Math.min(root.width - 48, 720)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.cyanColor
            border.width: 2
        }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("Instalação no usuário, sem sudo, usando somente o release oficial pinado.")
                color: root.textColor
                font.pixelSize: root.scaledTextSize(17)
                font.bold: true
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Label { text: qsTr("Versão"); color: root.mutedColor; Layout.preferredWidth: 100 }
                Label { text: root.lsfgPlan ? root.lsfgPlan.version : "—"; color: root.textColor; font.bold: true }
                Item { Layout.fillWidth: true }
                Label { text: "G-FULL"; color: root.greenColor; font.bold: true }
            }
            TextArea {
                text: root.lsfgPlan ? root.lsfgPlan.changes.join("\n") : ""
                readOnly: true
                selectByMouse: true
                wrapMode: TextEdit.WrapAnywhere
                inputMethodHints: Qt.ImhNone
                onActiveFocusChanged: { if (activeFocus && root.touchMode) Qt.inputMethod.show() }
                color: root.textColor
                background: Rectangle {
                    color: root.backgroundColor
                    radius: 8
                    border.color: root.borderColor
                }
                Layout.fillWidth: true
                Layout.minimumHeight: 104
                Accessible.name: qsTr("Arquivos que serão instalados")
            }
            Label {
                text: root.lsfgPlan
                    ? qsTr("SHA-256 do arquivo: %1").arg(root.lsfgPlan.sha256)
                    : ""
                color: root.mutedColor
                font.family: "monospace"
                font.pixelSize: root.scaledTextSize(11)
                wrapMode: Text.WrapAnywhere
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("Lossless Scaling continua sendo fornecido pela Steam e não é copiado pelo SteamZero.")
                color: root.amberColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: lsfgDialog.close()
                }
                Button {
                    text: qsTr("Instalar e verificar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: {
                        if (!root.lsfgPlan)
                            return
                        root.requestAction("lsfg.apply", {
                            "planId": root.lsfgPlan.planId,
                            "confirmToken": root.lsfgPlan.confirmToken
                        }, function(response) {
                            root.lsfgLastOperationId = response.operationId || ""
                            root.lsfgPlan = null
                            lsfgDialog.close()
                            root.refreshStatus(response.message || qsTr("LSFG-VK preparado"))
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: credentialDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(credentialDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Credenciais de scraping")
        modal: true
        closePolicy: Popup.CloseOnEscape
        width: Math.min(root.width - 48, 500)
        height: Math.min(root.height - 32, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        focus: true
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.borderColor; border.width: 1 }
        property var providers: []

        function moveFocus(forward) {
            const active = root.activeFocusItem
            const next = active ? active.nextItemInFocusChain(forward) : null
            if (next) {
                next.forceActiveFocus(Qt.TabFocusReason)
                Qt.callLater(function() { root.ensureFocusedItemVisible(next) })
            }
        }

        function closeFromBack() {
            close()
        }

        function refresh() {
            root.requestAction("credential.status", {}, function(resp) {
                credentialDialog.providers = resp.providers || []
            })
        }

        contentItem: ScrollView {
            id: credentialScroll
            clip: true
            contentWidth: availableWidth
            focus: true
            Keys.onUpPressed: function(event) {
                credentialDialog.moveFocus(false)
                event.accepted = true
            }
            Keys.onDownPressed: function(event) {
                credentialDialog.moveFocus(true)
                event.accepted = true
            }
            Keys.onEscapePressed: function(event) {
                credentialDialog.closeFromBack()
                event.accepted = true
            }
            Keys.onPressed: function(event) {
                if (event.key === Qt.Key_Back) {
                    credentialDialog.closeFromBack()
                    event.accepted = true
                }
            }
            ColumnLayout {
                width: credentialScroll.availableWidth
                spacing: 12
            Label {
                text: qsTr("Configure as chaves de API dos provedores de scraping para buscar capas e mídia automaticamente.")
                color: root.textColor
                font.pixelSize: root.scaledTextSize(13)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Repeater {
                id: credentialProviderRepeater
                model: credentialDialog.providers.filter(function(provider) {
                    return provider.id !== "steam-web-api"
                        && (provider.enabled || provider.id === "steam-local")
                })
                delegate: CredentialProviderCard {
                    id: providerCard
                    required property var modelData
                    provider: modelData
                    Layout.fillWidth: true
                    surfaceColor: root.surfaceColor
                    raisedColor: root.raisedColor
                    borderColor: root.borderColor
                    textColor: root.textColor
                    mutedColor: root.mutedColor
                    cyanColor: root.cyanColor
                    greenColor: root.greenColor
                    amberColor: root.amberColor
                    redColor: root.redColor
                    visualScale: root.visualScale
                    onSaveRequested: function(providerId, credentials) {
                        root.requestAction("credential.save", {
                            "provider": providerId,
                            "credentials": credentials
                        }, function(resp) {
                            providerCard.saveSucceeded(resp)
                        }, function(errMsg) {
                            providerCard.saveFailed(errMsg)
                        })
                    }
                    onTestRequested: function(providerId) {
                        root.requestAction("credential.test", {
                            "provider": providerId
                        }, function(resp) {
                            providerCard.testSucceeded(resp)
                        }, function(errMsg) {
                            providerCard.actionFailed(errMsg)
                        })
                    }
                    onRevokeRequested: function(providerId) {
                        root.requestAction("credential.delete", {
                            "provider": providerId
                        }, function(resp) {
                            providerCard.revokeSucceeded(resp)
                        }, function(errMsg) {
                            providerCard.actionFailed(errMsg)
                        })
                    }
                    onLinkRequested: function(providerId, linkKey) {
                        root.requestAction("provider.link", {
                            "provider": providerId,
                            "link": linkKey
                        }, function(resp) {
                            if (resp.opened) {
                                providerCard.messageIsError = false
                                providerCard.message = qsTr("Link aberto no navegador.")
                            } else {
                                providerCard.actionFailed(
                                    qsTr("O navegador não confirmou a abertura."))
                            }
                        }, function(errMsg) {
                            providerCard.actionFailed(errMsg)
                        })
                    }
                    onKeyboardRequested: function(fieldId) {
                        root.openKeyboard()
                    }
                }
            }
            Label {
                text: qsTr("Opcional — Steam Web API")
                color: root.textColor
                font.bold: true
                font.pixelSize: root.scaledTextSize(13)
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("Não é necessária para atalhos nem para artes locais da Steam.")
                color: root.mutedColor
                font.pixelSize: root.scaledTextSize(11)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Repeater {
                model: credentialDialog.providers.filter(function(provider) {
                    return provider.id === "steam-web-api"
                })
                delegate: CredentialProviderCard {
                    required property var modelData
                    provider: modelData
                    Layout.fillWidth: true
                    surfaceColor: root.surfaceColor
                    raisedColor: root.raisedColor
                    borderColor: root.borderColor
                    textColor: root.textColor
                    mutedColor: root.mutedColor
                    cyanColor: root.cyanColor
                    greenColor: root.greenColor
                    amberColor: root.amberColor
                    redColor: root.redColor
                    visualScale: root.visualScale
                    onKeyboardRequested: function(fieldId) {
                        root.openKeyboard()
                    }
                }
            }
            Button {
                id: credentialCloseButton
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                text: qsTr("Fechar")
                palette.button: root.raisedColor
                palette.buttonText: root.textColor
                onClicked: credentialDialog.close()
            }
            }
        }
    }

    Dialog {
        id: recoveryDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(recoveryDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Alteração incompleta detectada")
        modal: true
        closePolicy: Popup.NoAutoClose
        width: Math.min(root.width - 48, 650)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.amberColor; border.width: 2 }
        contentItem: ColumnLayout {
            spacing: 16
            Label {
                text: qsTr("Detectamos uma tentativa incompleta de alteração de perfil. Restaure o último estado seguro antes de continuar.")
                color: root.textColor
                font.pixelSize: root.scaledTextSize(18)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Button {
                objectName: "desktop-recovery-apply"
                readonly property bool recovering: root.actionIsPending("desktop.recover", {})
                text: recovering ? qsTr("Restaurando e verificando…")
                    : qsTr("Restaurar último estado seguro")
                enabled: !recovering
                Layout.fillWidth: true
                Layout.minimumHeight: 52
                Accessible.name: text
                onClicked: {
                    root.recoveryRequested()
                    root.requestAction("desktop.recover", {}, function(response) {
                        recoveryDialog.close()
                        root.refreshStatus(qsTr("Recuperação concluída com segurança"))
                    })
                }
            }
        }
    }

    FileDialog {
        id: diagnosticsExportDialog
        title: root.diagnosticsKind === "support"
            ? qsTr("Salvar pacote de suporte sanitizado")
            : qsTr("Salvar estado sanitizado")
        fileMode: FileDialog.SaveFile
        nameFilters: root.diagnosticsKind === "support"
            ? [qsTr("Pacote ZIP (*.zip)")]
            : [qsTr("Documento JSON (*.json)")]
        defaultSuffix: root.diagnosticsKind === "support" ? "zip" : "json"
        onAccepted: {
            const destination = root.localPath(selectedFile)
            const contract = root.diagnosticsKind === "support"
                ? "support.bundle" : "state.export"
            root.requestAction(contract, {
                "destination": destination,
                "kind": root.diagnosticsKind
            }, function(response) {
                root.diagnosticsPlan = response.plan
                root.diagnosticsPreview = response.contentPreview || ({})
                diagnosticsPreviewDialog.open()
            })
        }
    }

    Dialog {
        id: diagnosticsPreviewDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(diagnosticsPreviewDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Revisar conteúdo antes de exportar")
        modal: true
        width: Math.min(root.width - 48, 760)
        height: Math.min(root.height - 48, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.cyanDarkColor
        }
        contentItem: ColumnLayout {
            spacing: 12
            Label {
                text: qsTr("Arquivos: %1").arg(
                    (root.diagnosticsPreview.files || []).join(", "))
                color: root.textColor
                font.bold: true
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    readOnly: true
                    text: JSON.stringify(root.diagnosticsPreview.content || {}, null, 2)
                    color: root.textColor
                    background: Rectangle { color: root.backgroundColor; radius: 6 }
                    wrapMode: TextEdit.WrapAnywhere
                    Accessible.name: qsTr("Preview integral da exportação sanitizada")
                }
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: diagnosticsPreviewDialog.close()
                }
                Button {
                    text: qsTr("Confirmar exportação")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: root.diagnosticsPlan !== null
                    onClicked: root.requestAction("diagnostics.export.apply", {
                        "planId": root.diagnosticsPlan.planId,
                        "confirmToken": root.diagnosticsPlan.confirmToken
                    }, function(response) {
                        diagnosticsPreviewDialog.close()
                        root.diagnosticsPlan = null
                        root.notify(qsTr("Exportação sanitizada concluída"), false)
                        root.refreshStatus("")
                    })
                }
            }
        }
    }

    Dialog {
        id: operationRollbackDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(operationRollbackDialog)
        onClosed: {
            root.operationDetail = null
            root.operationRollbackPlan = null
            root.restoreDialogFocus()
        }
        title: root.operationRollbackPlan
            ? qsTr("Revisar rollback contextual")
            : qsTr("Detalhes da operação")
        modal: true
        width: Math.min(root.width - 48, 680)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.operationRollbackPlan ? root.amberColor : root.cyanDarkColor
        }
        contentItem: ColumnLayout {
            spacing: 12
            readonly property var shown: root.operationRollbackPlan || root.operationDetail || ({})
            Label {
                text: parent.shown.title || qsTr("Operação")
                color: root.textColor
                font.pixelSize: root.scaledTextSize(20)
                font.bold: true
                Layout.fillWidth: true
            }
            Label {
                text: parent.shown.kind || ""
                color: root.mutedColor
                wrapMode: Text.WrapAnywhere
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("Alvo sanitizado: %1").arg(
                    parent.shown.target || qsTr("indisponível"))
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("%1 alteração(ões) • garantia %2")
                    .arg(parent.shown.changeCount || 0)
                    .arg(parent.shown.rollbackGuarantee
                        || (parent.shown.rollback ? parent.shown.rollback.guarantee : "—"))
                color: root.operationRollbackPlan ? root.amberColor : root.mutedColor
                font.bold: root.operationRollbackPlan !== null
                Layout.fillWidth: true
            }
            Label {
                visible: root.operationRollbackPlan !== null
                text: qsTr("A evidência e o estado serão revalidados antes de restaurar. "
                    + "Se tiverem mudado desde este preview, nenhuma alteração será feita.")
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Fechar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: operationRollbackDialog.close()
                }
                Button {
                    visible: root.operationRollbackPlan !== null
                    text: qsTr("Confirmar e desfazer")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: root.requestAction("operations.rollback.apply", {
                        "planId": root.operationRollbackPlan.planId,
                        "confirmToken": root.operationRollbackPlan.confirmToken
                    }, function(response) {
                        operationRollbackDialog.close()
                        root.refreshStatus(qsTr("Rollback verificado e concluído"))
                    })
                }
            }
        }
    }

    Dialog {
        id: collectionManageDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(collectionManageDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Gerenciar tags e coleções")
        modal: true
        width: Math.min(root.width - 48, 680)
        height: Math.min(root.height - 48, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.cyanDarkColor
        }
        contentItem: ScrollView {
            contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: 12
                Label {
                    text: qsTr("Nova tag")
                    color: root.textColor
                    font.pixelSize: root.scaledTextSize(19)
                    font.bold: true
                }
                TextField {
                    id: tagIdField
                    placeholderText: qsTr("ID curto, por exemplo coop")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                TextField {
                    id: tagNameField
                    placeholderText: qsTr("Nome da tag")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                Button {
                    text: qsTr("Revisar nova tag")
                    enabled: tagIdField.text.length > 0 && tagNameField.text.length > 0
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        collectionManageDialog.close()
                        root.planCollectionAction({
                            "actionId": "tag.upsert",
                            "tagId": tagIdField.text,
                            "name": tagNameField.text,
                            "color": "#13BDF2"
                        })
                    }
                }
                Rectangle {
                    color: root.borderColor
                    Layout.fillWidth: true
                    Layout.preferredHeight: 1
                }
                Label {
                    text: qsTr("Nova coleção inteligente")
                    color: root.textColor
                    font.pixelSize: root.scaledTextSize(19)
                    font.bold: true
                }
                TextField {
                    id: collectionIdField
                    placeholderText: qsTr("ID curto, por exemplo meus-favoritos")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                TextField {
                    id: collectionNameField
                    placeholderText: qsTr("Nome da coleção")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                ComboBox {
                    id: collectionRuleField
                    model: [
                        qsTr("Jogos favoritos"),
                        qsTr("Jogos Steam"),
                        qsTr("Jogos emulados")
                    ]
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                Button {
                    text: qsTr("Revisar nova coleção")
                    enabled: collectionIdField.text.length > 0
                        && collectionNameField.text.length > 0
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        const predicate = collectionRuleField.currentIndex === 0
                            ? {"field": "favorite", "value": true}
                            : {"field": "source", "value":
                                collectionRuleField.currentIndex === 1 ? "steam" : "emulation"}
                        collectionManageDialog.close()
                        root.planCollectionAction({
                            "actionId": "collection.upsert",
                            "collectionId": collectionIdField.text,
                            "name": collectionNameField.text,
                            "rule": {"match": "all", "predicates": [predicate]}
                        })
                    }
                }
                Button {
                    text: qsTr("Fechar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: collectionManageDialog.close()
                }
            }
        }
    }

    Dialog {
        id: collectionPlanDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(collectionPlanDialog)
        onClosed: {
            root.collectionPlan = null
            root.restoreDialogFocus()
        }
        title: qsTr("Revisar alteração da coleção")
        modal: true
        width: Math.min(root.width - 48, 620)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.cyanDarkColor
        }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: root.collectionPlan ? root.collectionPlan.summary : ""
                color: root.textColor
                font.pixelSize: root.scaledTextSize(19)
                font.bold: true
                Layout.fillWidth: true
            }
            Label {
                text: root.collectionPlan
                    ? qsTr("Revisão %1 → %2 • rollback %3")
                        .arg(root.collectionPlan.beforeRevision)
                        .arg(root.collectionPlan.afterRevision)
                        .arg(root.collectionPlan.rollbackGuarantee)
                    : ""
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: collectionPlanDialog.close()
                }
                Button {
                    text: qsTr("Confirmar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: root.collectionPlan !== null
                    onClicked: root.requestAction("collections.apply", {
                        "planId": root.collectionPlan.planId,
                        "confirmToken": root.collectionPlan.confirmToken
                    }, function() {
                        collectionPlanDialog.close()
                        root.refreshStatus(qsTr("Coleção atualizada"))
                    })
                }
            }
        }
    }

    Dialog {
        id: libraryHealthPlanDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(libraryHealthPlanDialog)
        onClosed: {
            root.libraryHealthPlan = null
            root.restoreDialogFocus()
        }
        title: qsTr("Revisar verificação anti-bitrot")
        modal: true
        width: Math.min(root.width - 48, 640)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle {
            color: root.raisedColor
            radius: 12
            border.color: root.cyanDarkColor
        }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: root.libraryHealthPlan ? root.libraryHealthPlan.preview : ""
                color: root.textColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            Label {
                text: qsTr("A leitura é limitada e não altera ROMs. Um resultado suspeito exige inspeção; não há reparo automático.")
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: libraryHealthPlanDialog.close()
                }
                Button {
                    text: qsTr("Verificar agora")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: root.libraryHealthPlan !== null
                    onClicked: root.requestAction("library.health.apply", {
                        "planId": root.libraryHealthPlan.planId,
                        "confirmToken": root.libraryHealthPlan.confirmToken
                    }, function() {
                        libraryHealthPlanDialog.close()
                        root.refreshStatus(qsTr("Verificação anti-bitrot concluída"))
                    })
                }
            }
        }
    }

    Dialog {
        id: esdeImportDialog
        objectName: "theme-import-esde-dialog"
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(esdeImportDialog)
        onClosed: {
            // Fechar revoga o pedido em voo: a resposta que chegar depois daqui não
            // tem mais superfície a que pertencer. Molde: `resetEsdeImport()` no
            // painel (`ThemeEditorPanel.qml`).
            root.esdeImportGeneration += 1
            // Fechar por Escape, por Cancelar ou pelo botão B tem de deixar o
            // estado igualmente limpo: nada de esquema escolhido sobrando.
            root.esdeImportSchemes = []
            root.esdeImportSchemeIndex = -1
            root.esdeImportBusy = false
            root.esdeImportNotice = ""
            root.restoreDialogFocus()
        }
        title: qsTr("Importar tema ES-DE")
        modal: true
        closePolicy: Popup.CloseOnEscape
        width: Math.min(root.width - 48, 640)
        // Teto de altura, não altura implícita. Sem ele o diálogo cresce até o pé
        // do próprio conteúdo: medido em 949x593 com 24 esquemas, a moldura ficou
        // em 640x593 enquanto as ações caíam em y=1646 — 1053 px abaixo do que
        // existe na tela, inalcançáveis por tecla porque não havia o que rolar.
        // O corpo passa a rolar; o rodapé, não.
        height: Math.min(root.height - 32, 560)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        focus: true

        /// Up/Down percorrem o modal inteiro, como no importador do painel. O
        /// rodapé não é descendente do corpo rolável, então as duas pontas chamam
        /// o mesmo passo. A guarda `itemInEsdeImportDialog` é o que impede um
        /// único Down de atravessar para os controles atrás do diálogo, e pular o
        /// que está desabilitado impede o D-pad de empacar no Importar antes de
        /// ele ser liberado.
        function moveVertical(event, forward) {
            const active = root.activeFocusItem
            let next = active
            do {
                next = next ? next.nextItemInFocusChain(forward) : null
            } while (next && next !== active
                     && (!root.itemInEsdeImportDialog(next) || next.enabled === false))
            if (!next || next === active)
                return
            next.forceActiveFocus(Qt.TabFocusReason)
            Qt.callLater(function() { root.ensureFocusedItemVisible(next) })
            event.accepted = true
        }

        contentItem: ScrollView {
            id: esdeImportScroll
            objectName: "theme-import-esde-scroll"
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
                    text: qsTr("Examine o tema antes de importar. Nada é gravado até você confirmar.")
                    color: root.mutedColor
                    font.pixelSize: root.scaledTextSize(13)
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                TextField {
                    id: esdeImportSourceField
                    objectName: "theme-import-esde-source"
                    placeholderText: qsTr("Caminho do tema ES-DE")
                    Accessible.name: qsTr("Caminho do tema ES-DE")
                    font.pixelSize: root.scaledTextSize(13)
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
                Button {
                    id: esdeInspectButton
                    objectName: "theme-import-esde-inspect"
                    text: qsTr("Examinar")
                    icon.name: "search"
                    enabled: !root.esdeImportBusy && esdeImportSourceField.text.length > 0
                    Accessible.name: text
                    Accessible.description: enabled
                        ? qsTr("Lê o tema e lista os esquemas disponíveis")
                        : qsTr("Informe o caminho do tema para examinar")
                    Layout.minimumHeight: 48
                    onClicked: {
                        const ocupadoAntes = root.esdeImportBusy
                        const geracao = root.esdeImportGeneration + 1
                        root.esdeImportGeneration = geracao
                        root.esdeImportBusy = true
                        root.esdeImportNotice = ""
                        const despachado = root.requestAction("theme.import.esde.inspect",
                                           {"source": esdeImportSourceField.text},
                            function(response) {
                                if (geracao !== root.esdeImportGeneration)
                                    return
                                root.esdeImportBusy = false
                                const found = response && response.schemes
                                    ? response.schemes : []
                                root.esdeImportSchemes = found
                                root.esdeImportSchemeIndex = found.length > 0 ? 0 : -1
                                if (found.length === 0)
                                    root.esdeImportNotice =
                                        qsTr("O tema não declarou nenhum esquema importável.")
                            },
                            function(message) {
                                if (geracao !== root.esdeImportGeneration)
                                    return
                                root.esdeImportBusy = false
                                root.esdeImportSchemes = []
                                root.esdeImportSchemeIndex = -1
                                root.esdeImportNotice = message
                            })
                        // ver `inspectEsdeImport` no painel: payload idêntico já em
                        // voo é recusado por `actionIsPending` sem callback nenhum, e
                        // a recusa devolve a bandeira ao que ela era antes do clique.
                        if (!despachado) {
                            root.esdeImportGeneration = geracao - 1
                            root.esdeImportBusy = ocupadoAntes
                        }
                    }
                }
                Label {
                    objectName: "theme-import-esde-notice"
                    text: root.esdeImportNotice
                    visible: root.esdeImportNotice !== ""
                    color: root.amberColor
                    font.pixelSize: root.scaledTextSize(13)
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Label {
                    text: qsTr("Esquemas encontrados")
                    color: root.textColor
                    font.pixelSize: root.scaledTextSize(13)
                    font.bold: true
                    visible: root.esdeImportSchemes.length > 0
                }
                Repeater {
                    model: root.esdeImportSchemes
                    delegate: RadioButton {
                        required property int index
                        required property var modelData
                        text: modelData && modelData.name ? modelData.name : String(modelData)
                        checked: root.esdeImportSchemeIndex === index
                        Accessible.name: text
                        font.pixelSize: root.scaledTextSize(13)
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        onClicked: root.esdeImportSchemeIndex = index
                    }
                }
                TextField {
                    id: esdeImportNameField
                    objectName: "theme-import-esde-name"
                    placeholderText: qsTr("Nome do tema importado")
                    Accessible.name: qsTr("Nome do tema importado")
                    font.pixelSize: root.scaledTextSize(13)
                    visible: root.esdeImportSchemes.length > 0
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                }
            }
        }

        footer: RowLayout {
            id: esdeImportFooter
            objectName: "theme-import-esde-footer"
            Layout.fillWidth: true
            Keys.onUpPressed: function(event) {
                esdeImportDialog.moveVertical(event, false)
            }
            Keys.onDownPressed: function(event) {
                esdeImportDialog.moveVertical(event, true)
            }

            Button {
                objectName: "theme-import-esde-cancel"
                text: qsTr("Cancelar")
                Accessible.name: text
                Layout.minimumHeight: 48
                onClicked: esdeImportDialog.close()
            }
            Item { Layout.fillWidth: true }
            Button {
                id: esdeApplyButton
                objectName: "theme-import-esde-apply"
                text: qsTr("Importar")
                icon.name: "document-import"
                enabled: !root.esdeImportBusy
                    && root.esdeImportSchemeIndex >= 0
                    && esdeImportNameField.text.length > 0
                Accessible.name: text
                Accessible.description: enabled
                    ? qsTr("Importa o esquema escolhido com o nome informado")
                    : qsTr("Examine o tema e escolha um esquema antes de importar")
                Layout.minimumHeight: 48
                onClicked: {
                    const chosen = root.esdeImportSchemes[root.esdeImportSchemeIndex]
                    const ocupadoAntes = root.esdeImportBusy
                    const geracao = root.esdeImportGeneration + 1
                    root.esdeImportGeneration = geracao
                    root.esdeImportBusy = true
                    const despachado = root.requestAction("theme.import.esde.apply", {
                            "source": esdeImportSourceField.text,
                            "scheme": chosen && chosen.id ? chosen.id : String(chosen),
                            "name": esdeImportNameField.text
                        },
                        function(response) {
                            if (geracao !== root.esdeImportGeneration)
                                return
                            root.esdeImportBusy = false
                            root.notify(qsTr("Tema ES-DE importado."), false)
                            esdeImportDialog.close()
                        },
                        function(message) {
                            if (geracao !== root.esdeImportGeneration)
                                return
                            root.esdeImportBusy = false
                            root.esdeImportNotice = message
                        })
                    // ver `inspectEsdeImport` acima, e o comentário do painel: a
                    // recusa por payload idêntico tem de devolver a bandeira ao
                    // `ocupadoAntes`, senão o diálogo reaberto congela em "Importando…"
                    // sem nenhum pedido que a abaixe.
                    if (!despachado) {
                        root.esdeImportGeneration = geracao - 1
                        root.esdeImportBusy = ocupadoAntes
                    }
                }
            }
        }
    }

    Dialog {
        id: castPinDialog
        onAboutToShow: root.rememberDialogInvoker()
        onOpened: root.focusDialogContent(castPinDialog)
        onClosed: root.restoreDialogFocus()
        title: qsTr("Parear com %1").arg(root.selectedReceiverName)
        modal: true
        closePolicy: Popup.CloseOnEscape
        width: Math.min(root.width - 48, 480)
        x: (root.width - width) / 2
        y: (root.height - height) / 2
        standardButtons: Dialog.NoButton
        background: Rectangle { color: root.raisedColor; radius: 12; border.color: root.cyanDarkColor }
        contentItem: ColumnLayout {
            spacing: 14
            Label {
                text: qsTr("Informe o código exibido no receptor:")
                color: root.textColor
                font.pixelSize: root.scaledTextSize(16)
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            TextField {
                id: castPinField
                placeholderText: qsTr("Código PIN")
                maximumLength: 8
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Layout.preferredHeight: 48
                color: root.textColor
                background: Rectangle { color: root.surfaceColor; radius: 6; border.color: root.borderColor }
                Accessible.name: text
            }
            RowLayout {
                Layout.fillWidth: true
                Button {
                    text: qsTr("Cancelar")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: castPinDialog.close()
                }
                Button {
                    id: castPinConfirmButton
                    text: qsTr("Parear")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    onClicked: {
                        var payload = {"receiverId": root.selectedReceiverId}
                        if (castPinField.text.trim().length > 0)
                            payload.pin = castPinField.text.trim()
                        root.requestAction("cast.pair", payload,
                            function(reply) {
                                castPinDialog.close()
                                castPinField.text = ""
                                root.notify(qsTr("Receptor pareado com sucesso"))
                            },
                            function(err) {
                                root.pushError(err)
                            }
                        )
                    }
                }
            }
        }
    }

    Drawer {
        id: navigationDrawer
        edge: Qt.LeftEdge
        modal: true
        interactive: root.compactLayout
        width: Math.min(336, root.width * 0.82)
        height: root.height
        dim: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: {
            const current = drawerNavRepeater.itemAt(root.sectionIndex)
            if (current)
                current.forceActiveFocus(Qt.PopupFocusReason)
        }
        onClosed: navigationMenuButton.forceActiveFocus(Qt.PopupFocusReason)

        enter: Transition {
            NumberAnimation { property: "position"; duration: root.motionDuration; easing.type: Easing.OutCubic }
        }
        exit: Transition {
            NumberAnimation { property: "position"; duration: root.motionDuration; easing.type: Easing.InCubic }
        }
        background: Rectangle {
            color: root.sidebarColor
            border.color: root.borderColor
        }
        contentItem: ColumnLayout {
            Accessible.name: qsTr("Navegação principal")
            spacing: 8
            anchors.margins: 12

            RowLayout {
                Layout.fillWidth: true
                Layout.minimumHeight: 56
                Image {
                    source: "../assets/steamzero-mark.png"
                    sourceSize.width: 40
                    sourceSize.height: 40
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    fillMode: Image.PreserveAspectFit
                    Accessible.name: qsTr("Marca SteamZero")
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Label { text: "STEAMZERO"; color: root.textColor; font.bold: true; font.pixelSize: root.scaledTextSize(17) }
                    Label {
                        text: qsTr("%1 · %2").arg(root.sectionLabel(root.sectionIndex)).arg(root.deviceSummary())
                        color: root.mutedColor
                        font.pixelSize: root.scaledTextSize(11)
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                }
                Button {
                    text: qsTr("Fechar")
                    Layout.minimumWidth: 48
                    Layout.minimumHeight: 48
                    Accessible.name: qsTr("Fechar navegação")
                    onClicked: navigationDrawer.close()
                }
            }

            Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

            Repeater {
                id: drawerNavRepeater
                model: root.navigationSections
                delegate: Button {
                    required property int index
                    required property var modelData
                    text: modelData.label
                    icon.name: modelData.icon
                    icon.color: root.sectionIndex === index ? root.cyanColor : root.mutedColor
                    display: AbstractButton.TextBesideIcon
                    Layout.fillWidth: true
                    Layout.minimumHeight: 52
                    Accessible.name: text
                    Accessible.description: root.sectionIndex === index
                        ? qsTr("Seção atual") : qsTr("Abrir seção")
                    KeyNavigation.up: index > 0
                        ? drawerNavRepeater.itemAt(index - 1) : drawerNavRepeater.itemAt(drawerNavRepeater.count - 1)
                    KeyNavigation.down: index + 1 < drawerNavRepeater.count
                        ? drawerNavRepeater.itemAt(index + 1) : drawerNavRepeater.itemAt(0)
                    onClicked: {
                        root.sectionIndex = index
                        navigationDrawer.close()
                    }
                    background: Rectangle {
                        color: root.sectionIndex === parent.index ? "#183044" : root.surfaceColor
                        radius: 8
                        border.color: parent.activeFocus || root.sectionIndex === parent.index
                            ? root.cyanColor : root.borderColor
                        border.width: parent.activeFocus ? 2 : 1
                    }
                }
            }

            Item { Layout.fillHeight: true }

            Label {
                text: qsTr("O contexto da seção e os filtros atuais são preservados.")
                color: root.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                font.pixelSize: root.scaledTextSize(11)
            }
        }
    }

    Drawer {
        id: taskDrawer
        edge: Qt.RightEdge
        modal: true
        interactive: true
        width: Math.min(460, root.width * 0.94)
        height: root.height
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: {
            root.refreshTasks()
            Qt.callLater(function() { taskCloseButton.forceActiveFocus(Qt.PopupFocusReason) })
        }
        onClosed: {
            if (root.compactLayout)
                compactTaskButton.forceActiveFocus(Qt.PopupFocusReason)
            else
                desktopTaskButton.forceActiveFocus(Qt.PopupFocusReason)
        }

        enter: Transition {
            NumberAnimation { property: "position"; duration: root.motionDuration; easing.type: Easing.OutCubic }
        }
        exit: Transition {
            NumberAnimation { property: "position"; duration: root.motionDuration; easing.type: Easing.InCubic }
        }
        background: Rectangle { color: root.sidebarColor; border.color: root.borderColor }
        contentItem: ColumnLayout {
            Accessible.name: qsTr("Central de tarefas")
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Layout.topMargin: 10
                Layout.minimumHeight: 54
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Label { text: qsTr("Central de tarefas"); color: root.textColor; font.pixelSize: root.scaledTextSize(19); font.bold: true }
                    Label {
                        text: root.activeTaskCount() > 0
                            ? qsTr("%1 ativa(s)").arg(root.activeTaskCount())
                            : qsTr("Nenhuma operação ativa")
                        color: root.activeTaskCount() > 0 ? root.cyanColor : root.mutedColor
                        font.pixelSize: root.scaledTextSize(11)
                    }
                }
                Button {
                    text: root.taskLoading ? qsTr("Atualizando…") : qsTr("Atualizar")
                    enabled: !root.taskLoading
                    Layout.minimumHeight: 48
                    Accessible.name: text
                    onClicked: root.refreshTasks()
                }
                Button {
                    id: taskCloseButton
                    text: qsTr("Fechar")
                    Layout.minimumHeight: 48
                    Accessible.name: qsTr("Fechar central de tarefas")
                    onClicked: taskDrawer.close()
                }
            }

            Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

            ScrollView {
                id: taskScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: taskScroll.availableWidth
                    spacing: 10

                    Rectangle {
                        objectName: "task-loading-state"
                        visible: root.taskLoading
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 12
                        implicitHeight: 100
                        color: root.surfaceColor
                        border.color: root.cyanColor
                        radius: 8
                        Column {
                            anchors.centerIn: parent
                            spacing: 8
                            BusyIndicator { anchors.horizontalCenter: parent.horizontalCenter; running: true }
                            Label { text: qsTr("Carregando tarefas…"); color: root.textColor }
                        }
                    }

                    Rectangle {
                        objectName: "task-error-state"
                        visible: !root.taskLoading && root.taskLoadError.length > 0
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 12
                        implicitHeight: taskErrorContent.implicitHeight + 24
                        color: root.surfaceColor
                        border.color: root.redColor
                        radius: 8
                        ColumnLayout {
                            id: taskErrorContent
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 8
                            Label { text: qsTr("Não foi possível carregar as tarefas"); color: root.textColor; font.bold: true }
                            Label { text: root.taskLoadError; color: root.mutedColor; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            Button {
                                objectName: "task-error-retry"
                                text: qsTr("Tentar novamente")
                                Layout.minimumHeight: 48
                                Layout.preferredHeight: 48
                                Accessible.name: qsTr("Tentar carregar tarefas novamente")
                                onClicked: root.refreshTasks()
                            }
                        }
                    }

                    Rectangle {
                        objectName: "task-empty-state"
                        visible: !root.taskLoading && root.taskLoadError.length === 0
                            && root.taskItems.length === 0
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 12
                        implicitHeight: 100
                        color: root.surfaceColor
                        border.color: root.borderColor
                        radius: 8
                        Column {
                            anchors.centerIn: parent
                            spacing: 5
                            Label { text: qsTr("Nenhuma tarefa registrada"); color: root.textColor; font.bold: true }
                            Label { text: qsTr("Varreduras e buscas aparecerão aqui."); color: root.mutedColor }
                        }
                    }

                    Repeater {
                        visible: !root.taskLoading && root.taskLoadError.length === 0
                        model: root.taskItems
                        delegate: Rectangle {
                            required property int index
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: 12
                            Layout.rightMargin: 12
                            Layout.topMargin: index === 0 ? 4 : 0
                            implicitHeight: taskContent.implicitHeight + 24
                            color: root.surfaceColor
                            border.color: modelData.state === "failed" ? root.redColor
                                : modelData.state === "running" ? root.cyanColor : root.borderColor
                            radius: 8

                            ColumnLayout {
                                id: taskContent
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 7
                                RowLayout {
                                    Layout.fillWidth: true
                                    Label {
                                        text: root.taskLabel(modelData.type)
                                        color: root.textColor
                                        font.bold: true
                                        Layout.fillWidth: true
                                        elide: Text.ElideRight
                                    }
                                    Label {
                                        text: root.taskStateLabel(modelData.state)
                                        color: modelData.state === "failed" ? root.redColor
                                            : modelData.state === "succeeded" ? root.greenColor
                                            : modelData.state === "running" ? root.cyanColor : root.mutedColor
                                        font.bold: true
                                    }
                                }
                                ProgressBar {
                                    visible: modelData.state === "running" || modelData.state === "queued"
                                    from: 0
                                    to: 1
                                    value: root.taskProgress(modelData)
                                    indeterminate: modelData.state === "running" && value === 0
                                    Layout.fillWidth: true
                                    Accessible.name: qsTr("Progresso de %1").arg(root.taskLabel(modelData.type))
                                }
                                Label {
                                    text: root.taskResultSummary(modelData)
                                    color: root.mutedColor
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                                Label {
                                    visible: modelData.type === "component.apply"
                                        && root.taskTraceSummary(modelData).length > 0
                                    text: root.taskTraceSummary(modelData)
                                    color: root.mutedColor
                                    font.pixelSize: 11
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                    Accessible.name: qsTr("Rastreamento da operação do componente")
                                }
                                RowLayout {
                                    visible: modelData.canCancel || modelData.canRetry
                                    Layout.fillWidth: true
                                    Layout.minimumHeight: 48
                                    Layout.preferredHeight: 48
                                    implicitHeight: 48
                                    Item { Layout.fillWidth: true }
                                    Button {
                                        objectName: "task-cancel-" + modelData.jobId
                                        readonly property var cancelPayload: ({"jobId": modelData.jobId})
                                        readonly property bool cancelling: root.actionIsPending(
                                            "job.cancel", cancelPayload)
                                        visible: modelData.canCancel
                                        text: cancelling ? qsTr("Cancelando…") : qsTr("Cancelar")
                                        enabled: !cancelling
                                        Layout.minimumHeight: 48
                                        Layout.preferredHeight: 48
                                        implicitHeight: 48
                                        Accessible.name: qsTr("Cancelar %1").arg(root.taskLabel(modelData.type))
                                        onClicked: root.requestAction("job.cancel", cancelPayload, function() {
                                            root.refreshTasks()
                                            root.refreshStatus(qsTr("Cancelamento registrado"))
                                        })
                                    }
                                    Button {
                                        objectName: "task-retry-" + modelData.jobId
                                        readonly property var retryPayload: ({"jobId": modelData.jobId})
                                        readonly property bool retrying: root.actionIsPending(
                                            "job.retry", retryPayload)
                                        visible: modelData.canRetry
                                        text: retrying ? qsTr("Reiniciando…") : qsTr("Tentar novamente")
                                        enabled: !retrying
                                        Layout.minimumHeight: 48
                                        Layout.preferredHeight: 48
                                        implicitHeight: 48
                                        Accessible.name: qsTr("Tentar novamente %1").arg(root.taskLabel(modelData.type))
                                        onClicked: root.requestAction("job.retry", retryPayload, function() {
                                            root.refreshTasks()
                                            root.refreshStatus(qsTr("Nova tentativa concluída"))
                                        })
                                    }
                                }
                            }
                        }
                    }
                    Item { Layout.preferredHeight: 8 }
                }
            }
        }
    }

    Timer {
        id: taskRefreshTimer
        interval: 1500
        repeat: true
        running: root.activeTaskCount() > 0
        onTriggered: root.refreshTasks()
    }

    Timer {
        interval: 1500
        repeat: true
        running: root.libraryScanJobId !== ""
        onTriggered: root.pollLibraryScan()
    }

    Timer {
        id: auditJobTimer
        interval: 1000
        repeat: true
        running: root.auditJobId !== ""
        onTriggered: root.pollLibraryAudit()
    }

    // Superficie do shell: um Item que pinta o PROPRIO fundo e contem todo
    // o conteudo visual da central.
    //
    // Sem isto quem pintava o fundo era a `color` da ApplicationWindow, e
    // `grabToImage` de Item nenhum captura a cor da janela: a auditoria de
    // contraste media texto contra um preto que a tela nunca mostrou, e a
    // captura saia nao-deterministica (a mesma pagina ora RGBA, ora RGB ja
    // achatada sobre preto). Com a superficie explicita, o conteudo do shell
    // vira capturavel e embutivel sem depender da janela.
    Rectangle {
        id: shellSurface
        anchors.fill: parent
        color: root.backgroundColor

        ColumnLayout {
            id: appShell
            anchors.fill: parent
            spacing: 0

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0

                Rectangle {
                    id: sidebar
                    visible: !root.compactLayout
                    color: root.sidebarColor
                    Layout.preferredWidth: visible ? root.navigationWidth : 0
                    Layout.fillHeight: true
                    border.color: root.borderColor
                    border.width: 1

                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: root.compactLayout ? 7 : 14
                        spacing: root.compactLayout ? 5 : 8

                        RowLayout {
                            Layout.fillWidth: true
                            Layout.minimumHeight: root.compactLayout ? 54 : 72
                            Image {
                                source: "../assets/steamzero-mark.png"
                                sourceSize.width: root.compactLayout ? 40 : 48
                                sourceSize.height: root.compactLayout ? 40 : 48
                                fillMode: Image.PreserveAspectFit
                                Layout.preferredWidth: root.compactLayout ? 40 : 48
                                Layout.preferredHeight: root.compactLayout ? 40 : 48
                                Accessible.name: qsTr("Marca SteamZero")
                            }
                            ColumnLayout {
                                visible: !root.compactLayout
                                spacing: 0
                                Label {
                                    text: "STEAMZERO"
                                    color: root.textColor
                                    font.pixelSize: root.scaledTextSize(root.width < 980 ? 16 : 19)
                                    font.bold: true
                                }
                                Label {
                                    visible: root.width >= 980
                                    text: qsTr("Central de jogos")
                                    color: root.mutedColor
                                    font.pixelSize: root.scaledTextSize(13)
                                }
                            }
                        }

                        Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }

                        Repeater {
                            id: navRepeater
                            model: root.navigationSections
                            delegate: Button {
                                required property int index
                                required property var modelData
                                text: modelData.label
                                icon.name: modelData.icon
                                icon.color: root.sectionIndex === index ? root.cyanColor : root.mutedColor
                                display: AbstractButton.TextBesideIcon
                                Layout.fillWidth: true
                                Layout.minimumHeight: root.compactLayout ? 48
                                    : index === 2 && root.sectionIndex === 2 ? 70 : 48
                                leftPadding: root.compactLayout ? 5 : 14
                                rightPadding: root.compactLayout ? 5 : 12
                                spacing: root.compactLayout ? 0 : 12
                                Accessible.name: text
                                ToolTip.visible: root.compactLayout && hovered
                                ToolTip.text: modelData.label
                                KeyNavigation.up: index > 0 ? navRepeater.itemAt(index - 1) : quickResetButton
                                KeyNavigation.down: index + 1 < navRepeater.count
                                    ? navRepeater.itemAt(index + 1) : attentionButton
                                onClicked: root.sectionIndex = index
                                background: Rectangle {
                                    color: root.sectionIndex === parent.index ? "#183044" : "transparent"
                                    radius: 7
                                    border.color: parent.activeFocus ? root.cyanColor : "transparent"
                                    border.width: parent.activeFocus ? 2 : 0
                                    Rectangle {
                                        visible: root.sectionIndex === parent.parent.index
                                        width: 4
                                        anchors.left: parent.left
                                        anchors.top: parent.top
                                        anchors.bottom: parent.bottom
                                        color: root.cyanColor
                                        radius: 2
                                    }
                                }
                                contentItem: RowLayout {
                                    spacing: root.compactLayout ? 0 : 12
                                    // Desabilitado, o estilo desktop encolhia e apagava o ícone; ativo e
                                    // sem foco, o clique segue para a navegação como no rótulo.
                                    ToolButton {
                                        focusPolicy: Qt.NoFocus
                                        hoverEnabled: false
                                        Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                        icon.name: modelData.icon
                                        icon.color: root.sectionIndex === index
                                            ? root._readableOn(root.cyanColor, "#183044")
                                            : root._readableOn(root.textColor, root.sidebarColor)
                                        icon.width: 24
                                        icon.height: 24
                                        padding: 0
                                        background: Item {}
                                        Layout.preferredWidth: 28
                                        Layout.preferredHeight: 28
                                        Layout.alignment: Qt.AlignHCenter
                                        onClicked: root.sectionIndex = index
                                    }
                                    ColumnLayout {
                                        visible: !root.compactLayout
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Label {
                                            text: modelData.label
                                            color: root.sectionIndex === index
                                                ? root._readableOn(root.cyanColor, "#183044") : root.textColor
                                            font.pixelSize: root.scaledTextSize(15)
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                        }
                                        Label {
                                            visible: index === 2 && root.sectionIndex === 2
                                            text: qsTr("Gameplay")
                                            color: root.cyanColor
                                            font.pixelSize: root.scaledTextSize(12)
                                        }
                                    }
                                }
                            }
                        }

                        Button {
                            objectName: "desktopOpenLauncher"
                            text: qsTr("Launcher")
                            icon.name: "applications-games"
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            Accessible.name: qsTr("Abrir Launcher")
                            enabled: !root.actionIsPending("launcher.open", {})
                            onClicked: root.openLauncher()
                        }

                        Button {
                            id: desktopTaskButton
                            text: root.activeTaskCount() > 0
                                ? qsTr("Tarefas · %1").arg(root.activeTaskCount()) : qsTr("Tarefas")
                            icon.name: "view-task"
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            Accessible.name: qsTr("Abrir central de tarefas")
                            onClicked: taskDrawer.open()
                        }

                        Button {
                            id: attentionButton
                            visible: root.needsAttention
                            text: root.hasConflicts ? qsTr("Conflito do Desktop")
                                : root.desktopStatus.recoveryRequired ? qsTr("Recuperação pendente")
                                : qsTr("Estado %1").arg(root.truthStateLabel(root.desktopStatus.truthState))
                            icon.name: "security-high"
                            Layout.fillWidth: true
                            Layout.minimumHeight: root.compactLayout ? 48 : 54
                            Accessible.name: text
                            KeyNavigation.up: navRepeater.itemAt(navRepeater.count - 1)
                            KeyNavigation.down: quickResetButton
                            onClicked: root.sectionIndex = 6
                            background: Rectangle { color: "#211a10"; radius: 7; border.color: "#59401f" }
                            contentItem: RowLayout {
                                ToolButton {
                                    enabled: false
                                    Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                    icon.name: "security-high"
                                    icon.color: root._contrastTextColor("#211a10")
                                    background: Item {}
                                }
                                ColumnLayout {
                                    visible: !root.compactLayout
                                    spacing: 1
                                    Label { text: attentionButton.text; color: root._contrastTextColor("#211a10"); font.bold: true }
                                    Label { text: qsTr("Requer sua atenção"); color: root._contrastTextColor("#211a10"); font.pixelSize: root.scaledTextSize(12) }
                                }
                            }
                        }

                        Item { Layout.fillHeight: true }

                        Label {
                            visible: !root.compactLayout
                            text: qsTr("AÇÕES DO SISTEMA")
                            color: root.mutedColor
                            font.pixelSize: root.scaledTextSize(11)
                            font.capitalization: Font.AllUppercase
                        }
                        DarkButton {
                            id: quickResetButton
                            visible: !root.compactLayout
                            text: qsTr("Quick Reset")
                            icon.name: "edit-undo"
                            palette.buttonText: root.textColor
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            display: root.compactLayout ? AbstractButton.IconOnly
                                : AbstractButton.TextBesideIcon
                            ToolTip.visible: root.compactLayout && hovered
                            ToolTip.text: text
                            Accessible.name: text
                            background: Rectangle {
                                color: quickResetButton.activeFocus ? root.raisedColor : root.surfaceColor
                                radius: 6
                                border.color: quickResetButton.activeFocus ? root.cyanColor : root.borderColor
                                border.width: quickResetButton.activeFocus ? 2 : 1
                            }
                            KeyNavigation.up: attentionButton.visible ? attentionButton : navRepeater.itemAt(navRepeater.count - 1)
                            KeyNavigation.down: cloudSyncButton
                            onClicked: root.beginQuickReset()
                        }
                        DarkButton {
                            id: cloudSyncButton
                            visible: !root.compactLayout
                            text: qsTr("Cloud Sync")
                            icon.name: "folder-cloud"
                            palette.buttonText: root.textColor
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            display: root.compactLayout ? AbstractButton.IconOnly
                                : AbstractButton.TextBesideIcon
                            ToolTip.visible: root.compactLayout && hovered
                            ToolTip.text: text
                            Accessible.name: text
                            background: Rectangle {
                                color: cloudSyncButton.activeFocus ? root.raisedColor : root.surfaceColor
                                radius: 6
                                border.color: cloudSyncButton.activeFocus ? root.cyanColor : root.borderColor
                                border.width: cloudSyncButton.activeFocus ? 2 : 1
                            }
                            KeyNavigation.up: quickResetButton
                            KeyNavigation.down: doctorButton
                            onClicked: root.sectionIndex = 4
                        }
                        DarkButton {
                            id: doctorButton
                            visible: !root.compactLayout
                            text: qsTr("steamzero doctor")
                            icon.name: "tools-report-bug"
                            palette.buttonText: root.textColor
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            display: root.compactLayout ? AbstractButton.IconOnly
                                : AbstractButton.TextBesideIcon
                            ToolTip.visible: root.compactLayout && hovered
                            ToolTip.text: text
                            Accessible.name: text
                            background: Rectangle {
                                color: doctorButton.activeFocus ? root.raisedColor : root.surfaceColor
                                radius: 6
                                border.color: doctorButton.activeFocus ? root.cyanColor : root.borderColor
                                border.width: doctorButton.activeFocus ? 2 : 1
                            }
                            KeyNavigation.up: cloudSyncButton
                            KeyNavigation.down: navRepeater.itemAt(0)
                            onClicked: root.sectionIndex = 6
                        }
                        RowLayout {
                            visible: !root.compactLayout
                            Layout.fillWidth: true
                            Label {
                                text: root.desktopStatus.independentRuntime
                                    ? qsTr("Runtime autônomo") : qsTr("Verificação necessária")
                                color: root.desktopStatus.independentRuntime ? root.greenColor : root.amberColor
                                font.pixelSize: root.scaledTextSize(11)
                                Layout.fillWidth: true
                            }
                            BusyIndicator { running: root.pendingRequests > 0; implicitWidth: 22; implicitHeight: 22 }
                        }
                    }
                }

                Rectangle {
                    color: root.backgroundColor
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    ColumnLayout {
                        anchors.fill: parent
                        spacing: 0

                        Rectangle {
                            id: compactHeader
                            visible: root.compactLayout
                            color: root.sidebarColor
                            border.color: root.borderColor
                            Layout.fillWidth: true
                            Layout.preferredHeight: 58

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                spacing: 8
                                ToolButton {
                                    id: navigationMenuButton
                                    icon.name: "application-menu"
                                    icon.color: root.textColor
                                    Layout.minimumWidth: 48
                                    Layout.minimumHeight: 48
                                    Accessible.name: qsTr("Abrir navegação")
                                    Accessible.description: qsTr("Seção atual: %1").arg(root.sectionLabel(root.sectionIndex))
                                    onClicked: navigationDrawer.open()
                                    background: Rectangle {
                                        color: navigationMenuButton.activeFocus ? root.raisedColor : "transparent"
                                        radius: 8
                                        border.color: navigationMenuButton.activeFocus
                                            ? root.cyanColor : "transparent"
                                        border.width: navigationMenuButton.activeFocus ? 2 : 0
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Label {
                                        text: root.sectionLabel(root.sectionIndex)
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(17)
                                        font.bold: true
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        // Segue a plataforma escolhida na página, não a primeira publicada.
                                        text: root.sectionIndex === 1 && emulationPage.headerContext
                                            && emulationPage.headerContext.name
                                            ? emulationPage.headerContext.name
                                            : root.sectionIndex === 2 ? qsTr("%1 · %2").arg(root.steamArea).arg(root.deviceSummary())
                                            : root.deviceSummary()
                                        color: root.mutedColor
                                        font.pixelSize: root.scaledTextSize(11)
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                        Accessible.name: qsTr("Contexto: %1").arg(text)
                                    }
                                }
                                BusyIndicator {
                                    running: root.pendingRequests > 0
                                    visible: running
                                    Layout.preferredWidth: 32
                                    Layout.preferredHeight: 32
                                    Accessible.name: qsTr("Operação em andamento")
                                }
                                ToolButton {
                                    objectName: "compactOpenLauncher"
                                    icon.name: "applications-games"
                                    icon.color: root.textColor
                                    Layout.minimumWidth: 48
                                    Layout.minimumHeight: 48
                                    Accessible.name: qsTr("Abrir Launcher")
                                    ToolTip.visible: hovered
                                    ToolTip.text: Accessible.name
                                    enabled: !root.actionIsPending("launcher.open", {})
                                    onClicked: root.openLauncher()
                                }
                                ToolButton {
                                    id: compactTaskButton
                                    icon.name: "view-task"
                                    icon.color: root.activeTaskCount() > 0 ? root.cyanColor : root.mutedColor
                                    Layout.minimumWidth: 48
                                    Layout.minimumHeight: 48
                                    Accessible.name: root.activeTaskCount() > 0
                                        ? qsTr("Abrir %1 tarefa(s) ativa(s)").arg(root.activeTaskCount())
                                        : qsTr("Abrir central de tarefas")
                                    onClicked: taskDrawer.open()
                                }
                                ToolButton {
                                    id: compactSystemButton
                                    icon.name: root.needsAttention ? "security-high" : "configure"
                                    icon.color: root.needsAttention ? root.amberColor : root.mutedColor
                                    Layout.minimumWidth: 48
                                    Layout.minimumHeight: 48
                                    Accessible.name: root.needsAttention
                                        ? qsTr("Abrir pendência do sistema") : qsTr("Abrir sistema")
                                    onClicked: root.sectionIndex = 6
                                }
                            }
                        }

                        // RC-01 (UX-02): faixa de fase do bootstrap. Ela é inline e
                        // não intercepta entrada alguma: o overlay modal foi rejeitado
                        // porque bloqueava toda a navegação enquanto o /status demorava.
                        Rectangle {
                            id: statusPhaseBand
                            visible: root.statusBandVisible
                            color: root.statusBandBackground
                            border.color: root.statusBandAccent
                            border.width: 1
                            radius: 8
                            Layout.fillWidth: true
                            Layout.maximumWidth: root.ultrawideLayout ? 1400 : -1
                            Layout.alignment: Qt.AlignHCenter
                            Layout.leftMargin: root.compactLayout ? 8 : 14
                            Layout.rightMargin: root.compactLayout ? 8 : 14
                            Layout.topMargin: root.compactLayout ? 7 : 12
                            Layout.preferredHeight: root.compactLayout ? 48 : 60
                            Accessible.name: root.statusBandTitle
                            Accessible.description: root.statusBandDetail
                            Accessible.role: Accessible.Notification

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: root.compactLayout ? 10 : 18
                                anchors.rightMargin: root.compactLayout ? 8 : 14
                                spacing: root.compactLayout ? 7 : 12
                                BusyIndicator {
                                    running: root.statusIsLoading && !root.reducedMotion
                                    visible: running
                                    Layout.preferredWidth: 24
                                    Layout.preferredHeight: 24
                                    Accessible.name: root.statusBandTitle
                                }
                                ToolButton {
                                    enabled: false
                                    Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                    visible: !root.statusIsLoading
                                    icon.name: root.statusBandIsError
                                        ? "network-offline" : "dialog-warning"
                                    icon.color: root.statusBandAccent
                                    icon.width: 22
                                    icon.height: 22
                                    background: Item {}
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Label {
                                        text: root.statusBandTitle
                                        color: root.statusBandText
                                        font.pixelSize: root.scaledTextSize(root.compactLayout ? 13 : 16)
                                        font.bold: true
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        text: root.statusBandDetail
                                        color: root.statusBandText
                                        font.pixelSize: root.scaledTextSize(root.compactLayout ? 11 : 12)
                                        elide: Text.ElideRight
                                        maximumLineCount: 1
                                        Layout.fillWidth: true
                                    }
                                }
                                DarkButton {
                                    id: statusRetryButton
                                    visible: root.statusBandRetry
                                    text: qsTr("Tentar novamente")
                                    icon.name: "view-refresh"
                                    // A faixa é uma superfície fixa escura mesmo em
                                    // tema claro: sem a tinta calculada o rótulo
                                    // herdava o texto escuro do tema e sumia.
                                    palette.buttonText: root.statusBandText
                                    Layout.minimumHeight: 48
                                    Layout.minimumWidth: root.compactLayout ? 48 : 150
                                    Accessible.name: text
                                    Accessible.description: qsTr("Repete somente a leitura GET /status; nenhuma mudança é feita.")
                                    background: Rectangle {
                                        color: statusRetryButton.activeFocus ? root.raisedColor : "transparent"
                                        radius: 6
                                        border.color: statusRetryButton.activeFocus
                                            ? root.cyanColor : root.statusBandAccent
                                        border.width: statusRetryButton.activeFocus ? 2 : 1
                                    }
                                    onClicked: root.retryStatus()
                                }
                            }
                        }

                        Rectangle {
                            visible: root.showAttentionBanner
                            color: "#24180b"
                            border.color: root.amberColor
                            border.width: 1
                            radius: 8
                            Layout.fillWidth: true
                            Layout.maximumWidth: root.ultrawideLayout ? 1400 : -1
                            Layout.alignment: Qt.AlignHCenter
                            Layout.leftMargin: root.compactLayout ? 8 : 14
                            Layout.rightMargin: root.compactLayout ? 8 : 14
                            Layout.topMargin: root.compactLayout ? 7 : 12
                            Layout.preferredHeight: root.compactLayout ? 60 : 72

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: root.compactLayout ? 10 : 18
                                anchors.rightMargin: root.compactLayout ? 8 : 14
                                spacing: root.compactLayout ? 7 : 12
                                ToolButton {
                                    enabled: false
                                    Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                    icon.name: "dialog-warning"
                                    icon.color: root._contrastTextColor("#24180b")
                                    icon.width: root.compactLayout ? 22 : 30
                                    icon.height: root.compactLayout ? 22 : 30
                                    background: Item {}
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    RowLayout {
                                        Label {
                                            text: root.hasConflicts
                                                ? qsTr("Outro serviço controla o Desktop")
                                                : root.desktopStatus.truthState === "stale"
                                                    ? qsTr("Perfil do Desktop desatualizado")
                                                    : root.desktopStatus.truthState === "unapplied"
                                                        ? qsTr("Nenhum perfil foi aplicado")
                                                        : qsTr("Observação do Desktop degradada")
                                            color: root._contrastTextColor("#24180b")
                                            font.pixelSize: root.scaledTextSize(root.compactLayout ? 14 : 17)
                                            font.bold: true
                                        }
                                        Label {
                                            visible: !root.compactLayout
                                            text: root.hasConflicts ? "E-DESKTOP-OWNER-CONFLICT"
                                                : root.truthStateLabel(root.desktopStatus.truthState).toUpperCase()
                                            color: root._contrastTextColor("#24180b")
                                            font.pixelSize: root.scaledTextSize(11)
                                        }
                                    }
                                    Label {
                                        text: root.hasConflicts
                                            ? qsTr("Várias ações estão bloqueadas até o conflito ser resolvido.")
                                            : (root.desktopStatus.statusReasons || []).length > 0
                                                ? root.desktopStatus.statusReasons[0]
                                                : qsTr("Revise o perfil desejado, aplicado e observado.")
                                        color: root._contrastTextColor("#24180b")
                                        font.pixelSize: root.scaledTextSize(root.compactLayout ? 11 : 13)
                                        elide: Text.ElideRight
                                        maximumLineCount: 1
                                    }
                                }
                                DarkButton {
                                    id: resolveBannerButton
                                    text: root.hasConflicts ? qsTr("Resolver agora")
                                        : root.desktopStatus.truthState === "degraded"
                                            ? qsTr("Ver diagnóstico") : qsTr("Revisar perfis")
                                    palette.buttonText: root._contrastTextColor(
                                        resolveBannerButton.activeFocus ? "#3b2b18" : "#201a13")
                                    icon.name: "go-next"
                                    Layout.minimumHeight: 48
                                    Accessible.name: text
                                    background: Rectangle {
                                        color: resolveBannerButton.activeFocus ? "#3b2b18" : "#201a13"
                                        radius: 6
                                        border.color: resolveBannerButton.activeFocus ? root.cyanColor : "#705127"
                                        border.width: resolveBannerButton.activeFocus ? 2 : 1
                                    }
                                    onClicked: {
                                        if (root.hasConflicts)
                                            root.beginConflictResolution()
                                        else
                                            root.sectionIndex = root.desktopStatus.truthState === "degraded" ? 6 : 3
                                    }
                                }
                                DarkButton {
                                    visible: !root.hasConflicts
                                    text: qsTr("Dispensar")
                                    palette.buttonText: root._contrastTextColor("#24180b")
                                    Layout.minimumHeight: 48
                                    Accessible.name: qsTr("Dispensar alerta nesta sessão")
                                    Accessible.description: qsTr("O estado real permanece; só oculta o banner até o próximo conflito.")
                                    background: Rectangle {
                                        color: "transparent"
                                        radius: 6
                                        border.color: parent.activeFocus ? root.cyanColor : "#705127"
                                        border.width: parent.activeFocus ? 2 : 1
                                    }
                                    onClicked: root.attentionBannerDismissed = true
                                }
                            }
                        }

                        Rectangle {
                            visible: root.bridgeUnavailable
                            color: "#352020"
                            border.color: "#d45454"
                            border.width: 1
                            radius: 8
                            Layout.fillWidth: true
                            Layout.leftMargin: 14
                            Layout.rightMargin: 14
                            Layout.topMargin: 7
                            Layout.preferredHeight: 46

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 14
                                anchors.rightMargin: 14
                                spacing: 10
                                ToolButton {
                                    enabled: false
                                    Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                    icon.name: "network-offline"
                                    icon.color: "#d45454"
                                    icon.width: 22
                                    icon.height: 22
                                    background: Item {}
                                }
                                Label {
                                    text: qsTr("Central desconectada — alterações locais não serão sincronizadas")
                                    color: "#f2f6fb"
                                    font.pixelSize: root.scaledTextSize(12)
                                    Layout.fillWidth: true
                                    elide: Text.ElideRight
                                }
                            }
                        }

                        ColumnLayout {
                            visible: root.activeErrors.length > 0
                            Layout.fillWidth: true
                            spacing: 0

                            Repeater {
                                model: root.errorsExpanded || root.activeErrors.length <= 1
                                    ? root.activeErrors : root.activeErrors.slice(0, 1)
                                ErrorCard {
                                    Layout.fillWidth: true
                                    errorObject: modelData
                                    visualScale: root.visualScale
                                    compact: root.cardDuplicaAFaixa(modelData)
                                    onDismiss: root.dismissError(errorObject ? errorObject.code : "")
                                    onShowDiagnostics: root.beginDiagnosticsExport("support")
                                    Component.onCompleted: resolve(modelData)
                                }
                            }
                            DarkButton {
                                objectName: "errorGroupToggle"
                                visible: root.activeErrors.length > 1
                                Layout.fillWidth: true
                                Layout.minimumHeight: root._themeBridge.minimumTarget
                                text: root.errorsExpanded
                                    ? qsTr("Recolher erros")
                                    : qsTr("Mostrar mais %1 erro(s) ativo(s)").arg(root.activeErrors.length - 1)
                                Accessible.name: text
                                onClicked: root.errorsExpanded = !root.errorsExpanded
                            }
                        }

                        StackLayout {
                            id: contentStack
                            currentIndex: root.sectionIndex
                            Layout.fillWidth: true
                            Layout.fillHeight: true

                            // Visão geral
                            ScrollView {
                                id: overviewScroll
                                clip: true
                                contentWidth: availableWidth
                                ColumnLayout {
                                    width: Math.min(parent.width, root.contentMaxWidth)
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    spacing: root.compactLayout ? 12 : 18
                                    anchors.margins: 28
                                    // A entrada editorial fica isolada do shell:
                                    // Home só recebe projeções já publicadas e
                                    // delega a navegação à fonte única de seções.
                                    EditorialHome {
                                        id: editorialHome
                                        steamGames: root.steamGameplayData.games || []
                                        emulation: root.emulationData
                                        playtime: root.playtimeData
                                        collections: root.collectionData
                                        components: root.emulatorItems
                                        sync: root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync
                                            ? root.desktopStatus.dashboard.sync : ({})
                                        doctor: root.desktopStatus.dashboard && root.desktopStatus.dashboard.doctor
                                            ? root.desktopStatus.dashboard.doctor : ({})
                                        libraryHealth: root.libraryHealthData
                                        loading: !root.statusHasData
                                        needsAttention: root.needsAttention
                                        reducedMotion: root.reducedMotion
                                        highContrast: root.highContrast
                                        themeMinimumTarget: root._themeBridge.minimumTarget
                                        typography: root._themeBridge.typographyRoles
                                        backgroundColor: root.backgroundColor
                                        surfaceColor: root.surfaceColor
                                        raisedColor: root.raisedColor
                                        borderColor: root.borderColor
                                        textColor: root.textColor
                                        mutedColor: root.mutedColor
                                        cyanColor: root.cyanColor
                                        cyanDarkColor: root.cyanDarkColor
                                        greenColor: root.greenColor
                                        amberColor: root.amberColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        onLibraryRequested: function(systemId) {
                                            editorialLibraryPage.systemFilter = systemId
                                            editorialLibraryPage.collectionFilter = ""
                                            editorialLibraryPage.initialFilter = ""
                                            editorialLibraryPage.resetMetadataFilters()
                                            editorialLibraryPage.selectedIndex = 0
                                            editorialLibraryPage.view = "library"
                                            root.sectionIndex = root.sectionIndexOf("library")
                                        }
                                        onCollectionRequested: function(collectionId) {
                                            editorialLibraryPage.systemFilter = "all"
                                            editorialLibraryPage.collectionFilter = collectionId
                                            editorialLibraryPage.initialFilter = ""
                                            editorialLibraryPage.resetMetadataFilters()
                                            editorialLibraryPage.selectedIndex = 0
                                            editorialLibraryPage.view = "library"
                                            root.sectionIndex = root.sectionIndexOf("library")
                                        }
                                        onSystemRequested: root.sectionIndex = root.sectionIndexOf("system")
                                        onContinueRequested: function(game) { root.performContinueGame(game) }
                                        onMaintenanceRequested: function(area) {
                                            root.sectionIndex = root.sectionIndexOf(area)
                                        }
                                    }
                                    // Stack legado da visão geral: EditorialHome é a entrada
                                    // canónica. Mantido oculto para não duplicar pendências/
                                    // continuar/áreas (auditoria P1-10); ids de teste preservados.
                                    Label {
                                        visible: false
                                        text: qsTr("Visão geral")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(root.compactLayout ? 24 : 30)
                                        font.bold: true
                                        Layout.topMargin: root.compactLayout ? 12 : 24
                                        Layout.leftMargin: root.responsiveGutter
                                    }
                                    Label {
                                        visible: false
                                        text: root.deviceSummary()
                                        color: root.mutedColor
                                        font.pixelSize: root.scaledTextSize(15)
                                        Layout.leftMargin: root.responsiveGutter
                                    }
                                    Rectangle {
                                        visible: false
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        Layout.minimumHeight: root.compactLayout ? 96 : 124
                                        color: root.surfaceColor
                                        radius: 10
                                        border.color: root.borderColor
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: root.compactLayout ? 12 : 20
                                            spacing: root.compactLayout ? 12 : 22
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Label {
                                                    text: root.needsAttention ? qsTr("Ação necessária") : qsTr("Sistema pronto")
                                                    color: root.needsAttention ? root.amberColor : root.greenColor
                                                    font.pixelSize: root.scaledTextSize(root.compactLayout ? 18 : 22)
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: root.needsAttention
                                                        ? qsTr("Revise o estado real do Desktop antes de aplicar configurações.")
                                                        : qsTr("Perfil, display e providers foram verificados.")
                                                    color: root.textColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                            }
                                            Button {
                                                text: root.hasConflicts ? qsTr("Resolver conflito")
                                                    : root.desktopTruthNeedsAttention ? qsTr("Revisar perfis")
                                                    : qsTr("Ver sistema")
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                onClicked: {
                                                    if (root.hasConflicts)
                                                        root.beginConflictResolution()
                                                    else
                                                        root.sectionIndex = root.desktopTruthNeedsAttention ? 3 : 6
                                                }
                                            }
                                        }
                                    }
                                    RowLayout {
                                        visible: false
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        Label {
                                            text: qsTr("Continuar jogando")
                                            color: root.textColor
                                            font.pixelSize: root.scaledTextSize(20)
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: root.playtimeLabel(root.playtimeData.totalPlayedSeconds)
                                            color: root.mutedColor
                                            Accessible.name: qsTr("Tempo total: %1").arg(text)
                                        }
                                    }
                                    Rectangle {
                                        visible: false
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        Layout.minimumHeight: 72
                                        color: root.surfaceColor
                                        radius: 8
                                        border.color: root.borderColor
                                        Label {
                                            anchors.centerIn: parent
                                            width: parent.width - 32
                                            horizontalAlignment: Text.AlignHCenter
                                            text: qsTr("Seu histórico aparecerá aqui após a primeira sessão gerenciada.")
                                            color: root.mutedColor
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                    Repeater {
                                        id: playtimeRepeater
                                        model: root.playtimeData.games
                                            ? root.playtimeData.games.slice(0, 4) : []
                                        delegate: Button {
                                            required property var modelData
                                            visible: false
                                            Layout.fillWidth: true
                                            Layout.leftMargin: root.responsiveGutter
                                            Layout.rightMargin: root.responsiveGutter
                                            Layout.minimumHeight: 64
                                            enabled: true
                                            Accessible.name: qsTr("%1, %2, %3")
                                                .arg(modelData.title)
                                                .arg(root.playtimeLabel(modelData.playedSeconds))
                                                .arg(root.continueStateLabel(modelData.continueState))
                                            onClicked: root.performContinueGame(modelData)
                                            contentItem: RowLayout {
                                                spacing: 12
                                                ModernIcon {
                                                    iconName: modelData.source === "steam"
                                                        ? "steam" : "input-gaming"
                                                    iconColor: modelData.continueState === "interrupted"
                                                        ? root.amberColor : root.cyanColor
                                                    Layout.preferredWidth: 28
                                                    Layout.preferredHeight: 28
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 2
                                                    Label {
                                                        text: modelData.title
                                                        color: root.textColor
                                                        font.bold: true
                                                        elide: Text.ElideRight
                                                        Layout.fillWidth: true
                                                    }
                                                    Label {
                                                        text: qsTr("%1 · %2")
                                                            .arg(root.playtimeLabel(modelData.playedSeconds))
                                                            .arg(root.continueStateLabel(modelData.continueState))
                                                        color: modelData.continueState === "interrupted"
                                                            ? root.amberColor : root.mutedColor
                                                        font.pixelSize: root.scaledTextSize(13)
                                                        elide: Text.ElideRight
                                                        Layout.fillWidth: true
                                                    }
                                                }
                                                ToolButton {
                                                    text: modelData.favorite === true ? "★" : "☆"
                                                    font.pixelSize: root.scaledTextSize(24)
                                                    Layout.minimumWidth: 48
                                                    Layout.minimumHeight: 48
                                                    Accessible.name: modelData.favorite === true
                                                        ? qsTr("Remover %1 dos favoritos").arg(modelData.title)
                                                        : qsTr("Adicionar %1 aos favoritos").arg(modelData.title)
                                                    onClicked: root.planFavorite(modelData)
                                                }
                                                Label {
                                                    text: modelData.action ? modelData.action.label : qsTr("Detalhes")
                                                    color: modelData.action
                                                        && modelData.action.enabled === true
                                                        ? root.cyanColor : root.mutedColor
                                                }
                                            }
                                        }
                                    }
                                    RowLayout {
                                        visible: false
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        Label {
                                            text: qsTr("Coleções")
                                            color: root.textColor
                                            font.pixelSize: root.scaledTextSize(20)
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Button {
                                            text: qsTr("Gerenciar")
                                            Layout.minimumHeight: 48
                                            onClicked: collectionManageDialog.open()
                                        }
                                        Label {
                                            text: qsTr("%1 favorito(s) • %2 tag(s)")
                                                .arg((root.collectionData.favorites || []).length)
                                                .arg((root.collectionData.tags || []).length)
                                            color: root.mutedColor
                                        }
                                    }
                                    Repeater {
                                        model: root.collectionData.collections || []
                                        delegate: Rectangle {
                                            required property var modelData
                                            Layout.fillWidth: true
                                            Layout.leftMargin: root.responsiveGutter
                                            Layout.rightMargin: root.responsiveGutter
                                            Layout.minimumHeight: 54
                                            color: root.surfaceColor
                                            radius: 8
                                            border.color: root.borderColor
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.margins: 12
                                                Label {
                                                    text: modelData.name
                                                    color: root.textColor
                                                    font.bold: true
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    text: qsTr("%1 jogo(s)").arg(modelData.members.length)
                                                    color: root.cyanColor
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        visible: false
                                        Layout.fillWidth: true
                                        Layout.leftMargin: root.responsiveGutter
                                        Layout.rightMargin: root.responsiveGutter
                                        Layout.minimumHeight: 92
                                        color: root.surfaceColor
                                        radius: 8
                                        border.color: root.libraryHealthData.state === "suspect"
                                            ? root.amberColor : root.borderColor
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 12
                                            spacing: 12
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Label {
                                                    text: qsTr("Saúde da coleção")
                                                    color: root.textColor
                                                    font.pixelSize: root.scaledTextSize(20)
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: root.libraryHealthData.state === "suspect"
                                                        ? qsTr("%1 suspeito(s), %2 ausente(s) ou com erro")
                                                            .arg(root.libraryHealthData.counts.suspect || 0)
                                                            .arg((root.libraryHealthData.counts.missing || 0)
                                                                + (root.libraryHealthData.counts.error || 0))
                                                        : root.libraryHealthData.state === "healthy"
                                                            ? qsTr("%1 arquivo(s) verificado(s)")
                                                                .arg(root.libraryHealthData.counts.verified || 0)
                                                            : qsTr("%1 arquivo(s) aguardando amostragem")
                                                                .arg(root.libraryHealthData.counts.unchecked || 0)
                                                    color: root.libraryHealthData.state === "suspect"
                                                        ? root.amberColor : root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                            }
                                            Button {
                                                readonly property int availableItems:
                                                    (root.libraryHealthData.counts.verified || 0)
                                                    + (root.libraryHealthData.counts.unchecked || 0)
                                                    + (root.libraryHealthData.counts.suspect || 0)
                                                    + (root.libraryHealthData.counts.missing || 0)
                                                    + (root.libraryHealthData.counts.error || 0)
                                                text: availableItems > 0
                                                    ? qsTr("Verificar amostra")
                                                    : qsTr("Varrer biblioteca primeiro")
                                                enabled: availableItems > 0
                                                Layout.minimumHeight: 48
                                                Accessible.name: qsTr("Revisar verificação anti-bitrot limitada")
                                                onClicked: root.planLibraryHealth()
                                            }
                                        }
                                    }
                                    Label {
                                        visible: false
                                        text: qsTr("Áreas principais")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(20)
                                        font.bold: true
                                        Layout.leftMargin: root.responsiveGutter
                                    }
                                    Repeater {
                                        model: root.showLegacyOverview ? [
                                            {"title": qsTr("Emuladores"), "detail": qsTr("%1 componentes · %2 precisam de atenção").arg(root.emulatorItems.length).arg(root.attentionCount(root.emulatorItems)), "target": 1, "icon": "input-gaming"},
                                            {"title": qsTr("Steam"), "detail": qsTr("Cliente, biblioteca, Steam Input e teclado"), "target": 2, "icon": "steam"},
                                            {"title": qsTr("Saves e Sync"), "detail": qsTr("Fila offline e conflitos preservados"), "target": 4, "icon": "folder-sync"}
                                        ] : []
                                        delegate: Button {
                                            required property var modelData
                                            text: modelData.title
                                            icon.name: modelData.icon
                                            Layout.fillWidth: true
                                            Layout.leftMargin: root.responsiveGutter
                                            Layout.rightMargin: root.responsiveGutter
                                            Layout.minimumHeight: root.compactLayout ? 58 : 66
                                            Accessible.name: qsTr("%1: %2").arg(modelData.title).arg(modelData.detail)
                                            onClicked: root.sectionIndex = modelData.target
                                            contentItem: RowLayout {
                                                ToolButton { enabled: false; icon.name: modelData.icon; icon.color: root.cyanColor; background: Item {} }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    Label { text: modelData.title; color: root.textColor; font.bold: true }
                                                    Label { text: modelData.detail; color: root.mutedColor; font.pixelSize: root.scaledTextSize(13) }
                                                }
                                                ToolButton { enabled: false; icon.name: "go-next"; icon.color: root.mutedColor; background: Item {} }
                                            }
                                        }
                                    }
                                    // Inset no fim do conteúdo: bottomPadding do ScrollView encolhia o viewport e deixava faixa morta.
                                    Item { Layout.fillWidth: true; Layout.preferredHeight: root.bottomSafeInset }
                                }
                            }

                            // Emuladores
                            RowLayout {
                                spacing: 0
                                Emulation {
                                    id: emulationPage
                                    emulation: root.emulationData
                                    reducedMotion: root.reducedMotion
                                    visualScale: root.visualScale
                                    backgroundColor: root.backgroundColor
                                    sidebarColor: root.sidebarColor
                                    surfaceColor: root.surfaceColor
                                    raisedColor: root.raisedColor
                                    borderColor: root.borderColor
                                    textColor: root.textColor
                                    mutedColor: root.mutedColor
                                    cyanColor: root.cyanColor
                                    cyanDarkColor: root.cyanDarkColor
                                    greenColor: root.greenColor
                                    amberColor: root.amberColor
                                    redColor: root.redColor
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    onComponentActionRequested: function(component) {
                                        root.selectedEmulator = component
                                        // Workspace: action.id (emulator.install:…), sem kind.
                                        // Dashboard legado: action.kind (component-plan/…).
                                        const action = component && component.action
                                            ? component.action : null
                                        if (action && action.id
                                                && (!action.kind || action.kind === ""))
                                            root.performEmulationAction(action)
                                        else
                                            root.performRowAction(component)
                                    }
                                    onActionRequested: function(action) {
                                        root.performEmulationAction(action)
                                    }
                                    minecraftComponents: root.minecraftComponents
                                    onSystemRequested: root.sectionIndex = 6
                                    onServicePlatformIdChanged: {
                                        if (servicePlatformId === "roblox")
                                            root.refreshRobloxFavorites()
                                    }
                                    onMinecraftComponentActionRequested: function(row) {
                                        root.performRowAction(row)
                                    }
                                    onMinecraftAddProfile: function(componentId) {
                                        root.requestAction("minecraft.profile.create", {
                                            "componentId": componentId
                                        }, function(response) {
                                            root.minecraftPreparationResult(componentId, response)
                                        })
                                    }
                                    onMinecraftOpenProfile: function(componentId, profileId) {
                                        root.requestAction("minecraft.profile.open", {
                                            "componentId": componentId, "profileId": profileId
                                        }, function(response) {
                                            root.minecraftPreparationResult(componentId, response)
                                        })
                                    }
                                    onMinecraftPollPreparation: function(componentId, jobId, retryOpening) {
                                        const payload = {
                                            "componentId": componentId, "jobId": jobId
                                        }
                                        if (retryOpening)
                                            payload.retryOpening = true
                                        root.requestAction("minecraft.profile.prepare", payload, function(response) {
                                            root.minecraftPreparationResult(componentId, response)
                                        }, function(message, status) {
                                            if (emulationPage.minecraftRows.preparationRequestFailed(
                                                    componentId, jobId, status))
                                                return true
                                            root.refreshStatus("")
                                            return false
                                        })
                                    }
                                    onMinecraftLoadControls: function(componentId, profileId, profileName) {
                                        root.requestAction("minecraft.profile.controls", {
                                            "componentId": componentId, "profileId": profileId
                                        }, function(preferences) {
                                            emulationPage.minecraftRows.showControls(
                                                componentId, profileId, profileName, preferences)
                                        })
                                    }
                                    onMinecraftLoadMatchDiagnostics: function(requestId) {
                                        const update = function(result) {
                                            emulationPage.minecraftRows.updateMatchDiagnostics(
                                                requestId, result)
                                        }
                                        if (!root.requestAction("minecraft.match.diagnostics", {}, update,
                                            function() { update(null) }))
                                            update(null)
                                    }
                                    onMinecraftSaveControls: function(componentId, profileId, controls) {
                                        const started = root.requestAction("minecraft.profile.controls.save", {
                                            "componentId": componentId,
                                            "profileId": profileId,
                                            "controls": controls
                                        }, function() {
                                            emulationPage.minecraftRows.finishSavingControls(true)
                                            root.notify(qsTr("Controles salvos para a próxima abertura."), false)
                                        }, function() {
                                            emulationPage.minecraftRows.finishSavingControls(false)
                                        })
                                        if (!started)
                                            emulationPage.minecraftRows.finishSavingControls(false)
                                    }
                                    onRobloxRequested: function(actionId, payload) {
                                        root.submitRoblox(actionId, payload)
                                    }
                                }
                                ColumnLayout {
                                    visible: false
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    spacing: 0
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.margins: 28
                                        spacing: 8
                                        RowLayout {
                                            Layout.fillWidth: true
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 2
                                                Label { text: qsTr("Gerenciar emuladores"); color: root.textColor; font.pixelSize: root.scaledTextSize(30); font.bold: true }
                                                Label { text: qsTr("Instale, atualize e restaure configurações com segurança."); color: root.mutedColor; font.pixelSize: root.scaledTextSize(15) }
                                            }
                                            Button {
                                                visible: Boolean(root.desktopStatus.recoveryRequired)
                                                text: qsTr("Estado seguro disponível")
                                                icon.name: "security-medium"
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                onClicked: recoveryDialog.open()
                                            }
                                        }
                                        Label { text: root.deviceSummary(); color: root.mutedColor; font.pixelSize: root.scaledTextSize(12) }
                                        RowLayout {
                                            spacing: 0
                                            DarkButton {
                                                id: emulatorAllFilter
                                                text: qsTr("Todos  %1").arg(root.emulatorItems.length)
                                                palette.buttonText: root.textColor
                                                checked: root.emulatorFilter === 0
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: emulatorAllFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: emulatorAllFilter.checked || emulatorAllFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: emulatorAllFilter.checked || emulatorAllFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.emulatorFilter = 0
                                            }
                                            DarkButton {
                                                id: emulatorAttentionFilter
                                                text: qsTr("Atenção  %1").arg(root.attentionCount(root.emulatorItems))
                                                palette.buttonText: root.textColor
                                                checked: root.emulatorFilter === 1
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: emulatorAttentionFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: emulatorAttentionFilter.checked || emulatorAttentionFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: emulatorAttentionFilter.checked || emulatorAttentionFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.emulatorFilter = 1
                                            }
                                            DarkButton {
                                                id: emulatorInstalledFilter
                                                text: qsTr("Instalados  %1").arg(root.readyCount(root.emulatorItems))
                                                palette.buttonText: root.textColor
                                                checked: root.emulatorFilter === 2
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: emulatorInstalledFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: emulatorInstalledFilter.checked || emulatorInstalledFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: emulatorInstalledFilter.checked || emulatorInstalledFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.emulatorFilter = 2
                                            }
                                        }
                                    }
                                    Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 20
                                        Layout.preferredHeight: 34
                                        Label { text: qsTr("EMULADOR"); color: root.mutedColor; font.pixelSize: root.scaledTextSize(11); Layout.fillWidth: true }
                                        Label { visible: root.width >= 1100; text: qsTr("ESTADO"); color: root.mutedColor; font.pixelSize: root.scaledTextSize(11); Layout.preferredWidth: 180 }
                                        Label { text: qsTr("AÇÃO"); color: root.mutedColor; font.pixelSize: root.scaledTextSize(11); Layout.preferredWidth: 132 }
                                    }
                                    ListView {
                                        id: emulatorList
                                        model: root.filterRows(root.emulatorItems, root.emulatorFilter)
                                        clip: true
                                        spacing: 2
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        Layout.leftMargin: 8
                                        Layout.rightMargin: 8
                                        currentIndex: 0
                                        delegate: ItemDelegate {
                                            required property int index
                                            required property var modelData
                                            width: ListView.view.width
                                            height: 94
                                            highlighted: root.selectedEmulator && root.selectedEmulator.id === modelData.id
                                            Accessible.name: qsTr("%1, %2").arg(modelData.name).arg(modelData.statusLabel)
                                            KeyNavigation.up: index > 0 ? emulatorList.itemAtIndex(index - 1) : navRepeater.itemAt(1)
                                            KeyNavigation.down: index + 1 < emulatorList.count ? emulatorList.itemAtIndex(index + 1) : navRepeater.itemAt(1)
                                            onClicked: root.selectedEmulator = modelData
                                            background: Rectangle {
                                                color: parent.highlighted ? "#122534" : "transparent"
                                                radius: 8
                                                border.color: parent.highlighted || parent.activeFocus ? root.cyanColor : "transparent"
                                                border.width: parent.highlighted || parent.activeFocus ? 2 : 0
                                            }
                                            contentItem: RowLayout {
                                                spacing: 14
                                                Rectangle {
                                                    color: root.raisedColor
                                                    radius: 8
                                                    border.color: root.borderColor
                                                    Layout.preferredWidth: 66
                                                    Layout.preferredHeight: 66
                                                    Image {
                                                        visible: root.brandAsset(modelData.iconName) !== ""
                                                        anchors.centerIn: parent
                                                        source: root.brandAsset(modelData.iconName)
                                                        sourceSize.width: 48
                                                        sourceSize.height: 48
                                                        width: 48
                                                        height: 48
                                                        fillMode: Image.PreserveAspectFit
                                                        Accessible.name: qsTr("Logotipo %1").arg(modelData.name)
                                                    }
                                                    ToolButton {
                                                        visible: root.brandAsset(modelData.iconName) === ""
                                                        anchors.centerIn: parent
                                                        enabled: false
                                                        icon.name: modelData.iconName
                                                        icon.width: 36
                                                        icon.height: 36
                                                        icon.color: root.cyanColor
                                                        background: Item {}
                                                    }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 3
                                                    Label { text: modelData.name; color: root.textColor; font.pixelSize: root.scaledTextSize(17); font.bold: true }
                                                    Label { text: modelData.description; color: root.mutedColor; font.pixelSize: root.scaledTextSize(12) }
                                                    RowLayout {
                                                        Repeater {
                                                            model: modelData.systems || []
                                                            delegate: Label {
                                                                required property string modelData
                                                                text: modelData
                                                                color: root.mutedColor
                                                                font.pixelSize: root.scaledTextSize(11)
                                                                leftPadding: 6
                                                                rightPadding: 6
                                                                background: Rectangle { color: root.surfaceColor; radius: 4; border.color: root.borderColor }
                                                            }
                                                        }
                                                    }
                                                }
                                                RowLayout {
                                                    visible: root.width >= 1100
                                                    Layout.preferredWidth: 180
                                                    ToolButton { enabled: false; icon.name: root.stateIcon(modelData.state); icon.color: root.stateColor(modelData.state); background: Item {} }
                                                    ColumnLayout {
                                                        spacing: 0
                                                        Label { text: modelData.statusLabel; color: root.stateColor(modelData.state); font.pixelSize: root.scaledTextSize(13) }
                                                        Label { text: modelData.versionLabel || "—"; color: root.mutedColor; font.pixelSize: root.scaledTextSize(11) }
                                                    }
                                                }
                                                DarkButton {
                                                    id: componentRowAction
                                                    text: modelData.action.label
                                                    palette.buttonText: componentRowAction.enabled ? root.textColor : root.mutedColor
                                                    enabled: modelData.action.enabled
                                                    Layout.preferredWidth: 132
                                                    Layout.minimumHeight: 48
                                                    Accessible.name: qsTr("%1: %2").arg(text).arg(modelData.name)
                                                    background: Rectangle {
                                                        color: componentRowAction.enabled ? root.raisedColor : root.surfaceColor
                                                        radius: 6
                                                        border.color: componentRowAction.activeFocus ? root.cyanColor : root.borderColor
                                                        border.width: componentRowAction.activeFocus ? 2 : 1
                                                    }
                                                    onClicked: {
                                                        root.selectedEmulator = modelData
                                                        root.performRowAction(modelData)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }

                                Rectangle {
                                    visible: false
                                    color: root.surfaceColor
                                    border.color: root.borderColor
                                    Layout.preferredWidth: 292
                                    Layout.fillHeight: true
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 20
                                        spacing: 14
                                        Label {
                                            text: root.selectedEmulator ? root.selectedEmulator.name : qsTr("Emulador")
                                            color: root.textColor
                                            font.pixelSize: root.scaledTextSize(20)
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: root.selectedEmulator ? root.selectedEmulator.statusLabel : ""
                                            color: root.selectedEmulator ? root.stateColor(root.selectedEmulator.state) : root.mutedColor
                                            font.pixelSize: root.scaledTextSize(14)
                                        }
                                        Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }
                                        Label { text: qsTr("Sobre"); color: root.textColor; font.bold: true }
                                        Label {
                                            text: root.selectedEmulator ? root.selectedEmulator.detail : ""
                                            color: root.mutedColor
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            visible: root.selectedEmulator && root.selectedEmulator.blockedReason
                                            text: root.selectedEmulator ? root.selectedEmulator.blockedReason : ""
                                            color: root.amberColor
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Item { Layout.fillHeight: true }
                                        DarkButton {
                                            id: componentDetailAction
                                            visible: root.selectedEmulator !== null
                                            text: root.selectedEmulator ? root.selectedEmulator.action.label : ""
                                            palette.buttonText: componentDetailAction.enabled ? root.textColor : root.mutedColor
                                            enabled: root.selectedEmulator && root.selectedEmulator.action.enabled
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: 48
                                            Accessible.name: text
                                            background: Rectangle {
                                                color: componentDetailAction.enabled ? root.raisedColor : root.surfaceColor
                                                radius: 6
                                                border.color: componentDetailAction.activeFocus ? root.cyanColor : root.borderColor
                                                border.width: componentDetailAction.activeFocus ? 2 : 1
                                            }
                                            onClicked: root.performRowAction(root.selectedEmulator)
                                        }
                                    }
                                }
                            }

                            // Steam
                            RowLayout {
                                spacing: 0
                                SteamGameplay {
                                    id: steamGameplayPage
                                    gameplay: root.steamGameplayData
                                    desktopStatus: root.desktopStatus
                                    reducedMotion: root.reducedMotion
                                    visualScale: root.visualScale
                                    initialArea: root.steamArea
                                    backgroundColor: root.backgroundColor
                                    surfaceColor: root.surfaceColor
                                    raisedColor: root.raisedColor
                                    borderColor: root.borderColor
                                    textColor: root.textColor
                                    mutedColor: root.mutedColor
                                    cyanColor: root.cyanColor
                                    cyanDarkColor: root.cyanDarkColor
                                    greenColor: root.greenColor
                                    amberColor: root.amberColor
                                    redColor: root.redColor
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    onPlanRequested: function(payload) {
                                        root.requestAction("steam.gameplay.plan", payload, function(response) {
                                            steamGameplayPage.showPlan(response.plan)
                                        })
                                    }
                                    onApplyRequested: function(planId, confirmToken) {
                                        root.requestAction("steam.gameplay.apply", {
                                            "planId": planId,
                                            "confirmToken": confirmToken
                                        }, function(response) {
                                            steamGameplayPage.profileLastOperationId =
                                                response.operationId || ""
                                            root.refreshStatus(response.message || qsTr("Perfil Steam salvo"))
                                        })
                                    }
                                    onProfileRollbackRequested: function(operationId) {
                                        root.requestAction("steam.gameplay.rollback", {
                                            "operationId": operationId
                                        }, function() {
                                            steamGameplayPage.profileLastOperationId = ""
                                            root.refreshStatus(qsTr("Perfil Steam restaurado"))
                                        })
                                    }
                                    onSystemRequested: root.sectionIndex = 6
                                    onDesktopProfilePlanRequested: function(profile) {
                                        root.requestAction("desktop.profile.plan", {"profile": profile}, function(response) {
                                            steamGameplayPage.showDesktopPlan(response.plan)
                                        })
                                    }
                                    onDesktopProfileApplyRequested: function(planId, confirmToken) {
                                        root.requestAction("desktop.profile.apply", {
                                            "planId": planId,
                                            "confirmToken": confirmToken
                                        }, function() {
                                            root.refreshStatus(qsTr("Perfil do Modo Desktop aplicado"))
                                        })
                                    }
                                    onDesktopSafeResetRequested: root.beginQuickReset()
                                    onDesktopConflictRequested: root.beginConflictResolution()
                                    onDesktopRecoveryRequested: root.requestAction(
                                        "desktop.recover", {}, function() {
                                            root.refreshStatus(qsTr("Estado Desktop seguro restaurado"))
                                        }
                                    )
                                    onDesktopKeyboardRequested: function(language) { root.openKeyboard(language) }
                                    onDesktopAshytermRequested: root.requestAction("terminal.open", {}, function(response) {
                                        root.notify(qsTr("Terminal Ashy aberto"), false)
                                    })
                                    onDesktopPanelAutoHideRequested: function(enable) {
                                        root.requestAction("panel.autohide", {"enable": enable}, function(response) {
                                            root.notify(qsTr("Painel auto-ocultar %1").arg(enable ? qsTr("ativado") : qsTr("desativado")), false)
                                        })
                                    }
                                    onDesktopKeyboardSoundRequested: function(enable) {
                                        root.requestAction("keyboard.settings", {"sound": enable}, function(response) {
                                            root.notify(qsTr("Som do teclado %1").arg(enable ? qsTr("ativado") : qsTr("desativado")), false)
                                        })
                                    }
                                    onDesktopKeyboardThemeRequested: function(dark) {
                                        root.requestAction("keyboard.settings", {"theme": dark ? "SuruDark" : "Ambiance"}, function(response) {
                                            root.notify(qsTr("Tema do teclado: %1").arg(dark ? qsTr("escuro") : qsTr("claro")), false)
                                        })
                                    }
                                    onDesktopGamemodeReturnRequested: root.beginGamemodeReturn()
                                    onSteamInputRequested: function(gameId) {
                                        root.requestAction("steam.input.open", {
                                            "gameId": gameId
                                        }, function() {
                                            root.notify(qsTr("Configuração Steam Input aberta"), false)
                                        })
                                    }
                                    onLauncherRecoveryRequested: function(gameId) {
                                        root.requestAction("steam.gameplay.recover", {
                                            "gameId": gameId
                                        }, function() {
                                            root.refreshStatus(qsTr("Estado do lançamento restaurado"))
                                        })
                                    }
                                    onLaunchOptionsPlanRequested: function(gameId) {
                                        root.requestAction("steam.launch-options.plan", {
                                            "gameId": gameId
                                        }, function(response) {
                                            steamGameplayPage.showLaunchOptionsPlan(response.plan)
                                        })
                                    }
                                    onLaunchOptionsApplyRequested: function(planId, confirmToken, gameId) {
                                        root.requestAction("steam.launch-options.apply", {
                                            "planId": planId,
                                            "confirmToken": confirmToken,
                                            "gameId": gameId
                                        }, function(response) {
                                            root.refreshStatus(response.message || qsTr("Lançamento configurado"))
                                        })
                                    }
                                    onLaunchOptionsRollbackRequested: function(operationId) {
                                        root.requestAction("steam.launch-options.rollback", {
                                            "operationId": operationId
                                        }, function(response) {
                                            root.refreshStatus(response.message || qsTr("Configuração restaurada"))
                                        })
                                    }
                                    onMaintenancePlanRequested: function(gameId, categories) {
                                        root.requestAction("steam.maintenance.plan", {
                                            "gameId": gameId,
                                            "categories": categories
                                        }, function(response) {
                                            steamGameplayPage.showMaintenancePlan(response)
                                        })
                                    }
                                    onMaintenanceApplyRequested: function(planId, confirmToken, confirmPhrase) {
                                        root.requestAction("steam.maintenance.apply", {
                                            "planId": planId,
                                            "confirmToken": confirmToken,
                                            "confirmPhrase": confirmPhrase
                                        }, function(response) {
                                            root.refreshStatus(qsTr("%1 liberados com segurança").arg(
                                                Sizes.bytes(response.freedBytes)
                                            ))
                                        })
                                    }
                                    onMaintenanceRecoveryRequested: {
                                        root.requestAction("steam.maintenance.recover", {}, function() {
                                            root.refreshStatus(qsTr("Limpeza interrompida concluída"))
                                        })
                                    }
                                    onMediaPlanRequested: function(gameId, accountId, packagePath) {
                                        root.requestAction("steam.media.plan", {
                                            "gameId": gameId,
                                            "accountId": accountId,
                                            "packagePath": packagePath
                                        }, function(response) {
                                            steamGameplayPage.showMediaPlan(response)
                                        })
                                    }
                                    onMediaApplyRequested: function(planId, confirmToken) {
                                        root.requestAction("steam.media.apply", {
                                            "planId": planId,
                                            "confirmToken": confirmToken
                                        }, function(response) {
                                            steamGameplayPage.mediaLastOperationId = response.operationId || ""
                                            root.refreshStatus(response.message || qsTr("Pacote de mídia aplicado"))
                                        })
                                    }
                                    onMediaRollbackRequested: function(operationId) {
                                        root.requestAction("steam.media.rollback", {
                                            "operationId": operationId
                                        }, function() {
                                            steamGameplayPage.mediaLastOperationId = ""
                                            root.refreshStatus(qsTr("Mídia anterior restaurada"))
                                        })
                                    }
                                }
                                ColumnLayout {
                                    visible: false
                                    Layout.preferredWidth: 0
                                    Layout.fillWidth: false
                                    Layout.fillHeight: true
                                    spacing: 0
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.margins: 28
                                        spacing: 8
                                        Label { text: qsTr("Steam e integração"); color: root.textColor; font.pixelSize: root.scaledTextSize(30); font.bold: true }
                                        Label { text: qsTr("Gerencie cliente, biblioteca, Steam Input e teclado em um só lugar."); color: root.mutedColor; font.pixelSize: root.scaledTextSize(15) }
                                        Label { text: root.deviceSummary(); color: root.mutedColor; font.pixelSize: root.scaledTextSize(12) }
                                        RowLayout {
                                            spacing: 0
                                            DarkButton {
                                                id: steamAllFilter
                                                text: qsTr("Todos  %1").arg(root.steamItems.length)
                                                palette.buttonText: root.textColor
                                                checked: root.steamFilter === 0
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: steamAllFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: steamAllFilter.checked || steamAllFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: steamAllFilter.checked || steamAllFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.steamFilter = 0
                                            }
                                            DarkButton {
                                                id: steamAttentionFilter
                                                text: qsTr("Atenção  %1").arg(root.attentionCount(root.steamItems))
                                                palette.buttonText: root.textColor
                                                checked: root.steamFilter === 1
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: steamAttentionFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: steamAttentionFilter.checked || steamAttentionFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: steamAttentionFilter.checked || steamAttentionFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.steamFilter = 1
                                            }
                                            DarkButton {
                                                id: steamReadyFilter
                                                text: qsTr("Prontos  %1").arg(root.readyCount(root.steamItems))
                                                palette.buttonText: root.textColor
                                                checked: root.steamFilter === 2
                                                checkable: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                background: Rectangle {
                                                    color: steamReadyFilter.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: steamReadyFilter.checked || steamReadyFilter.activeFocus ? root.cyanColor : root.borderColor
                                                    border.width: steamReadyFilter.checked || steamReadyFilter.activeFocus ? 2 : 1
                                                    radius: 6
                                                }
                                                onClicked: root.steamFilter = 2
                                            }
                                        }
                                    }
                                    Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }
                                    ListView {
                                        id: steamList
                                        model: root.filterRows(root.steamItems, root.steamFilter)
                                        clip: true
                                        spacing: 2
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        Layout.leftMargin: 8
                                        Layout.rightMargin: 8
                                        delegate: ItemDelegate {
                                            required property int index
                                            required property var modelData
                                            width: ListView.view.width
                                            height: 94
                                            highlighted: root.selectedSteam && root.selectedSteam.id === modelData.id
                                            Accessible.name: qsTr("%1, %2").arg(modelData.name).arg(modelData.statusLabel)
                                            KeyNavigation.up: index > 0 ? steamList.itemAtIndex(index - 1) : navRepeater.itemAt(2)
                                            KeyNavigation.down: index + 1 < steamList.count ? steamList.itemAtIndex(index + 1) : navRepeater.itemAt(2)
                                            onClicked: root.selectedSteam = modelData
                                            background: Rectangle {
                                                color: parent.highlighted ? "#122534" : "transparent"
                                                radius: 8
                                                border.color: parent.highlighted || parent.activeFocus ? root.cyanColor : "transparent"
                                                border.width: parent.highlighted || parent.activeFocus ? 2 : 0
                                            }
                                            contentItem: RowLayout {
                                                spacing: 14
                                                Rectangle {
                                                    color: root.raisedColor
                                                    radius: 8
                                                    border.color: root.borderColor
                                                    Layout.preferredWidth: 66
                                                    Layout.preferredHeight: 66
                                                    Image {
                                                        visible: root.brandAsset(modelData.iconName) !== ""
                                                        anchors.centerIn: parent
                                                        source: root.brandAsset(modelData.iconName)
                                                        sourceSize.width: 48
                                                        sourceSize.height: 48
                                                        width: 48
                                                        height: 48
                                                        fillMode: Image.PreserveAspectFit
                                                        Accessible.name: qsTr("Logotipo %1").arg(modelData.name)
                                                    }
                                                    ToolButton {
                                                        visible: root.brandAsset(modelData.iconName) === ""
                                                        anchors.centerIn: parent
                                                        enabled: false
                                                        icon.name: modelData.iconName
                                                        icon.width: 36
                                                        icon.height: 36
                                                        icon.color: root.cyanColor
                                                        background: Item {}
                                                    }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 3
                                                    Label { text: modelData.name; color: root.textColor; font.pixelSize: root.scaledTextSize(17); font.bold: true }
                                                    Label { text: modelData.description; color: root.mutedColor; font.pixelSize: root.scaledTextSize(12) }
                                                    Label { text: modelData.versionLabel || ""; color: root.mutedColor; font.pixelSize: root.scaledTextSize(11) }
                                                }
                                                RowLayout {
                                                    visible: root.width >= 1100
                                                    Layout.preferredWidth: 180
                                                    ToolButton { enabled: false; icon.name: root.stateIcon(modelData.state); icon.color: root.stateColor(modelData.state); background: Item {} }
                                                    Label { text: modelData.statusLabel; color: root.stateColor(modelData.state); wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                                }
                                                DarkButton {
                                                    id: steamRowAction
                                                    text: modelData.action.label
                                                    palette.buttonText: steamRowAction.enabled ? root.textColor : root.mutedColor
                                                    enabled: modelData.action.enabled
                                                    Layout.preferredWidth: 144
                                                    Layout.minimumHeight: 48
                                                    Accessible.name: qsTr("%1: %2").arg(text).arg(modelData.name)
                                                    background: Rectangle {
                                                        color: steamRowAction.enabled ? root.raisedColor : root.surfaceColor
                                                        radius: 6
                                                        border.color: steamRowAction.activeFocus ? root.cyanColor : root.borderColor
                                                        border.width: steamRowAction.activeFocus ? 2 : 1
                                                    }
                                                    onClicked: {
                                                        root.selectedSteam = modelData
                                                        root.performRowAction(modelData)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                Rectangle {
                                    visible: false
                                    color: root.surfaceColor
                                    border.color: root.borderColor
                                    Layout.preferredWidth: 292
                                    Layout.fillHeight: true
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 20
                                        spacing: 14
                                        Label {
                                            text: root.selectedSteam ? root.selectedSteam.name : "Steam"
                                            color: root.textColor
                                            font.pixelSize: root.scaledTextSize(20)
                                            font.bold: true
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: root.selectedSteam ? root.selectedSteam.statusLabel : ""
                                            color: root.selectedSteam ? root.stateColor(root.selectedSteam.state) : root.mutedColor
                                        }
                                        Rectangle { color: root.borderColor; Layout.fillWidth: true; Layout.preferredHeight: 1 }
                                        Label { text: qsTr("Integração"); color: root.textColor; font.bold: true }
                                        Label {
                                            text: root.selectedSteam ? root.selectedSteam.detail : ""
                                            color: root.mutedColor
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Label {
                                            text: qsTr("O Steam é opcional: a central e o perfil Desktop continuam funcionando sem ele.")
                                            color: root.mutedColor
                                            wrapMode: Text.WordWrap
                                            Layout.fillWidth: true
                                        }
                                        Item { Layout.fillHeight: true }
                                        DarkButton {
                                            id: steamDetailAction
                                            visible: root.selectedSteam !== null
                                            text: root.selectedSteam ? root.selectedSteam.action.label : ""
                                            palette.buttonText: steamDetailAction.enabled ? root.textColor : root.mutedColor
                                            enabled: root.selectedSteam && root.selectedSteam.action.enabled
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: 48
                                            Accessible.name: text
                                            background: Rectangle {
                                                color: steamDetailAction.enabled ? root.raisedColor : root.surfaceColor
                                                radius: 6
                                                border.color: steamDetailAction.activeFocus ? root.cyanColor : root.borderColor
                                                border.width: steamDetailAction.activeFocus ? 2 : 1
                                            }
                                            onClicked: root.performRowAction(root.selectedSteam)
                                        }
                                    }
                                }
                            }

                            // Perfis
                            ScrollView {
                                id: profilesScroll
                                clip: true
                                contentWidth: availableWidth
                                ColumnLayout {
                                    width: parent.width
                                    spacing: 16
                                    Label {
                                        text: qsTr("Perfis do Desktop")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(30)
                                        font.bold: true
                                        Layout.topMargin: 28
                                        Layout.leftMargin: 28
                                    }
                                    Label {
                                        text: qsTr("Recomendado: %1 · Desejado: %2 · Aplicado: %3 · Observado: %4")
                                            .arg(root.desktopStatus.recommendedProfile || qsTr("não verificado"))
                                            .arg(root.desktopStatus.desiredProfile || qsTr("não verificado"))
                                            .arg(root.desktopStatus.appliedProfile || qsTr("nenhum"))
                                            .arg(root.desktopStatus.observedProfile || qsTr("não verificado"))
                                        color: root.mutedColor
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                    }
                                    GridLayout {
                                        columns: root.compactLayout ? 1 : 2
                                        columnSpacing: 12
                                        rowSpacing: 12
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Repeater {
                                            model: [
                                                {"id": "auto", "label": qsTr("Automático"), "detail": qsTr("Segue o contexto recomendado do host.")},
                                                {"id": "handheld", "label": qsTr("Portátil"), "detail": qsTr("Touch, escala e painel para uso no colo.")},
                                                {"id": "dock", "label": qsTr("Dock"), "detail": qsTr("Display externo e densidade de desktop.")},
                                                {"id": "safe", "label": qsTr("Seguro"), "detail": qsTr("Recuperação mínima sem efeitos agressivos.")}
                                            ]
                                            delegate: Button {
                                                required property var modelData
                                                Layout.fillWidth: true
                                                Layout.minimumHeight: 96
                                                checkable: true
                                                checked: root.selectedProfile === modelData.id
                                                Accessible.name: qsTr("%1. Recomendado %2. Aplicado %3")
                                                    .arg(modelData.label)
                                                    .arg(root.desktopStatus.recommendedProfile === modelData.id
                                                        || (modelData.id === "auto" && root.desktopStatus.recommendedProfile)
                                                        ? qsTr("sim") : qsTr("não"))
                                                    .arg(root.desktopStatus.appliedProfile
                                                        && String(root.desktopStatus.appliedProfile).indexOf(modelData.id) >= 0
                                                        ? qsTr("sim") : qsTr("não"))
                                                onClicked: {
                                                    root.selectedProfile = modelData.id
                                                    profilePicker.currentIndex = ["auto", "handheld", "dock", "safe"].indexOf(modelData.id)
                                                }
                                                background: Rectangle {
                                                    radius: 10
                                                    color: parent.checked ? root.cyanDarkColor : root.surfaceColor
                                                    border.color: parent.checked || parent.activeFocus
                                                        ? root.cyanColor : root.borderColor
                                                    border.width: parent.checked || parent.activeFocus ? 2 : 1
                                                }
                                                contentItem: ColumnLayout {
                                                    spacing: 4
                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        Label {
                                                            text: modelData.label
                                                            color: root.selectedProfile === modelData.id
                                                                ? root._contrastTextColor(root.cyanDarkColor)
                                                                : root.textColor
                                                            font.bold: true
                                                            font.pixelSize: root.scaledTextSize(17)
                                                            Layout.fillWidth: true
                                                        }
                                                        Label {
                                                            visible: Boolean(root.desktopStatus.recommendedProfile)
                                                                && (
                                                                    root.desktopStatus.recommendedProfile === modelData.id
                                                                    || (modelData.id === "dock"
                                                                        && root.desktopStatus.recommendedProfile === "docked-desktop")
                                                                    || (modelData.id === "handheld"
                                                                        && root.desktopStatus.recommendedProfile === "handheld-desktop")
                                                                    || (modelData.id === "safe"
                                                                        && (root.desktopStatus.recommendedProfile === "safe"
                                                                            || root.desktopStatus.recommendedProfile === "safe-desktop"))
                                                                    || modelData.id === "auto"
                                                                )
                                                            text: qsTr("Recomendado")
                                                            color: root.selectedProfile === modelData.id
                                                                ? root._contrastTextColor(root.cyanDarkColor)
                                                                : root.cyanColor
                                                            font.pixelSize: root.scaledTextSize(11)
                                                        }
                                                    }
                                                    Label {
                                                        text: modelData.detail
                                                        color: root.selectedProfile === modelData.id
                                                            ? root._contrastTextColor(root.cyanDarkColor)
                                                            : root.mutedColor
                                                        wrapMode: Text.WordWrap
                                                        Layout.fillWidth: true
                                                        font.pixelSize: root.scaledTextSize(12)
                                                    }
                                                    Label {
                                                        text: {
                                                            const applied = String(root.desktopStatus.appliedProfile || "")
                                                            const desired = String(root.desktopStatus.desiredProfile || "")
                                                            const observed = String(root.desktopStatus.observedProfile || "")
                                                            const tags = []
                                                            if (desired.indexOf(modelData.id) >= 0
                                                                    || (modelData.id === "dock" && desired.indexOf("docked") >= 0)
                                                                    || (modelData.id === "handheld" && desired.indexOf("handheld") >= 0)
                                                                    || (modelData.id === "safe" && desired.indexOf("safe") >= 0)
                                                                    || (modelData.id === "auto" && desired === "auto"))
                                                                tags.push(qsTr("Desejado"))
                                                            if (applied.indexOf(modelData.id) >= 0
                                                                    || (modelData.id === "dock" && applied.indexOf("docked") >= 0)
                                                                    || (modelData.id === "handheld" && applied.indexOf("handheld") >= 0)
                                                                    || (modelData.id === "safe" && applied.indexOf("safe") >= 0))
                                                                tags.push(qsTr("Aplicado"))
                                                            if (observed.indexOf(modelData.id) >= 0
                                                                    || (modelData.id === "dock" && observed.indexOf("docked") >= 0)
                                                                    || (modelData.id === "handheld" && observed.indexOf("handheld") >= 0))
                                                                tags.push(qsTr("Observado"))
                                                            return tags.length > 0 ? tags.join(" · ") : qsTr("Não verificado neste host")
                                                        }
                                                        color: root.selectedProfile === modelData.id
                                                            ? root._contrastTextColor(root.cyanDarkColor)
                                                            : root.amberColor
                                                        font.pixelSize: root.scaledTextSize(11)
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 10
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 120
                                        ColumnLayout {
                                            anchors.fill: parent
                                            anchors.margins: 20
                                            spacing: 12
                                            Label { text: qsTr("Revisar e aplicar"); color: root.textColor; font.pixelSize: root.scaledTextSize(18); font.bold: true }
                                            SteamComboBox {
                                                id: profilePicker
                                                Layout.fillWidth: true
                                                Layout.minimumHeight: 48
                                                model: [qsTr("Automático"), qsTr("Portátil"), qsTr("Dock"), qsTr("Seguro")]
                                                Accessible.name: qsTr("Selecionar perfil")
                                                onActivated: root.selectedProfile = ["auto", "handheld", "dock", "safe"][currentIndex]
                                                KeyNavigation.down: planButton
                                            }
                                            Button {
                                                id: planButton
                                                text: qsTr("Revisar alterações")
                                                Layout.fillWidth: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                KeyNavigation.up: profilePicker
                                                KeyNavigation.down: applyButton
                                                onClicked: {
                                                    root.planRequested(root.selectedProfile)
                                                    root.requestAction("desktop.profile.plan", {"profile": root.selectedProfile}, function(response) {
                                                        root.currentPlan = response.plan
                                                        if (response.plan.blockers.length > 0)
                                                            root.notify(qsTr("Plano bloqueado: %1").arg(response.plan.blockers.join("; ")), true)
                                                        else
                                                            root.notify(qsTr("Plano pronto para revisão"), false)
                                                    })
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        visible: root.currentPlan !== null
                                        color: root.surfaceColor
                                        radius: 10
                                        border.color: root.currentPlan && root.currentPlan.blockers.length > 0 ? root.amberColor : root.cyanDarkColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 180
                                        ColumnLayout {
                                            anchors.fill: parent
                                            anchors.margins: 20
                                            spacing: 10
                                            Label { text: qsTr("Plano revisado"); color: root.textColor; font.pixelSize: root.scaledTextSize(18); font.bold: true }
                                            Label {
                                                text: root.currentPlan ? root.currentPlan.changes.join("\n") : ""
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                visible: root.currentPlan && root.currentPlan.blockers.length > 0
                                                text: root.currentPlan ? qsTr("Plano bloqueado: %1").arg(root.currentPlan.blockers.join("; ")) : ""
                                                color: root.amberColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                            Button {
                                                id: applyButton
                                                text: root.currentPlan && root.currentPlan.blockers.length > 0
                                                    ? qsTr("Aplicação bloqueada — resolva o conflito") : qsTr("Aplicar plano revisado")
                                                enabled: root.currentPlan !== null && root.currentPlan.blockers.length === 0
                                                Layout.fillWidth: true
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                KeyNavigation.up: planButton
                                                KeyNavigation.down: profilePicker
                                                onClicked: {
                                                    const actionId = root.currentPlan.target.id === "safe"
                                                        ? "desktop.profile.reset" : "desktop.profile.apply"
                                                    root.requestAction(actionId, {
                                                        "planId": root.currentPlan.planId,
                                                        "confirmToken": root.currentPlan.confirmToken
                                                    }, function(response) {
                                                        root.refreshStatus(qsTr("Perfil aplicado: %1").arg(response.profile.id))
                                                    })
                                                }
                                            }
                                        }
                                    }
                                    // Inset no fim do conteúdo: bottomPadding do ScrollView encolhia o viewport e deixava faixa morta.
                                    Item { Layout.fillWidth: true; Layout.preferredHeight: root.bottomSafeInset }
                                }
                            }

                            // Saves e Sync
                            ScrollView {
                                id: syncScroll
                                clip: true
                                contentWidth: availableWidth
                                ColumnLayout {
                                    width: parent.width
                                    spacing: 16
                                    Label { text: qsTr("Estado da sincronização"); color: root.textColor; font.pixelSize: root.scaledTextSize(30); font.bold: true; Layout.topMargin: 28; Layout.leftMargin: 28 }
                                    Rectangle {
                                        visible: !root.syncProviderPresent
                                        color: root.surfaceColor
                                        radius: 10
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 140
                                        ColumnLayout {
                                            anchors.fill: parent
                                            anchors.margins: 20
                                            spacing: 10
                                            Label {
                                                text: qsTr("Sincronização de saves ainda não configurada")
                                                color: root.textColor
                                                font.bold: true
                                                font.pixelSize: root.scaledTextSize(18)
                                            }
                                            Label {
                                                text: qsTr("Nenhum CloudPort autenticado foi publicado na bridge. A fila é somente leitura e não há retry, cancelamento ou resolução de conflito nesta versão.")
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                            Label {
                                                text: qsTr("Quando um provider estiver disponível, contadores e mutações allowlisted aparecem aqui.")
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    Label {
                                        visible: !root.syncProviderPresent
                                        text: qsTr("Somente leitura até haver provider.")
                                        color: root.amberColor
                                        Layout.leftMargin: 28
                                    }
                                    Label {
                                        visible: root.syncProviderPresent
                                        text: qsTr("Somente leitura: a bridge ainda não publicou mutações seguras.")
                                        color: root.amberColor
                                        Layout.leftMargin: 28
                                    }
                                    GridLayout {
                                        visible: root.syncProviderPresent
                                        columns: root.compactLayout ? 1 : 3
                                        columnSpacing: 12
                                        rowSpacing: 12
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Repeater {
                                            model: [
                                                {"label": qsTr("Pendentes"), "value": root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync ? root.desktopStatus.dashboard.sync.pending || 0 : 0, "icon": "view-refresh", "state": "pending"},
                                                {"label": qsTr("Conflitos preservados"), "value": root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync ? root.desktopStatus.dashboard.sync.conflicted || 0 : 0, "icon": "dialog-warning", "state": "conflicted"},
                                                {"label": qsTr("Concluídos"), "value": root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync ? root.desktopStatus.dashboard.sync.done || 0 : 0, "icon": "dialog-ok-apply", "state": "done"}
                                            ]
                                            delegate: OperationalMetricCard {
                                                required property var modelData
                                                title: modelData.label
                                                value: String(modelData.value)
                                                iconName: modelData.icon
                                                state: modelData.state
                                                surfaceColor: root.surfaceColor
                                                raisedColor: root.raisedColor
                                                borderColor: root.borderColor
                                                textColor: root.textColor
                                                mutedColor: root.mutedColor
                                                cyanColor: root.cyanColor
                                                greenColor: root.greenColor
                                                amberColor: root.amberColor
                                                redColor: root.redColor
                                                visualScale: root.visualScale
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    Rectangle {
                                        id: providerStatusCard
                                        visible: root.syncProviderPresent
                                        color: root.surfaceColor
                                        radius: 8
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: providerStatusColumn.implicitHeight + 24
                                        ColumnLayout {
                                            id: providerStatusColumn
                                            anchors.fill: parent
                                            anchors.margins: 12
                                            Label { text: qsTr("Provider"); color: root.textColor; font.bold: true }
                                            Label {
                                                text: root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync
                                                    && root.desktopStatus.dashboard.sync.provider
                                                    ? root.desktopStatus.dashboard.sync.provider.detail
                                                    : qsTr("Provider não configurado")
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    Repeater {
                                        model: root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync
                                            ? root.desktopStatus.dashboard.sync.items || [] : []
                                        delegate: Rectangle {
                                            required property var modelData
                                            color: root.surfaceColor
                                            radius: 8
                                            border.color: modelData.state === "conflicted"
                                                ? root.amberColor : root.borderColor
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 28
                                            Layout.rightMargin: 28
                                            Layout.minimumHeight: syncItemColumn.implicitHeight + 24
                                            ColumnLayout {
                                                id: syncItemColumn
                                                anchors.fill: parent
                                                anchors.margins: 12
                                                Label {
                                                    text: qsTr("Item %1 • %2")
                                                        .arg(String(modelData.id || "").slice(0, 12))
                                                        .arg(modelData.state || qsTr("desconhecido"))
                                                    color: root.textColor
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: qsTr("%1 • jogo %2 • última tentativa não publicada")
                                                        .arg(modelData.direction || qsTr("direção desconhecida"))
                                                        .arg(modelData.gameId || qsTr("não associado"))
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    visible: modelData.conflict !== null
                                                    text: qsTr("Conflito preservado; resolução exige contrato com confirmação.")
                                                    color: root.amberColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    Button {
                                                        text: qsTr("Detalhes")
                                                        Layout.minimumHeight: 48
                                                        onClicked: root.requestAction("operations.detail",
                                                            {"operationId": modelData.operationId},
                                                            function(response) {
                                                                root.operationDetail = response.operation
                                                                operationRollbackDialog.open()
                                                            }
                                                        )
                                                    }
                                                    Item { Layout.fillWidth: true }
                                                    Button {
                                                        text: qsTr("Desfazer")
                                                        enabled: Boolean(modelData.rollback
                                                            ? modelData.rollback.available
                                                            : modelData.rollbackAvailable)
                                                        Layout.minimumHeight: 48
                                                        onClicked: root.requestAction("operations.rollback.plan",
                                                            {"operationId": modelData.operationId},
                                                            function(response) {
                                                                root.operationRollbackPlan = response.plan
                                                                operationRollbackDialog.open()
                                                            }
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Label {
                                        text: root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync
                                            ? root.desktopStatus.dashboard.sync.dependency || ""
                                            : qsTr("Aguardando leitura da fila local.")
                                        color: root.mutedColor
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                    }
                                    Button {
                                        id: syncUpdateButton
                                        text: qsTr("Atualizar status")
                                        icon.name: "view-refresh"
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: root.refreshStatus(qsTr("Status de sincronização atualizado"))
                                    }
                                    // Inset no fim do conteúdo: bottomPadding do ScrollView encolhia o viewport e deixava faixa morta.
                                    Item { Layout.fillWidth: true; Layout.preferredHeight: root.bottomSafeInset }
                                }
                            }

                            // Transmissão
                            ScrollView {
                                id: castScroll
                                clip: true
                                contentWidth: availableWidth
                                ColumnLayout {
                                    width: parent.width
                                    spacing: 16
                                    Label {
                                        text: qsTr("Compartilhamento de tela")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(30)
                                        font.bold: true
                                        Layout.topMargin: 28
                                        Layout.leftMargin: 28
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 10
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 100
                                        ColumnLayout {
                                            anchors.fill: parent
                                            anchors.margins: 16
                                            spacing: 8
                                            Label {
                                                text: root.castData.state === "available"
                                                    ? qsTr("Orquestrador disponível")
                                                    : qsTr("Orquestrador não configurado")
                                                color: root.castData.state === "available"
                                                    ? root.greenColor : root.amberColor
                                                font.bold: true
                                                font.pixelSize: root.scaledTextSize(16)
                                            }
                                            Label {
                                                text: root.castData.detail
                                                    || qsTr("Configure o serviço de transmissão no host antes de descobrir receptores. Nenhuma sessão é inventada pela central.")
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    Label {
                                        text: qsTr("Ações")
                                        color: root.textColor
                                        font.bold: true
                                        font.pixelSize: root.scaledTextSize(18)
                                        Layout.leftMargin: 28
                                        Layout.topMargin: 4
                                    }
                                    Rectangle {
                                        color: root.castData.status && root.castData.status.state === "streaming"
                                            ? "#0d6e42" : root.surfaceColor
                                        radius: 8
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.preferredHeight: 48
                                        visible: root.castData.state === "available"
                                        Label {
                                            text: root.castData.status && root.castData.status.state === "streaming"
                                                ? qsTr("Transmitindo") : qsTr("Pronto para transmitir")
                                            color: root.textColor
                                            anchors.centerIn: parent
                                            font.pixelSize: root.scaledTextSize(14)
                                        }
                                    }
                                    Pane {
                                        visible: root.castReceivers.length > 0
                                        Layout.fillWidth: true
                                        padding: 16
                                        background: Rectangle { color: root.surfaceColor; radius: 6 }
                                        ColumnLayout { spacing: 8
                                            Label { text: qsTr("Receptores encontrados"); font.bold: true; color: root.textColor }
                                            Repeater {
                                                model: root.castReceivers
                                                delegate: Rectangle {
                                                    required property int index
                                                    required property var modelData
                                                    color: root.selectedReceiverId === (modelData.receiver_id || "")
                                                        ? root.cyanDarkColor : "transparent"
                                                    radius: 6
                                                    height: 44
                                                    Layout.fillWidth: true
                                                    border.color: root.selectedReceiverId === (modelData.receiver_id || "")
                                                        ? root.cyanColor : root.borderColor
                                                    Label {
                                                        text: (modelData.display_name || modelData.name || modelData.receiver_id || "")
                                                            + " — " + (modelData.protocol || "")
                                                        color: root.textColor
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        x: 12
                                                        font.pixelSize: root.scaledTextSize(14)
                                                    }
                                                    MouseArea {
                                                        anchors.fill: parent
                                                        onClicked: {
                                                            root.selectedReceiverId = modelData.receiver_id || ""
                                                            root.selectedReceiverName = modelData.display_name || modelData.name || ""
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Button {
                                        text: root.castReceivers.length > 0
                                            ? qsTr("Atualizar lista de receptores")
                                            : qsTr("Descobrir receptores")
                                        icon.name: "network-wireless"
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: root.requestAction("cast.discover", {},
                                            function(reply) {
                                                root.castReceivers = reply.receivers || reply || []
                                                root.notify(qsTr("Receptores encontrados: %1").arg(root.castReceivers.length))
                                            },
                                            function(err) { root.pushError(err) }
                                        )
                                    }
                                    Button {
                                        id: castPairButton
                                        text: qsTr("Parear receptor")
                                        icon.name: "bluetooth"
                                        enabled: root.selectedReceiverId.length > 0
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        // Apagado sem dizer por quê deixa o usuário
                                        // procurando o defeito no lugar da condição.
                                        Accessible.description: enabled ? ""
                                            : qsTr("Escolha um receptor na lista para parear.")
                                        ToolTip.visible: hovered && !enabled
                                        ToolTip.text: Accessible.description
                                        onClicked: castPinDialog.open()
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Label {
                                            text: qsTr("Capturar")
                                            color: root.textColor
                                        }
                                        ComboBox {
                                            id: castScopeSelector
                                            Layout.fillWidth: true
                                            Layout.minimumHeight: 48
                                            textRole: "label"
                                            valueRole: "value"
                                            model: [
                                                {"label": qsTr("Monitor"), "value": "monitor"},
                                                {"label": qsTr("Janela"), "value": "window"}
                                            ]
                                            Accessible.name: qsTr("Origem da captura")
                                            onActivated: root.castCaptureScope = currentValue
                                        }
                                    }
                                    Button {
                                        id: castStartButton
                                        text: qsTr("Iniciar transmissão")
                                        icon.name: "media-playback-start"
                                        enabled: root.selectedReceiverId.length > 0
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        Accessible.description: enabled ? ""
                                            : qsTr("Escolha um receptor na lista para transmitir.")
                                        ToolTip.visible: hovered && !enabled
                                        ToolTip.text: Accessible.description
                                        onClicked: {
                                            root.requestAction("cast.start", {
                                                    "receiverId": root.selectedReceiverId,
                                                    "consent": {
                                                        "granted": true,
                                                        "scope": root.castCaptureScope,
                                                        "audio": false
                                                    }
                                                },
                                                function(reply) {
                                                    root.notify(qsTr("Transmissão iniciada para %1").arg(root.selectedReceiverName))
                                                },
                                                function(err) { root.pushError(err) }
                                            )
                                        }
                                    }
                                    Button {
                                        text: qsTr("Parar transmissão")
                                        icon.name: "media-playback-stop"
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: root.requestAction("cast.stop", {},
                                            function(reply) { root.notify(qsTr("Transmissão parada")) },
                                            function(err) { root.pushError(err) }
                                        )
                                    }
                                    Button {
                                        text: qsTr("Status")
                                        icon.name: "view-refresh"
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: root.requestAction("cast.status", {},
                                            function(reply) { root.notify(qsTr("Status atualizado")) },
                                            function(err) { root.pushError(err) }
                                        )
                                    }
                                    Button {
                                        text: qsTr("Sessões ativas")
                                        icon.name: "network-server"
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: root.requestAction("cast.sessions", {},
                                            function(reply) { root.notify(qsTr("Sessões listadas")) },
                                            function(err) { root.pushError(err) }
                                        )
                                    }
                                    // Inset no fim do conteúdo: bottomPadding do ScrollView encolhia o viewport e deixava faixa morta.
                                    Item { Layout.fillWidth: true; Layout.preferredHeight: root.bottomSafeInset }
                                }
                            }

                            // Sistema
                            ScrollView {
                                id: systemScroll
                                clip: true
                                contentWidth: availableWidth
                                ColumnLayout {
                                    width: parent.width
                                    spacing: 16
                                    Label { text: qsTr("Sistema e recuperação"); color: root.textColor; font.pixelSize: root.scaledTextSize(30); font.bold: true; Layout.topMargin: 28; Layout.leftMargin: 28 }
                                    Label { text: root.deviceSummary(); color: root.mutedColor; Layout.leftMargin: 28 }
                                    Rectangle {
                                        visible: root.hasConflicts
                                        color: "#24180b"
                                        radius: 8
                                        border.color: root.amberColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 100
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 18
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Label { text: qsTr("Conflito de controle do sistema"); color: root._contrastTextColor("#24180b"); font.pixelSize: root.scaledTextSize(18); font.bold: true }
                                                Label { text: "E-DESKTOP-OWNER-CONFLICT"; color: root._contrastTextColor("#24180b"); font.pixelSize: root.scaledTextSize(12) }
                                            }
                                            Button { text: qsTr("Resolver conflito"); Layout.minimumHeight: 48; Accessible.name: text; onClicked: root.beginConflictResolution() }
                                        }
                                    }
                                    Label {
                                        text: qsTr("Diagnóstico")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(20)
                                        font.bold: true
                                        Layout.leftMargin: 28
                                        Layout.topMargin: 4
                                    }
                                    Repeater {
                                        id: doctorChecksRepeater
                                        model: root.desktopStatus.dashboard && root.desktopStatus.dashboard.doctor
                                            ? root.desktopStatus.dashboard.doctor.checks || [] : []
                                        delegate: Rectangle {
                                            id: doctorCheckCard
                                            required property var modelData
                                            property alias doctorActionControl: doctorActionButton
                                            color: root.surfaceColor
                                            radius: 7
                                            border.color: modelData.status === "fail" || modelData.status === "failed"
                                                ? root.redColor
                                                : modelData.status === "warn" || modelData.status === "degraded"
                                                    ? root.amberColor : root.borderColor
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 28
                                            Layout.rightMargin: 28
                                            implicitHeight: doctorCheckContent.implicitHeight + 24
                                            ColumnLayout {
                                                id: doctorCheckContent
                                                anchors.fill: parent
                                                anchors.margins: 12
                                                spacing: 6
                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    Label {
                                                        text: modelData.name || modelData.id || qsTr("check")
                                                        color: root.textColor
                                                        font.bold: true
                                                        Layout.fillWidth: true
                                                        elide: Text.ElideRight
                                                    }
                                                    Label {
                                                        text: modelData.status || qsTr("—")
                                                        color: modelData.status === "pass" || modelData.status === "ok"
                                                            ? root.greenColor
                                                            : modelData.status === "fail" || modelData.status === "failed"
                                                                ? root.redColor : root.amberColor
                                                    }
                                                }
                                                Label {
                                                    text: modelData.message || ""
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    visible: Boolean(modelData.what)
                                                    text: qsTr("Observado: %1").arg(modelData.what || "")
                                                    color: root.textColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    visible: Boolean(modelData.impact)
                                                    text: qsTr("Impacto: %1").arg(modelData.impact || "")
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    visible: Boolean(modelData.manualAction)
                                                    text: qsTr("Orientação: %1").arg(modelData.manualAction || "")
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Button {
                                                    id: doctorActionButton
                                                    visible: Boolean(modelData.action && modelData.action.label)
                                                    text: modelData.action && modelData.action.label
                                                        ? modelData.action.label : ""
                                                    enabled: visible && modelData.action.enabled === true
                                                    Layout.minimumHeight: 48
                                                    Accessible.name: text
                                                    Accessible.description: modelData.action && modelData.action.requiresConfirmation
                                                        ? qsTr("A próxima etapa exigirá confirmação") : ""
                                                    onClicked: root.openDoctorAction(modelData)
                                                }
                                            }
                                        }
                                    }
                                    Label {
                                        visible: !(root.desktopStatus.dashboard && root.desktopStatus.dashboard.doctor
                                            && root.desktopStatus.dashboard.doctor.checks
                                            && root.desktopStatus.dashboard.doctor.checks.length > 0)
                                        text: qsTr("Nenhum check do doctor foi publicado ainda. Atualize o status.")
                                        color: root.mutedColor
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        wrapMode: Text.WordWrap
                                    }
                                    Label {
                                        text: qsTr("Minecraft e Roblox")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(20)
                                        font.bold: true
                                        Layout.leftMargin: 28
                                        Layout.topMargin: 8
                                    }
                                    Label {
                                        text: qsTr("Lançamento e configuração ficam em Emulação, no seletor de plataforma.")
                                        color: root.mutedColor
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                    }
                                    Button {
                                        text: qsTr("Abrir em Emulação")
                                        Layout.leftMargin: 28
                                        Layout.minimumHeight: 48
                                        Accessible.name: text
                                        onClicked: {
                                            root.sectionIndex = root.sectionIndexOf("emulators")
                                            emulationPage.openServicePlatform("minecraft")
                                        }
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 8
                                        border.color: root.lsfgSystemData.state === "ready"
                                            ? root.greenColor
                                            : root.lsfgSystemData.state === "degraded"
                                            ? root.amberColor : root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 116
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 18
                                            spacing: 16
                                            ToolButton {
                                                enabled: false
                                                Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                                icon.name: "view-media-visualization"
                                                icon.color: root.lsfgSystemData.state === "ready"
                                                    ? root.greenColor : root.cyanColor
                                                icon.width: 30
                                                icon.height: 30
                                                background: Item {}
                                            }
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 3
                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    Label {
                                                        text: "LSFG-VK"
                                                        color: root.textColor
                                                        font.pixelSize: root.scaledTextSize(18)
                                                        font.bold: true
                                                    }
                                                    Label {
                                                        text: root.lsfgSystemData.statusLabel
                                                        color: root.lsfgSystemData.state === "ready"
                                                            ? root.greenColor : root.amberColor
                                                        font.bold: true
                                                    }
                                                }
                                                Label {
                                                    text: root.lsfgSystemData.detail
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Label {
                                                    text: root.lsfgSystemData.losslessScalingInstalled
                                                        ? qsTr("Lossless Scaling detectado na Steam")
                                                        : qsTr("Requer Lossless Scaling instalado pela Steam")
                                                    color: root.lsfgSystemData.losslessScalingInstalled
                                                        ? root.greenColor : root.amberColor
                                                    font.pixelSize: root.scaledTextSize(11)
                                                }
                                            }
                                            Button {
                                                visible: root.lsfgSystemData.state !== "ready"
                                                    && !root.lsfgSystemData.losslessScalingInstalled
                                                text: qsTr("Abrir biblioteca")
                                                Layout.minimumHeight: 48
                                                Accessible.name: qsTr("Abrir biblioteca Steam para Lossless Scaling")
                                                onClicked: root.requestAction("steam.open", {
                                                    "target": "library"
                                                }, function() {
                                                    root.notify(qsTr("Biblioteca Steam aberta"), false)
                                                })
                                            }
                                            Button {
                                                visible: root.lsfgSystemData.state !== "ready"
                                                    && root.lsfgSystemData.losslessScalingInstalled
                                                text: root.lsfgSystemData.state === "degraded"
                                                    ? qsTr("Reparar LSFG-VK") : qsTr("Preparar LSFG-VK")
                                                enabled: root.lsfgSystemData.installable
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                                onClicked: root.beginLsfgInstall()
                                            }
                                            Button {
                                                visible: root.lsfgSystemData.state === "ready"
                                                text: qsTr("Verificado · %1").arg(
                                                    root.lsfgSystemData.version || "1.0.0"
                                                )
                                                enabled: false
                                                Layout.minimumHeight: 48
                                                Accessible.name: text
                                            }
                                            Button {
                                                visible: root.lsfgLastOperationId.length > 0
                                                    || Boolean(root.lsfgSystemData.lastOperationId)
                                                text: qsTr("Desfazer")
                                                Layout.minimumHeight: 48
                                                Accessible.name: qsTr("Desfazer última instalação LSFG-VK")
                                                onClicked: root.requestAction("lsfg.rollback", {
                                                    "operationId": root.lsfgLastOperationId.length > 0
                                                        ? root.lsfgLastOperationId
                                                        : String(root.lsfgSystemData.lastOperationId)
                                                }, function(response) {
                                                    root.lsfgLastOperationId = ""
                                                    root.refreshStatus(response.message || qsTr("LSFG-VK restaurado"))
                                                })
                                            }
                                        }
                                    }
                                    Label { text: qsTr("Consumo de memória"); color: root.textColor; font.pixelSize: root.scaledTextSize(20); font.bold: true; Layout.leftMargin: 28; Layout.topMargin: 8 }
                                    Rectangle {
                                        visible: root.resourcesData && !root.resourcesData.complete
                                        color: "#24180b"
                                        radius: 8
                                        border.color: root.amberColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 58
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 14
                                            ToolButton {
                                                enabled: false
                                                Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                                icon.name: "dialog-warning"
                                                icon.color: root.amberColor
                                                background: Item {}
                                            }
                                            Label {
                                                text: qsTr("Leitura parcial do sistema: o consumo pode estar incompleto.")
                                                color: root._contrastTextColor("#24180b")
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    Repeater {
                                        model: root.resourcesData ? (root.resourcesData.classes || []) : []
                                        delegate: Rectangle {
                                            required property var modelData
                                            color: root.surfaceColor
                                            radius: 7
                                            border.color: root.borderColor
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 28
                                            Layout.rightMargin: 28
                                            Layout.minimumHeight: 58
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.margins: 14
                                                spacing: 12
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 2
                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        Label { text: modelData.displayName; color: root.textColor; font.bold: true }
                                                        Label {
                                                            text: modelData.processCount === 0
                                                                ? qsTr("nenhum processo")
                                                                : qsTr("%1 processo(s)").arg(modelData.processCount)
                                                            color: root.mutedColor
                                                            font.pixelSize: root.scaledTextSize(12)
                                                        }
                                                    }
                                                    Label {
                                                        text: root.resourceClassDetail(modelData)
                                                        color: root.mutedColor
                                                        font.pixelSize: root.scaledTextSize(12)
                                                        wrapMode: Text.WordWrap
                                                        Layout.fillWidth: true
                                                    }
                                                }
                                                Label {
                                                    text: root.formatBytes(modelData.pssBytes)
                                                    color: modelData.pssBytes > 0 ? root.textColor : root.mutedColor
                                                    font.pixelSize: root.scaledTextSize(16)
                                                    font.bold: modelData.pssBytes > 0
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 7
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 58
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 14
                                            spacing: 12
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 2
                                                Label {
                                                    text: qsTr("Consumo atribuído")
                                                    color: root.textColor
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: qsTr("%1 processo(s) atribuído(s)").arg(
                                                        root.resourcesData
                                                            ? Number(root.resourcesData.totals.attributed.processCount) : 0)
                                                    color: root.mutedColor
                                                    font.pixelSize: root.scaledTextSize(12)
                                                }
                                            }
                                            Label {
                                                text: root.formatBytes(root.resourcesData
                                                    ? root.resourcesData.totals.attributed.pssBytes : 0)
                                                color: root.textColor
                                                font.pixelSize: root.scaledTextSize(16)
                                                font.bold: true
                                            }
                                        }
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 7
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: 58
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.margins: 14
                                            spacing: 12
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 2
                                                Label {
                                                    text: qsTr("Não atribuível")
                                                    color: root.textColor
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: qsTr("%1 processo(s) não atribuído(s)").arg(
                                                        root.resourcesData
                                                            ? Number(root.resourcesData.totals.unattributable.processCount) : 0)
                                                    color: root.mutedColor
                                                    font.pixelSize: root.scaledTextSize(12)
                                                }
                                            }
                                            Label {
                                                text: root.formatBytes(root.resourcesData
                                                    ? root.resourcesData.totals.unattributable.pssBytes : 0)
                                                color: root.textColor
                                                font.pixelSize: root.scaledTextSize(16)
                                                font.bold: true
                                            }
                                        }
                                    }
                                    // Diagnóstico movido para o primeiro fold (acima de memória).
                                    Label {
                                        visible: false
                                        text: qsTr("Diagnóstico")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(20)
                                        font.bold: true
                                        Layout.leftMargin: 28
                                    }
                                    Repeater {
                                        model: []
                                        delegate: Rectangle {
                                            required property var modelData
                                            color: root.surfaceColor
                                            radius: 7
                                            border.color: root.borderColor
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 28
                                            Layout.rightMargin: 28
                                            Layout.minimumHeight: 58
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.margins: 14
                                                ToolButton {
                                                    enabled: false
                                                    Accessible.ignored: true  // ícone decorativo: o texto vizinho nomeia
                                                    icon.name: modelData.status === "pass" ? "dialog-ok-apply" : modelData.status === "warn" ? "dialog-warning" : "dialog-error"
                                                    icon.color: modelData.status === "pass" ? root.greenColor : modelData.status === "warn" ? root.amberColor : root.redColor
                                                    background: Item {}
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    Label { text: modelData.name; color: root.textColor; font.bold: true }
                                                    Label { text: modelData.message; color: root.mutedColor; font.pixelSize: root.scaledTextSize(12); elide: Text.ElideMiddle; Layout.fillWidth: true }
                                                }
                                            }
                                        }
                                    }
                                    Label {
                                        text: qsTr("Operações recentes")
                                        color: root.textColor
                                        font.pixelSize: root.scaledTextSize(20)
                                        font.bold: true
                                        Layout.leftMargin: 28
                                    }
                                    Repeater {
                                        model: root.desktopStatus.dashboard
                                            && root.desktopStatus.dashboard.diagnostics
                                            && root.desktopStatus.dashboard.diagnostics.operations
                                            ? root.desktopStatus.dashboard.diagnostics.operations.items || [] : []
                                        delegate: Rectangle {
                                            required property var modelData
                                            color: root.surfaceColor
                                            radius: 7
                                            border.color: root.borderColor
                                            Layout.fillWidth: true
                                            Layout.leftMargin: 28
                                            Layout.rightMargin: 28
                                            Layout.minimumHeight: operationColumn.implicitHeight + 24
                                            ColumnLayout {
                                                id: operationColumn
                                                anchors.fill: parent
                                                anchors.margins: 12
                                                Label {
                                                    text: qsTr("%1 • %2")
                                                        .arg(modelData.operation)
                                                        .arg(modelData.state)
                                                    color: root.textColor
                                                    font.bold: true
                                                }
                                                Label {
                                                    text: qsTr("%1 • %2 • rollback %3")
                                                        .arg(modelData.timestamp || qsTr("sem horário"))
                                                        .arg(modelData.target || qsTr("alvo sanitizado"))
                                                        .arg(modelData.rollbackAvailable
                                                            ? qsTr("disponível") : qsTr("indisponível"))
                                                    color: root.mutedColor
                                                    wrapMode: Text.WordWrap
                                                    Layout.fillWidth: true
                                                }
                                                Button {
                                                    visible: modelData.rollback
                                                        ? modelData.rollback.available
                                                        : modelData.rollbackAvailable
                                                    text: qsTr("Desfazer")
                                                    Layout.minimumHeight: 48
                                                    Accessible.name: qsTr("Desfazer %1").arg(modelData.operation)
                                                    onClicked: root.requestAction("operations.rollback.plan",
                                                        {"operationId": modelData.operationId},
                                                        function(response) {
                                                            root.operationRollbackPlan = response.plan
                                                            operationRollbackDialog.open()
                                                        }
                                                    )
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        color: root.surfaceColor
                                        radius: 7
                                        border.color: root.borderColor
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Layout.minimumHeight: sessionDiagnosticsColumn.implicitHeight + 24
                                        ColumnLayout {
                                            id: sessionDiagnosticsColumn
                                            anchors.fill: parent
                                            anchors.margins: 12
                                            Label { text: qsTr("Sessão e recovery"); color: root.textColor; font.bold: true }
                                            Label {
                                                text: root.desktopStatus.dashboard
                                                    && root.desktopStatus.dashboard.diagnostics
                                                    && root.desktopStatus.dashboard.diagnostics.sessionRecovery
                                                    ? root.desktopStatus.dashboard.diagnostics.sessionRecovery.reason
                                                    : qsTr("Contrato de recovery não publicado.")
                                                color: root.mutedColor
                                                wrapMode: Text.WordWrap
                                                Layout.fillWidth: true
                                            }
                                        }
                                    }
                                    RowLayout {
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Button {
                                            text: qsTr("Exportar estado")
                                            icon.name: "document-export"
                                            Accessible.name: text
                                            Layout.minimumHeight: 48
                                            onClicked: root.beginDiagnosticsExport("state")
                                        }
                                        Button {
                                            text: qsTr("Pacote de suporte")
                                            icon.name: "tools-report-bug"
                                            Accessible.name: text
                                            Layout.minimumHeight: 48
                                            onClicked: root.beginDiagnosticsExport("support")
                                        }
                                        Button {
                                            text: qsTr("Importar tema ES-DE")
                                            icon.name: "document-import"
                                            Accessible.name: text
                                            Layout.minimumHeight: 48
                                            onClicked: esdeImportDialog.open()
                                        }
                                        Button {
                                            text: qsTr("Saúde administrativa")
                                            icon.name: "security-high"
                                            Accessible.name: text
                                            Layout.minimumHeight: 48
                                            onClicked: root.requestAction("admin.health", {}, function(response) {
                                                root.notify(response.detail || response.state, false)
                                            })
                                        }
                                    }
                                    RowLayout {
                                        Layout.leftMargin: 28
                                        Layout.rightMargin: 28
                                        Button {
                                            text: qsTr("Executar verificação")
                                            icon.name: "view-refresh"
                                            Layout.minimumHeight: 48
                                            Accessible.name: text
                                            onClicked: root.refreshStatus(qsTr("Diagnóstico atualizado"))
                                        }
                                        Button {
                                            text: qsTr("Abrir teclado virtual")
                                            icon.name: "input-keyboard-virtual"
                                            Layout.minimumHeight: 48
                                            Accessible.name: text
                                            onClicked: root.openKeyboard()
                                        }
                                        Button {
                                            visible: Boolean(root.desktopStatus.recoveryRequired)
                                            text: qsTr("Restaurar estado seguro")
                                            icon.name: "security-medium"
                                            Layout.minimumHeight: 48
                                            Accessible.name: text
                                            onClicked: recoveryDialog.open()
                                        }
                                    }
                                    // Inset no fim do conteúdo: bottomPadding do ScrollView encolhia o viewport e deixava faixa morta.
                                    Item { Layout.fillWidth: true; Layout.preferredHeight: root.bottomSafeInset }
                                }
                            }
                            // Temas abre na autoria visual. O editor de aparência
                            // compartilha a instância do painel para preservar seus rascunhos.
                            ColumnLayout {
                                spacing: 0

                                TabBar {
                                    id: themeTabs
                                    objectName: "themeTabs"
                                    Layout.fillWidth: true
                                    TabButton {
                                        objectName: "themeStudioTab"
                                        text: qsTr("Studio de temas")
                                        Accessible.name: text
                                        implicitHeight: 48
                                    }
                                    TabButton {
                                        objectName: "themeCatalogTab"
                                        text: qsTr("Obter temas")
                                        Accessible.name: text
                                        implicitHeight: 48
                                    }
                                    TabButton {
                                        objectName: "themeEditorTab"
                                        text: qsTr("Editar aparência")
                                        Accessible.name: text
                                        implicitHeight: 48
                                    }
                                }

                                StackLayout {
                                    Layout.fillWidth: true
                                    Layout.fillHeight: true
                                    currentIndex: themeTabs.currentIndex === 1 ? 0 : 1

                                    ScrollView {
                                        id: themeCatalogScroll
                                        clip: true
                                        contentWidth: availableWidth
                                        bottomPadding: root.bottomSafeInset
                                        ThemeCatalogPanel {
                                            id: themeCatalogPanel
                                            objectName: "themeCatalogPanel"
                                            width: Math.min(themeCatalogScroll.availableWidth,
                                                            root.contentMaxWidth)
                                            height: Math.max(themeCatalogScroll.availableHeight,
                                                             implicitHeight)
                                            anchors.horizontalCenter: parent.horizontalCenter
                                            backgroundColor: root.backgroundColor
                                            surfaceColor: root.surfaceColor
                                            raisedColor: root.raisedColor
                                            borderColor: root.borderColor
                                            textColor: root.textColor
                                            mutedColor: root.mutedColor
                                            cyanColor: root.cyanColor
                                            cyanDarkColor: root.cyanDarkColor
                                            greenColor: root.greenColor
                                            amberColor: root.amberColor
                                            redColor: root.redColor
                                            visualScale: root.visualScale
                                            compactLayout: root.compactLayout
                                            contractsReady: root.uiContracts
                                                && root.uiContracts.byId
                                                && root.uiContracts.byId["theme.catalog.list"] !== undefined
                                            requestAction: root.requestAction
                                            onNotified: function(message, isError) {
                                                root.notify(message, isError)
                                            }
                                        }
                                    }

                            ScrollView {
                                id: themeEditorScroll
                                clip: true
                                contentWidth: availableWidth
                                bottomPadding: root.bottomSafeInset
                                ThemeEditorPanel {
                                    id: themeEditorPanel
                                    objectName: "themeEditorPanel"
                                    studioWorkspace: themeTabs.currentIndex === 0
                                        && root.sectionIndex === root.sectionIndexOf("themes")
                                    studioWorkspaceReady: root.backendAction("studio.scene.list") !== null
                                    width: Math.min(themeEditorScroll.availableWidth, root.contentMaxWidth)
                                    // Preenche a viewport do shell; o painel tem
                                    // ScrollViews internos para lista e tokens.
                                    height: Math.max(themeEditorScroll.availableHeight, implicitHeight)
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    backgroundColor: root.backgroundColor
                                    surfaceColor: root.surfaceColor
                                    raisedColor: root.raisedColor
                                    borderColor: root.borderColor
                                    textColor: root.textColor
                                    mutedColor: root.mutedColor
                                    cyanColor: root.cyanColor
                                    cyanDarkColor: root.cyanDarkColor
                                    greenColor: root.greenColor
                                    amberColor: root.amberColor
                                    redColor: root.redColor
                                    visualScale: root.visualScale
                                    reducedMotion: root.reducedMotion
                                    compactLayout: root.compactLayout
                                    requestAction: root.requestAction
                                    request: root.request
                                    localPath: root.localPath
                                    activeThemeId: root.desktopStatus.dashboard
                                        && root.desktopStatus.dashboard.theme
                                        && root.desktopStatus.dashboard.theme.activeId
                                        ? String(root.desktopStatus.dashboard.theme.activeId)
                                        : (root._themeBridge.themeId || "")
                                    // O backend ja calculava activeName e nada
                                    // o consumia: o nome parava no adapter e a
                                    // tela so via o ID. Este binding fecha o
                                    // elo bridge -> apresentacao.
                                    activeThemeName: root.desktopStatus.dashboard
                                        && root.desktopStatus.dashboard.theme
                                        && root.desktopStatus.dashboard.theme.activeKnown
                                        ? String(root.desktopStatus.dashboard.theme.activeName || "")
                                        : ""
                                    onApplied: root.refreshStatus(qsTr("Tema aplicado"))
                                    onExported: root.notify(qsTr("Tema exportado"), false)
                                }
                            }
                                }
                            }
                            // Biblioteca editorial: usa somente os read models já
                            // publicados. O botão Jogar resolve o contrato seguro
                            // `steam.game.launch`; emulação sem contrato permanece
                            // explicitamente indisponível no dossiê.
                            EditorialLibrary {
                                id: editorialLibraryPage
                                steamGames: root.steamGameplayData.games || []
                                emulation: root.emulationData
                                playtime: root.playtimeData
                                collections: root.collectionData
                                steamGameplay: root.steamGameplayData
                                sync: root.desktopStatus.dashboard && root.desktopStatus.dashboard.sync
                                    ? root.desktopStatus.dashboard.sync : ({})
                                effectStacks: root._themeBridge.effectStacks
                                mediaRecipes: root._themeBridge.mediaRecipes
                                backgroundColor: root.backgroundColor
                                surfaceColor: root.surfaceColor
                                raisedColor: root.raisedColor
                                borderColor: root.borderColor
                                textColor: root.textColor
                                mutedColor: root.mutedColor
                                cyanColor: root.cyanColor
                                cyanDarkColor: root.cyanDarkColor
                                greenColor: root.greenColor
                                amberColor: root.amberColor
                                redColor: root.redColor
                                reducedMotion: root.reducedMotion
                                highContrast: root.highContrast
                                visualScale: root.visualScale
                                themeMinimumTarget: root._themeBridge.minimumTarget
                                themeFocusedScale: root._themeBridge.focusedScale
                                themePeripheralOpacity: root._themeBridge.peripheralOpacity
                                typography: root._themeBridge.typographyRoles
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                onLaunchSteamRequested: function(gameId) {
                                    root.requestAction("steam.game.launch", {"gameId": gameId}, function() {
                                        root.notify(qsTr("%1 foi iniciado").arg(editorialLibraryPage.selectedGame.name), false)
                                        root.refreshStatus("")
                                    })
                                }
                                onOpenSteamConfigurationRequested: function(gameId) {
                                    const gameIndex = root.steamGameplayData.games.findIndex(function(game) {
                                        return String(game.id) === gameId
                                    })
                                    root.steamArea = "performance"
                                    root.sectionIndex = root.sectionIndexOf("steam")
                                    if (gameIndex >= 0)
                                        steamGameplayPage.gameIndex = gameIndex
                                }
                                onActionRequested: function(action) {
                                    root.performEmulationAction(action)
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                id: handheldFooter
                color: "#080d13"
                border.color: root.borderColor
                Layout.fillWidth: true
                Layout.preferredHeight: root.compactLayout ? 44 : 54
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: root.compactLayout ? 12 : 20
                    anchors.rightMargin: root.compactLayout ? 12 : 20
                    spacing: root.compactLayout ? 12 : 24
                    Label { text: qsTr("STEAM  MENU"); color: root._contrastTextColor("#080d13"); font.bold: true }
                    Item { Layout.fillWidth: true }
                    Label { visible: !root.compactLayout; text: qsTr("D-PAD  NAVEGAR"); color: root._contrastTextColor("#080d13") }
                    Label { text: qsTr("A  SELECIONAR"); color: root._contrastTextColor("#080d13") }
                    Label { visible: !root.compactLayout; text: qsTr("X  AÇÃO DE CONTEXTO"); color: root._contrastTextColor("#080d13") }
                    Label { text: qsTr("B  VOLTAR"); color: root._contrastTextColor("#080d13") }
                }
            }
        }
    }

    Rectangle {
        visible: root.lastRequest.length > 0
        z: 1000
        width: Math.min(520, root.width - 40)
        height: feedbackLabel.implicitHeight + 28
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 20
        anchors.bottomMargin: root.compactLayout ? 54 : 68
        color: root.lastRequestIsError ? "#35171b" : "#102b20"
        radius: 8
        border.color: root.lastRequestIsError ? root.redColor : root.greenColor
        Label {
            id: feedbackLabel
            anchors.fill: parent
            anchors.margins: 14
            text: root.lastRequest
            color: root._contrastTextColor(
                root.lastRequestIsError ? "#35171b" : "#102b20")
            wrapMode: Text.WordWrap
            Accessible.name: text
        }
    }
}
