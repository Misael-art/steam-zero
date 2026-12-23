// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../../src/steamzero/ui/qml/launcher"

Window {
    id: root
    visible: true
    width: 820
    height: 640
    property var calls: []
    property var pendingPreparation: null
    property var observedLocal: null
    property bool rejectPreparationPoll: false
    property bool providerOpeningInterrupted: false
    property bool sharedSaveUnavailable: false
    property bool bedrockWorldUnavailable: false
    property bool bedrockWorldHistoryUnavailable: false
    property bool bedrockServerUnavailable: false
    property string bedrockResumeKind: "server"
    property bool javaSignInRequired: false
    property bool javaWorldUnavailable: false
    property bool delayJavaProfileRead: false
    property var delayedJavaProfileReads: []
    property string bedrockSavedGamertag: ""
    property var bedrockProfileName: "Jogador Bedrock"
    readonly property var target: ({"instance": "Vanilla", "kind": "world", "value": "Meu Mundo"})
    readonly property var instance: ({"instance": "Vanilla", "kind": "instance", "value": ""})
    readonly property var player: ({"id": "profile-1", "playerName": "Jogador1", "accountState": "remembered"})
    readonly property var bedrock: ({"id": "profile-2", "accountState": "provider", "bedrockDownloaded": true,
        "avatarSupported": true, "avatarEnabled": false, "avatarRevision": "bedrock-observation",
        "bedrockClientVersion": "1.26.60.8", "bedrockServerVersion": "1.26.66.1", "bedrockCompatible": true,
        "bedrockRecentWorld": {"id": "Ab+c==", "name": "Meu mundo"},
        "bedrockResumeKind": root.bedrockResumeKind,
        "bedrockWorlds": [{"id": "Ab+c==", "name": "Meu mundo", "favorite": false, "available": true}],
        "bedrockRecent": "play.example.org:19132", "bedrockServers": ["play.example.org:19132"]})
    readonly property string controllerId: "00112233445566778899aabb"
    readonly property var localIdle: ({"state": "idle", "players": [], "maxPlayers": 4,
        "eulaUrl": "https://www.minecraft.net/en-us/eula", "eulaAccepted": false,
        "privacyUrl": "https://www.microsoft.com/en-us/privacy/privacystatement"})
    readonly property var profileView: Object.assign({}, player, {"destinations": [target, instance], "favorites": [],
        "localInstances": [{"instance": "Vanilla", "version": "26.3"}],
        "sharedRecent": {"instance": "Fabric", "version": "26.3"},
        "recent": null, "controls": {"mode": "auto", "deviceId": null},
        "inputDevices": {"gamepadIsolation": true, "gamepads": [{"id": controllerId, "name": "Controle 1"}]}})

    function findItem(item, name) {
        if (item.objectName === name)
            return item
        for (const child of item.children) {
            const match = findItem(child, name)
            if (match)
                return match
        }
        return null
    }

    LauncherMinecraft {
        id: dialog
        anchors.centerIn: parent
        width: 700
        height: 560
        request: function(method, route, payload, callback) {
            root.calls.push({"method": method, "route": route, "payload": payload})
            if (method === "POST") {
                if (root.javaWorldUnavailable && payload.action === "favorite" && payload.enabled) {
                    callback(409, '{"error":"Destino indisponível neste perfil."}')
                    return
                }
                if (root.javaSignInRequired && (payload.action === "play" || payload.action === "resume")) {
                    callback(409, '{"error":"Entre na conta deste perfil no Prism."}')
                    return
                }
                if (payload.action === "prepare-profile" && root.rejectPreparationPoll) {
                    callback(0, "")
                    return
                }
                if (payload.action === "local-start" && payload.resumeVersion && root.sharedSaveUnavailable) {
                    callback(409, '{"error":"Mundo compartilhado salvo indisponível."}')
                    return
                }
                if (payload.action === "resume-bedrock-world" && root.bedrockWorldUnavailable) {
                    callback(409, '{"error":"Mundo indisponível neste perfil Bedrock."}')
                    return
                }
                if (payload.action === "bedrock-server" && root.bedrockServerUnavailable) {
                    callback(409, '{"error":"Servidor indisponível neste perfil."}')
                    return
                }
                if (payload.action === "resume-bedrock-world" && root.bedrockWorldHistoryUnavailable) {
                    callback(200, '{"status":"requested","message":"Pedido enviado ao cliente. A solicitação não foi registrada."}')
                    return
                }
                if (payload.action === "bedrock-gamertag")
                    root.bedrockSavedGamertag = payload.gamertag
                const answer = payload.action === "controls"
                    ? {"status": "saved", "profile": Object.assign({}, root.profileView, {"controls": payload.controls})}
                    : payload.action === "local-start" || payload.action === "local-recover-display"
                    ? Object.assign({}, root.localIdle, {
                        "state": "starting", "eulaAccepted": true,
                        "sessionId": payload.bedrockArchive ? "requested-session" : ""
                    })
                    : payload.action === "local-focus"
                    ? {"accepted": false, "sessionId": payload.sessionId}
                    : payload.action === "local-cancel-join"
                    ? Object.assign({}, dialog.local, {"guestJoinCancelling": true})
                    : payload.action === "local-reconnect"
                    ? Object.assign({}, dialog.local, {
                        "players": [{"profileId": payload.profileId, "name": "Jogador1", "connection": "connecting"}]
                    })
                    : payload.action === "bedrock-server"
                    ? {"status": "requested", "message": "Pedido enviado."}
                    : payload.action === "bedrock-world-favorite"
                    ? {"status": "saved", "profile": Object.assign({}, root.bedrock, {"bedrockWorlds": [
                        Object.assign({}, root.bedrock.bedrockWorlds[0], {"favorite": payload.enabled})]})}
                    : payload.action === "bedrock-gamertag"
                    ? {"status": "saved", "profile": Object.assign({}, root.bedrock,
                        {"bedrockGamertag": payload.gamertag})}
                    : payload.action === "avatar"
                    ? {"status": "saved", "profile": Object.assign({}, dialog.profile,
                        {"avatarEnabled": payload.enabled})}
                    : payload.action === "favorite"
                    ? {"status": "saved", "profile": Object.assign({}, root.profileView,
                                                                    {"favorites": [root.target]})}
                    : payload.action === "play"
                    ? {"status": "requested", "recent": null, "profile": root.player}
                    : payload.action === "create"
                    ? {"status": "preparing", "jobId": "install-client",
                       "progress": {"current": 1, "total": 4, "unit": "bytes"}}
                    : payload.action === "prepare-profile"
                    ? root.providerOpeningInterrupted
                        ? payload.retryOpening ? {"status": "requested"}
                            : {"status": "preparing", "progress": {"stage": "opening-interrupted"},
                               "message": "O provedor não abriu."}
                        : {"status": "preparation-failed", "message": "Tente novamente."}
                    : {"status": "requested", "profile": root.javaSignInRequired
                        ? Object.assign({}, root.player, {"accountState": "sign-in"}) : root.player}
                callback(200, JSON.stringify(answer))
            } else if (route === "/minecraft") {
                callback(200, JSON.stringify({"preferredProfile": {"componentId": "minecraft-java", "profileId": "profile-1"},
                    "pendingProfilePreparation": root.pendingPreparation,
                    "editions": [
                    {"id": "minecraft-java", "label": "Java", "available": true,
                     "preferredProfileId": "profile-1",
                     "profiles": [{"id": "other-java", "playerName": "Outro jogador"}, root.player]},
                    {"id": "minecraft-bedrock", "label": "Bedrock", "available": true,
                     "profiles": [Object.assign({}, root.bedrock, {"playerName": "Nome anterior"})]}
                ]}))
            } else if (route === "/minecraft/local") {
                callback(200, JSON.stringify(root.observedLocal || root.localIdle))
            } else {
                const isBedrock = route.includes("minecraft-bedrock")
                if (!isBedrock && root.delayJavaProfileRead) {
                    root.delayedJavaProfileReads.push(callback)
                    return
                }
                const profile = isBedrock ? Object.assign({}, root.bedrock, {
                    "bedrockGamertag": root.bedrockSavedGamertag,
                    "playerName": root.bedrockProfileName
                }) : route.includes("profileId=other-java") ? Object.assign({}, root.profileView, {
                    "id": "other-java", "playerName": "Outro jogador"
                }) : root.javaSignInRequired
                    ? Object.assign({}, root.profileView, {"accountState": "sign-in"}) : root.profileView
                if (isBedrock && root.bedrockWorldUnavailable) {
                    callback(200, JSON.stringify(Object.assign({}, profile, {
                        "bedrockRecentWorld": {"id": "outro", "name": "Outro mundo"},
                        "bedrockWorlds": [Object.assign({}, root.bedrock.bedrockWorlds[0], {
                            "favorite": true, "available": false
                        })]
                    })))
                    return
                }
                if (!isBedrock && root.javaWorldUnavailable) {
                    callback(200, JSON.stringify(Object.assign({}, profile, {
                        "destinations": [root.instance], "recent": root.instance
                    })))
                    return
                }
                callback(200, JSON.stringify(root.sharedSaveUnavailable
                    ? Object.assign({}, profile, {"sharedRecent": null}) : profile))
            }
        }
    }

    Component.onCompleted: dialog.open()

    Timer {
        interval: 160
        running: true
        onTriggered: {
            if (!dialog.canPlay || dialog.selected?.id !== "profile-1" || dialog.destinations.length !== 2) {
                Qt.exit(1)
                return
            }
            const callsBeforeUnavailableWorld = root.calls.slice()
            root.javaWorldUnavailable = true
            dialog.perform("favorite", root.target, true)
            if (dialog.selected?.id !== "profile-1" || dialog.destinations.length !== 1
                    || dialog.destinations[0]?.kind !== "instance" || dialog.profile.recent?.kind !== "instance"
                    || dialog.message !== "Destino indisponível neste perfil.") {
                Qt.exit(67)
                return
            }
            root.javaWorldUnavailable = false
            dialog.loadProfile()
            root.calls = callsBeforeUnavailableWorld
            dialog.perform("favorite", root.target, true)
            if (dialog.profile.favorites.length !== 1 || dialog.destinations.length !== 2) {
                Qt.exit(2)
                return
            }
            dialog.perform("play", root.target)
            if (dialog.profile.recent !== null) {
                Qt.exit(3)
                return
            }
            dialog.perform("resume")
            root.javaSignInRequired = true
            dialog.perform("resume")
            const openAccount = root.findItem(dialog.contentItem, "minecraft-open-profile")
            if (dialog.canPlay || dialog.selected?.id !== "profile-1"
                    || openAccount?.text !== "Entrar no Prism" || !openAccount.enabled
                    || dialog.message !== "Entre na conta deste perfil no Prism.") {
                Qt.exit(56)
                return
            }
            openAccount.clicked()
            if (!dialog.opened || dialog.recoveryProfileId !== "profile-1" || dialog.canPlay
                    || root.calls.filter(call => call.method === "POST").pop()?.payload.profileId !== "profile-1") {
                Qt.exit(57)
                return
            }
            root.delayJavaProfileRead = true
            dialog.refreshRecoveryProfile()
            root.delayJavaProfileRead = false
            dialog.loadProfile()
            root.delayJavaProfileRead = true
            dialog.refreshRecoveryProfile()
            if (root.delayedJavaProfileReads.length !== 2) {
                Qt.exit(68)
                return
            }
            root.delayedJavaProfileReads[0](200, JSON.stringify(root.profileView))
            dialog.refreshRecoveryProfile()
            if (dialog.canPlay || dialog.recoveryProfileId !== "profile-1"
                    || root.delayedJavaProfileReads.length !== 2) {
                Qt.exit(69)
                return
            }
            root.delayJavaProfileRead = false
            root.javaSignInRequired = false
            root.delayedJavaProfileReads[1](200, JSON.stringify(Object.assign({}, root.profileView,
                {"recent": root.target})))
            if (!dialog.canPlay || dialog.selected?.id !== "profile-1" || dialog.recoveryProfileId
                    || dialog.profile.recent?.value !== root.target.value
                    || dialog.message !== "Perfil pronto para jogar.") {
                Qt.exit(58)
                return
            }
            const mode = root.findItem(dialog.contentItem, "minecraft-input-mode")
            const pad = root.findItem(dialog.contentItem, "minecraft-input-gamepad")
            if (!mode || !pad || pad.count !== 2) {
                Qt.exit(4)
                return
            }
            mode.currentIndex = 1
            pad.currentIndex = 0
            const saveInput = root.findItem(dialog.contentItem, "minecraft-save-input")
            if (!saveInput?.enabled || pad.currentText !== "Detectar automaticamente") {
                Qt.exit(66)
                return
            }
            saveInput.clicked()
            pad.currentIndex = 1
            dialog.saveControls()
            dialog.refreshLocal()
            const open = root.findItem(dialog.contentItem, "minecraft-local-open")
            const consent = root.findItem(dialog.contentItem, "minecraft-local-eula")
            const eula = root.findItem(dialog.contentItem, "minecraft-local-eula-link")
            const privacy = root.findItem(dialog.contentItem, "minecraft-local-privacy-link")
            if (!open || !consent?.visible || consent.checked || open.enabled || !eula?.visible || !privacy?.visible) {
                Qt.exit(6)
                return
            }
            consent.checked = true
            if (!open.enabled) {
                Qt.exit(7)
                return
            }
            dialog.localAction("local-start")
            if (consent.visible || eula.visible || privacy.visible) {
                Qt.exit(125)
                return
            }
            const status = root.findItem(dialog.contentItem, "minecraft-local-status")
            for (const [stage, text] of [
                ["server-package", "Verificando os arquivos do servidor…"],
                ["client-preparation", "Preparando os arquivos e controles do Minecraft…"],
                ["copying-world", "Copiando o mundo original…"],
                ["java-runtime", "Preparando o Java…"],
                ["loading-world", "Carregando o mundo…"]
            ]) {
                dialog.setLocalView(Object.assign({}, dialog.local, {preparation: stage}))
                if (status?.text !== text) {
                    Qt.exit(15)
                    return
                }
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                preparation: "client-preparation", preparationProgress: {"current": 3, "total": 8}
            }))
            if (status?.text !== "Baixando um pacote de controle… 37%") {
                Qt.exit(52)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                preparation: "server-package", preparationProgress: {"current": 4, "total": 8}
            }))
            if (status?.text !== "Baixando o servidor Java… 50%") {
                Qt.exit(51)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                preparation: "java-runtime", preparationProgress: {"current": 2, "total": 8}
            }))
            if (status?.text !== "Baixando o Java… 25%") {
                Qt.exit(27)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                preparationProgress: {"current": 8, "total": 8}
            }))
            if (status?.text !== "Verificando o Java…") {
                Qt.exit(28)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {preparation: "split-display"}))
            if (status?.text !== "Preparando a janela de tela dividida…") {
                Qt.exit(38)
                return
            }
            const outgoing = root.calls.filter(call => call.method === "POST").map(call => call.payload)
            const javaOk = dialog.local.state === "starting" && outgoing.length === 8
                    && outgoing[0].enabled && outgoing[1].destination.value === "Meu Mundo"
                    && outgoing[2].action === "resume" && outgoing[3].action === "resume"
                    && outgoing[4].action === "open"
                    && outgoing[5].controls.deviceId === null && outgoing[5].controls.mode === "gamepad"
                    && outgoing[6].controls.deviceId === root.controllerId
                    && outgoing[6].controls.mode === "gamepad"
                    && outgoing[7].instance === "Vanilla" && outgoing[7].acceptLicense === true
                    && outgoing[7].splitScreen === true
                    && outgoing.every(row => row.profileId === "profile-1")
            if (!javaOk) {
                Qt.exit(5)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {"state": "stopped", "eulaAccepted": true}))
            const source = root.findItem(dialog.contentItem, "minecraft-local-source-world")
            if (!source?.visible || source.count !== 2) {
                Qt.exit(32)
                return
            }
            source.currentIndex = 1
            if (open.text !== "Abrir cópia compartilhada") {
                Qt.exit(33)
                return
            }
            open.clicked()
            const copyPosts = root.calls.filter(call => call.method === "POST")
            if (copyPosts[copyPosts.length - 1]?.payload?.sourceWorld !== "Meu Mundo") {
                Qt.exit(34)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {"state": "stopped", "eulaAccepted": true}))
            const javaBeforeCopy = dialog.profile
            dialog.profile = Object.assign({}, javaBeforeCopy, {
                "sharedCopies": [
                    {"instance": "Vanilla", "sourceWorld": "SemOriginal", "name": "Sem original"},
                    {"instance": "Vanilla", "sourceWorld": "Meu Mundo", "name": "Meu Mundo"},
                    {"instance": "Fabric", "sourceWorld": "Outra", "name": "Outra instância"}
                ]
            })
            source.currentIndex = 1
            if (source.count !== 3 || source.currentText !== "Retomar cópia de Sem original") {
                Qt.exit(126)
                return
            }
            open.clicked()
            const retryJavaCopy = root.calls.filter(call => call.method === "POST").pop()?.payload
            if (retryJavaCopy?.resumeVersion !== "26.3" || retryJavaCopy?.sourceWorld !== "SemOriginal") {
                Qt.exit(127)
                return
            }
            dialog.profile = javaBeforeCopy
            source.currentIndex = 0
            dialog.setLocalView(Object.assign({}, root.localIdle, {"state": "stopped", "eulaAccepted": true}))
            const resumeWorld = root.findItem(dialog.contentItem, "minecraft-local-resume")
            if (!resumeWorld?.visible || !resumeWorld.enabled) {
                Qt.exit(11)
                return
            }
            resumeWorld.clicked()
            const resumePosts = root.calls.filter(call => call.method === "POST")
            const saved = resumePosts[resumePosts.length - 1]?.payload
            if (saved?.action !== "local-start" || saved.instance !== "Fabric" || saved.resumeVersion !== "26.3") {
                Qt.exit(12)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {"state": "stopped", "eulaAccepted": true}))
            root.sharedSaveUnavailable = true
            const staleRequestStart = root.calls.length
            resumeWorld.clicked()
            const staleRequests = root.calls.slice(staleRequestStart)
            if (resumeWorld.visible || dialog.message !== "Mundo compartilhado salvo indisponível."
                    || staleRequests.filter(row => row.method === "POST").length !== 1
                    || !staleRequests.some(row => row.method === "GET" && row.route.includes("profile-1"))) {
                Qt.exit(48)
                return
            }
            root.sharedSaveUnavailable = false
            dialog.loadProfile()
            dialog.setLocalView(Object.assign({}, root.localIdle, {"state": "starting", "eulaAccepted": true}))
            root.sharedSaveUnavailable = true
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                "state": "failed", "eulaAccepted": true, "message": "Mundo compartilhado salvo indisponível."
            }))
            if (resumeWorld.visible || !status.text.includes("Mundo compartilhado salvo indisponível.")) {
                Qt.exit(49)
                return
            }
            root.sharedSaveUnavailable = false
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "stopped", componentId: "minecraft-java", eulaAccepted: true,
                displayRecovery: true, hostProfileId: "profile-1", sessionId: "interrupted-match"
            }))
            if (resumeWorld.text !== "Retomar sem tela dividida" || !resumeWorld.enabled) {
                Qt.exit(36)
                return
            }
            resumeWorld.clicked()
            const recovery = root.calls.filter(call => call.method === "POST").pop()?.payload
            if (recovery?.action !== "local-recover-display" || recovery.sessionId !== "interrupted-match"
                    || recovery.profileId !== "profile-1" || recovery.sourceWorld !== undefined) {
                Qt.exit(37)
                return
            }
            const openProfile = root.findItem(dialog.contentItem, "minecraft-open-profile")
            const standaloneResume = root.findItem(dialog.contentItem, "minecraft-resume")
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "starting", componentId: "minecraft-java", hostProfileId: "profile-1"
            }))
            if (!openProfile || openProfile.enabled || !standaloneResume || standaloneResume.enabled) {
                Qt.exit(51)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "running", componentId: "minecraft-java", sessionId: "current-match",
                preparingProfileId: "profile-1", joinPreparationId: "prepare-guest",
                version: "26.3", players: [
                    {profileId: "other-java", name: "Anfitrião", connection: "connected"}
                ]
            }))
            const cancelJoin = root.findItem(dialog.contentItem, "minecraft-cancel-join")
            if (open.visible || openProfile.enabled || !cancelJoin?.enabled
                    || cancelJoin.text !== "Cancelar entrada"
                    || !status.text.includes("Preparando os arquivos e controles de quem vai entrar…")) {
                Qt.exit(57)
                return
            }
            cancelJoin.clicked()
            const cancelPayload = root.calls.filter(call => call.method === "POST").pop().payload
            if (cancelPayload.action !== "local-cancel-join" || cancelPayload.profileId !== "profile-1"
                    || cancelPayload.joinPreparationId !== "prepare-guest"
                    || cancelPayload.sessionId !== "current-match" || cancelJoin.enabled
                    || cancelJoin.text !== "Cancelando entrada…") {
                Qt.exit(58)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                preparingProfileId: null, joinPreparationId: null, guestJoinCancelling: false
            }))
            if (!open.visible || cancelJoin.visible) {
                Qt.exit(59)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "running", sessionId: "current-match",
                layout: "unavailable", layoutBackend: "gamescope",
                serverReadyMs: 2100, firstPlayMs: 8400, serverRssBytes: 320 * 1048576,
                serverPeakRssBytes: 384 * 1048576,
                players: [{
                    profileId: "profile-1", name: "Jogador1", pane: 1, connection: "connected",
                    joinMs: 3100, reconnectMs: 2000, rssBytes: 224 * 1048576,
                    peakRssBytes: 256 * 1048576,
                    frameTiming: {samples: 60, durationNs: 1e9, p95Ns: 17000000}
                }, {
                    profileId: "other-java", name: "Outro jogador", pane: 2, connection: "connected",
                    joinMs: 4900, rssBytes: 144 * 1048576,
                    frameTiming: {samples: 30, durationNs: 1e9, p95Ns: 35000000}
                }]
            }))
            if (!status?.text.includes("Tela dividida indisponível no modo de jogo.")) {
                Qt.exit(31)
                return
            }
            const timing = root.findItem(dialog.contentItem, "minecraft-frame-timing-profile-1")
            if (!timing?.visible || timing.text !== "60 FPS · p95 17.0 ms") {
                Qt.exit(35)
                return
            }
            const metrics = root.findItem(dialog.contentItem, "minecraft-match-diagnostics")
            const server = root.findItem(dialog.contentItem, "minecraft-server-diagnostics")
            const firstMetrics = root.findItem(dialog.contentItem, "minecraft-player-diagnostics-profile-1")
            const secondMetrics = root.findItem(dialog.contentItem, "minecraft-player-diagnostics-other-java")
            if (!metrics?.visible || server?.visible || firstMetrics?.visible || secondMetrics?.visible) {
                Qt.exit(43)
                return
            }
            metrics.clicked()
            if (!server?.visible || server.text !== "Mundo pronto em 2.1 s · Primeira entrada em 8.4 s · Servidor 320 MiB · Pico amostrado do servidor 384 MiB"
                    || !firstMetrics?.visible || firstMetrics.text !== "Painel 1 · Entrada em 3.1 s · Reconexão em 2.0 s · 224 MiB · Pico amostrado 256 MiB"
                    || !secondMetrics?.visible || secondMetrics.text !== "Painel 2 · Entrada em 4.9 s · 144 MiB") {
                Qt.exit(44)
                return
            }
            const playerState = dialog.local.players[0]
            dialog.setLocalView(Object.assign({}, dialog.local, {
                players: [Object.assign({}, playerState, {preparingControls: true}),
                    dialog.local.players[1]]
            }))
            const changing = root.findItem(dialog.contentItem, "minecraft-switching-controls")
            if (!changing?.visible || !changing.text.includes("Preparando o gamepad")) {
                Qt.exit(55)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                players: [Object.assign({}, playerState, {connection: "connecting", switchingControls: true}),
                    dialog.local.players[1]]
            }))
            if (root.findItem(dialog.contentItem, "minecraft-frame-timing-profile-1")?.visible
                    || root.findItem(dialog.contentItem, "minecraft-frame-timing-other-java")?.text
                        !== "30 FPS · p95 35.0 ms" || !server.visible
                    || root.findItem(dialog.contentItem, "minecraft-player-diagnostics-profile-1")?.text
                        !== "Painel 1 · Entrada em 3.1 s · 224 MiB · Pico amostrado 256 MiB") {
                Qt.exit(45)
                return
            }
            if (!changing?.visible || !changing.text.includes("Reconectando este jogador")) {
                Qt.exit(39)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {players: [playerState]}))
            const liveResume = root.findItem(dialog.contentItem, "minecraft-resume-running")
            if (!liveResume?.visible || !liveResume.enabled || openProfile.enabled || standaloneResume.enabled) {
                Qt.exit(13)
                return
            }
            liveResume.clicked()
            const livePosts = root.calls.filter(call => call.method === "POST")
            const focus = livePosts[livePosts.length - 1]?.payload
            if (!dialog.opened || !dialog.message || focus?.action !== "local-focus"
                    || focus.profileId !== "profile-1" || focus.sessionId !== "current-match") {
                Qt.exit(14)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                "players": [{
                    "profileId": "profile-1", "name": "Jogador1",
                    "connection": "reconnecting", "reconnectId": "dropped-game"
                }]
            }))
            const reconnect = root.findItem(dialog.contentItem, "minecraft-reconnect-participant")
            if (!reconnect?.visible || !reconnect.enabled || liveResume.visible) {
                Qt.exit(36)
                return
            }
            reconnect.clicked()
            const retry = root.calls[root.calls.length - 1]?.payload
            if (retry?.action !== "local-reconnect" || retry.profileId !== "profile-1"
                || retry.sessionId !== "current-match" || retry.reconnectId !== "dropped-game"
                || reconnect.visible) {
                Qt.exit(37)
                return
            }
            const otherPlayer = {profileId: "other-java", name: "Outro jogador", connection: "connected"}
            root.observedLocal = Object.assign({}, dialog.local, {players: [otherPlayer]})
            dialog.setLocalView(Object.assign({}, root.observedLocal, {
                players: [{
                    profileId: "profile-1", name: "Jogador1",
                    connection: "reconnecting", reconnectId: "sign-in-required"
                }, otherPlayer]
            }))
            const recoverAccount = root.findItem(dialog.contentItem, "minecraft-recover-participant")
            if (!recoverAccount?.visible || !recoverAccount.enabled) {
                Qt.exit(60)
                return
            }
            recoverAccount.clicked()
            const recoveryPost = root.calls.filter(call => call.method === "POST").pop().payload
            if (recoveryPost.action !== "recover-profile" || recoveryPost.reconnectId !== "sign-in-required"
                    || recoveryPost.sessionId !== "current-match" || recoveryPost.profileId !== "profile-1"
                    || dialog.local.sessionId !== "current-match" || dialog.localJoined) {
                Qt.exit(61)
                return
            }
            root.observedLocal = Object.assign({}, dialog.local, {
                players: [], version: "26.3", failedProfileId: "profile-1", recoverySecondsRemaining: 179
            })
            dialog.setLocalView(Object.assign({}, root.observedLocal, {
                recoverySecondsRemaining: null,
                players: [{
                    profileId: "profile-1", name: "Jogador1",
                    connection: "reconnecting", reconnectId: "last-player"
                }]
            }))
            if (!recoverAccount.visible || !recoverAccount.enabled) {
                Qt.exit(62)
                return
            }
            root.javaSignInRequired = true
            recoverAccount.clicked()
            const lastRecovery = root.calls.filter(call => call.method === "POST").pop().payload
            if (lastRecovery.reconnectId !== "last-player" || !dialog.localRunning
                    || dialog.localPlayers.length !== 0 || open.enabled
                    || !status.text.includes("179 s restantes")) {
                Qt.exit(63)
                return
            }
            root.javaSignInRequired = false
            dialog.refreshRecoveryProfile()
            if (!open.enabled || dialog.local.sessionId !== "current-match") {
                Qt.exit(64)
                return
            }
            root.observedLocal = null
            const edition = root.findItem(dialog.contentItem, "minecraft-edition")
            const playBedrock = root.findItem(dialog.contentItem, "minecraft-bedrock-play")
            if (!edition || !playBedrock || playBedrock.visible) {
                Qt.exit(8)
                return
            }
            edition.currentIndex = 1
            edition.activated(1)
            edition.currentIndex = 0
            edition.activated(0)
            if (dialog.selected?.id !== "profile-1") {
                Qt.exit(106)
                return
            }
            const profiles = root.findItem(dialog.contentItem, "minecraft-profile")
            profiles.currentIndex = 0
            profiles.activated(0)
            edition.currentIndex = 1
            edition.activated(1)
            edition.currentIndex = 0
            edition.activated(0)
            if (dialog.selected?.id !== "other-java" || dialog.profile?.id !== "other-java") {
                Qt.exit(112)
                return
            }
            dialog.refresh()
            if (dialog.selected?.id !== "other-java" || dialog.profile?.id !== "other-java") {
                Qt.exit(113)
                return
            }
            dialog.close()
            dialog.open()
            if (dialog.selected?.id !== "profile-1" || dialog.profile?.id !== "profile-1") {
                Qt.exit(114)
                return
            }
            edition.currentIndex = 1
            edition.activated(1)
            if (!playBedrock.visible || !playBedrock.enabled) {
                Qt.exit(9)
                return
            }
            if (profiles.displayText !== "Jogador Bedrock") {
                Qt.exit(118)
                return
            }
            root.bedrockProfileName = null
            dialog.loadProfile()
            if (profiles.displayText !== "Perfil 1" || dialog.selected?.id !== "profile-2") {
                Qt.exit(119)
                return
            }
            const bedrockResume = root.findItem(dialog.contentItem, "minecraft-bedrock-resume-server")
            if (!bedrockResume?.visible || !bedrockResume.enabled || !bedrockResume.highlighted
                    || !bedrockResume.text.includes("play.example.org:19132")) {
                Qt.exit(16)
                return
            }
            bedrockResume.clicked()
            const posts = root.calls.filter(call => call.method === "POST")
            const last = posts[posts.length - 1]?.payload
            if (last?.action !== "bedrock-server" || last?.profileId !== "profile-2"
                    || last?.address !== "play.example.org:19132") {
                console.log(JSON.stringify(last))
                Qt.exit(10)
                return
            }
            const worldResume = root.findItem(dialog.contentItem, "minecraft-bedrock-resume-world")
            if (!worldResume?.visible || !worldResume.enabled || worldResume.highlighted
                    || !worldResume.text.includes("Meu mundo")) {
                Qt.exit(17)
                return
            }
            root.bedrockServerUnavailable = true
            root.bedrockResumeKind = "world"
            bedrockResume.clicked()
            root.bedrockServerUnavailable = false
            if (!dialog.opened || dialog.message !== "Servidor indisponível neste perfil."
                    || bedrockResume.highlighted || !worldResume.highlighted) {
                Qt.exit(65)
                return
            }
            root.bedrockWorldHistoryUnavailable = true
            worldResume.clicked()
            root.bedrockWorldHistoryUnavailable = false
            if (!dialog.opened || dialog.message !== "Pedido enviado ao cliente. A solicitação não foi registrada.") {
                Qt.exit(57)
                return
            }
            const favoriteName = "minecraft-bedrock-world-favorite-Ab+c=="
            const worldFavorite = root.findItem(dialog.contentItem, favoriteName)
            if (!worldFavorite?.visible || !worldFavorite.enabled) {
                Qt.exit(19)
                return
            }
            worldFavorite.clicked()
            const pins = root.calls.filter(call => call.method === "POST")
            const pin = pins[pins.length - 1]?.payload
            if (pin?.action !== "bedrock-world-favorite" || pin?.worldId !== "Ab+c=="
                    || pin?.profileId !== "profile-2" || pin?.enabled !== true
                    || root.findItem(dialog.contentItem, favoriteName)?.text !== "Remover favorito") {
                Qt.exit(20)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "running", componentId: "minecraft-bedrock", sessionId: "bedrock-current",
                players: [{profileId: "profile-2", name: "Jogador2", connection: "connected"}]
            }))
            if (playBedrock.enabled || bedrockResume.enabled || worldResume.enabled
                    || !worldFavorite.enabled || !liveResume.enabled) {
                Qt.exit(52)
                return
            }
            dialog.setLocalView(root.localIdle)
            const gamertag = root.findItem(dialog.contentItem, "minecraft-bedrock-gamertag")
            const saveGamertag = root.findItem(dialog.contentItem, "minecraft-save-bedrock-gamertag")
            gamertag.text = "Xbox Guest"
            saveGamertag.clicked()
            const acceptLicense = root.findItem(dialog.contentItem, "minecraft-local-eula")
            const startBedrock = root.findItem(dialog.contentItem, "minecraft-local-open")
            acceptLicense.checked = false
            if (!eula?.visible || !privacy?.visible || startBedrock?.enabled) {
                Qt.exit(124)
                return
            }
            acceptLicense.checked = true
            if (!startBedrock?.visible || !startBedrock.enabled) {
                Qt.exit(21)
                return
            }
            const readyBedrock = dialog.profile
            dialog.recoveryProfileId = dialog.selected.id
            dialog.recoveryEditionId = dialog.edition.id
            dialog.profile = Object.assign({}, readyBedrock, {"bedrockGamertag": null})
            dialog.finishRecoveryIfReady()
            if (!dialog.recoveryProfileSelected || dialog.localCanPlay) {
                Qt.exit(120)
                return
            }
            dialog.profile = Object.assign({}, readyBedrock, {"bedrockCompatible": false})
            dialog.finishRecoveryIfReady()
            if (!dialog.recoveryProfileSelected || dialog.localCanPlay) {
                Qt.exit(121)
                return
            }
            dialog.profile = Object.assign({}, readyBedrock, {"bedrockLocalReadiness": "data-directory"})
            dialog.finishRecoveryIfReady()
            if (!dialog.recoveryProfileSelected || dialog.localCanPlay) {
                Qt.exit(123)
                return
            }
            dialog.profile = readyBedrock
            dialog.finishRecoveryIfReady()
            if (dialog.recoveryProfileSelected || dialog.message !== "Perfil pronto para jogar.") {
                Qt.exit(122)
                return
            }
            dialog.profile = Object.assign({}, dialog.profile, {"bedrockGamertagAutomatic": true})
            if (gamertag.visible || !startBedrock.enabled) {
                Qt.exit(23)
                return
            }
            const badge = root.findItem(dialog.contentItem, "minecraft-show-avatar")
            if (!badge?.visible || badge.checked || badge.text !== "Mostrar emblema do jogador") {
                Qt.exit(29)
                return
            }
            badge.clicked()
            const avatarPosts = root.calls.filter(call => call.method === "POST")
            const avatar = avatarPosts[avatarPosts.length - 1]?.payload
            if (!badge.checked || avatar?.action !== "avatar" || avatar?.enabled !== true
                    || avatar?.profileId !== "profile-2" || avatar?.componentId !== "minecraft-bedrock"
                    || avatar?.avatarRevision !== "bedrock-observation") {
                Qt.exit(30)
                return
            }
            const serverZip = root.findItem(dialog.contentItem, "minecraft-bedrock-server-zip")
            if (!serverZip?.visible || !serverZip.enabled) {
                Qt.exit(46)
                return
            }
            dialog.setLocalView(Object.assign({}, root.localIdle, {
                state: "failed", componentId: "minecraft-bedrock", bedrockArchiveRequired: true
            }))
            if (!serverZip.enabled || serverZip.text !== "Selecionar ZIP oficial") {
                Qt.exit(55)
                return
            }
            dialog.setLocalView(root.localIdle)
            dialog.bedrockArchiveUrl = "file:///tmp/Servidor%20Bedrock.zip"
            source.currentIndex = 1
            source.activated(1)
            startBedrock.clicked()
            const startPosts = root.calls.filter(call => call.method === "POST")
            const bedrockStart = startPosts[startPosts.length - 1]?.payload
            if (bedrockStart?.componentId !== "minecraft-bedrock" || bedrockStart?.action !== "local-start"
                    || bedrockStart?.profileId !== "profile-2" || bedrockStart?.instance !== undefined
                    || bedrockStart?.sourceWorld !== "Ab+c=="
                    || !bedrockStart?.acceptLicense || !bedrockStart?.splitScreen
                    || bedrockStart?.bedrockArchive !== dialog.bedrockArchiveUrl) {
                Qt.exit(22)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                state: "starting", componentId: "minecraft-bedrock", preparation: "server-package",
                preparationProgress: {"current": 1, "total": 2}
            }))
            if (status.text !== "Baixando o servidor Bedrock… 50%") {
                Qt.exit(47)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {preparation: "local-server-package"}))
            if (status.text !== "Verificando o ZIP do servidor Bedrock…") {
                Qt.exit(56)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {state: "failed"}))
            if (!dialog.bedrockArchiveUrl || source.currentValue !== "Ab+c==") {
                Qt.exit(52)
                return
            }
            dialog.bedrockArchiveUrl = "file:///tmp/Servidor%20Corrigido.zip"
            startBedrock.clicked()
            const retryZip = root.calls.filter(call => call.method === "POST").pop()?.payload
            if (retryZip?.bedrockArchive !== dialog.bedrockArchiveUrl
                    || retryZip?.profileId !== "profile-2" || retryZip?.sourceWorld !== "Ab+c==") {
                Qt.exit(115)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {
                state: "failed", componentId: "minecraft-bedrock"
            }))
            dialog.setLocalView(Object.assign({}, dialog.local,
                {state: "failed", sessionId: "other", bedrockArchivePrepared: true}))
            if (!dialog.bedrockArchiveUrl) {
                Qt.exit(53)
                return
            }
            dialog.setLocalView(Object.assign({}, dialog.local, {sessionId: "requested-session"}))
            if (dialog.bedrockArchiveUrl) {
                Qt.exit(54)
                return
            }
            dialog.profile = Object.assign({}, dialog.profile, {"bedrockWorlds": []})
            if (!source.visible || startBedrock.enabled || source.currentIndex !== -1) {
                Qt.exit(116)
                return
            }
            source.currentIndex = 0
            source.activated(0)
            if (!startBedrock.enabled) {
                Qt.exit(117)
                return
            }
            dialog.setLocalView(root.localIdle)
            dialog.loadProfile()
            if (!source?.visible || source.count !== 2) {
                Qt.exit(35)
                return
            }
            source.currentIndex = 1
            startBedrock.clicked()
            const copyBedrock = root.calls.filter(call => call.method === "POST").slice(-1)[0]?.payload
            if (copyBedrock?.sourceWorld !== "Ab+c==" || copyBedrock?.resumeSaved !== undefined
                    || copyBedrock?.bedrockArchive !== undefined) {
                Qt.exit(36)
                return
            }
            dialog.setLocalView(root.localIdle)
            dialog.profile = Object.assign({}, dialog.profile, {"bedrockSharedRecent": {"sourceWorld": "Ab+c=="}})
            if (!resumeWorld.visible || !resumeWorld.enabled) {
                Qt.exit(37)
                return
            }
            resumeWorld.clicked()
            const resumeBedrock = root.calls.filter(call => call.method === "POST").slice(-1)[0]?.payload
            if (resumeBedrock?.sourceWorld !== "Ab+c==" || resumeBedrock?.resumeSaved !== true
                    || resumeBedrock?.resumeVersion !== undefined) {
                Qt.exit(38)
                return
            }
            dialog.setLocalView(root.localIdle)
            const bedrockBeforeCopy = dialog.profile
            dialog.profile = Object.assign({}, bedrockBeforeCopy, {"bedrockWorlds": [],
                "sharedCopies": [{"sourceWorld": "Copy42", "name": "Meu mundo recuperado"}]})
            source.currentIndex = 1
            if (!source.visible || source.currentText !== "Retomar cópia de Meu mundo recuperado") {
                Qt.exit(128)
                return
            }
            startBedrock.clicked()
            const retryBedrockCopy = root.calls.filter(call => call.method === "POST").pop()?.payload
            if (retryBedrockCopy?.resumeSaved !== true || retryBedrockCopy?.sourceWorld !== "Copy42") {
                Qt.exit(129)
                return
            }
            dialog.setLocalView(root.localIdle)
            dialog.profile = bedrockBeforeCopy
            const originalEditions = dialog.editions
            dialog.editions = [dialog.editions[0],
                Object.assign({}, dialog.editions[1], {"available": false, "canPrepare": true})]
            edition.currentIndex = 1
            const addAccount = root.findItem(dialog.contentItem, "minecraft-add-account")
            if (!addAccount?.enabled || addAccount.text !== "Preparar cliente e entrar") {
                Qt.exit(24)
                return
            }
            addAccount.clicked()
            if (!dialog.preparing || addAccount.enabled || dialog.preparationProgress?.total !== 4) {
                Qt.exit(25)
                return
            }
            const installStatus = root.findItem(dialog.contentItem, "minecraft-profile-preparation-status")
            for (const [stage, label] of [
                ["resolving-source", "Verificando a versão do cliente…"],
                ["waiting-network", "Aguardando a rede para retomar…"],
                ["retrying-download", "Retomando o download…"],
                ["waiting-client", "Aguardando confirmação da instalação do cliente."],
                ["opening-in-progress", "Abrindo o cliente da conta…"]
            ]) {
                dialog.preparationProgress = {"stage": stage}
                if (installStatus?.text !== label || addAccount.enabled) {
                    Qt.exit(38)
                    return
                }
            }
            root.rejectPreparationPoll = true
            dialog.pollPreparation()
            if (!dialog.preparing || dialog.preparationJobId !== "install-client"
                    || installStatus?.text !== "Reconectando ao preparo do cliente…") {
                Qt.exit(39)
                return
            }
            root.rejectPreparationPoll = false
            dialog.pollPreparation()
            const prepPosts = root.calls.filter(call => call.method === "POST")
            const prep = prepPosts[prepPosts.length - 1]?.payload
            if (prep?.action !== "prepare-profile" || prep?.jobId !== "install-client"
                    || prep?.componentId !== "minecraft-bedrock" || dialog.preparing
                    || !addAccount.enabled || dialog.message !== "Tente novamente.") {
                Qt.exit(26)
                return
            }
            dialog.editions = originalEditions
            edition.currentIndex = 1
            root.bedrockWorldUnavailable = true
            const callsBeforeRetry = root.calls.length
            worldResume.clicked()
            const refreshCalls = root.calls.slice(callsBeforeRetry)
            if (!dialog.opened || dialog.message !== "Mundo indisponível neste perfil Bedrock."
                    || worldResume.text !== "Retomar Outro mundo"
                    || dialog.profile?.bedrockWorlds[0]?.available !== false
                    || refreshCalls.filter(call => call.method === "POST").length !== 1
                    || !refreshCalls.some(call => call.method === "GET"
                        && call.route.includes("minecraft/profile?componentId=minecraft-bedrock"))) {
                Qt.exit(42)
                return
            }
            root.bedrockWorldUnavailable = false
            dialog.loadProfile()
            worldResume.clicked()
            const worldPosts = root.calls.filter(call => call.method === "POST")
            const world = worldPosts[worldPosts.length - 1]?.payload
            if (world?.action !== "resume-bedrock-world" || world?.profileId !== "profile-2"
                    || world?.worldId !== "Ab+c==") {
                Qt.exit(18)
                return
            }
            root.pendingPreparation = {"componentId": "minecraft-bedrock",
                "profileId": "profile-2", "jobId": "install-on-reopen"}
            root.providerOpeningInterrupted = true
            Qt.callLater(function() {
                dialog.open()
                if (!dialog.preparing || dialog.preparationJobId !== "install-on-reopen"
                        || dialog.edition?.id !== "minecraft-bedrock" || dialog.selected?.id !== "profile-2") {
                    Qt.exit(40)
                    return
                }
                dialog.pollPreparation()
                if (!dialog.preparationInterrupted || addAccount.text !== "Abrir conta" || !addAccount.enabled) {
                    Qt.exit(41)
                    return
                }
                if (installStatus.text !== "O provedor não abriu.") {
                    Qt.exit(50)
                    return
                }
                addAccount.clicked()
                const retry = root.calls.filter(call => call.method === "POST").slice(-1)[0]?.payload
                if (retry?.jobId !== "install-on-reopen" || retry?.retryOpening !== true || dialog.preparing) {
                    Qt.exit(42)
                    return
                }
                Qt.exit(0)
            })
        }
    }
}
