// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtTest
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 1280
    height: 800
    readonly property string currentId: "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    readonly property string staleId: "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    readonly property var host: ({"id": "host", "playerName": "Ela", "accountState": "remembered"})
    readonly property var guest: ({"id": "guest", "playerName": "Gui", "accountState": "remembered"})
    readonly property var destination: ({"instance": "Vanilla", "kind": "instance", "value": ""})
    readonly property string imageData: "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAFUlEQVR4nGPskXP7z4AHMOGTHD4KAAJIAf9m6idrAAAAAElFTkSuQmCC"

    Component {
        id: sceneComponent
        LauncherMain {
            property var intent: ({"sessionId": harness.staleId, "sequence": 1})
            property var world: ({
                "sessionId": harness.currentId, "state": "running", "version": "26.3", "maxPlayers": 4,
                "hostProfileId": "host", "players": [{"profileId": "host", "name": "Ela"}]
            })
            property var postings: []
            property var profiles: [harness.host, harness.guest]
            property bool hostAvatar: false
            property bool guestAvatar: false
            property string guestAvatarRevision: "guest-observation"
            property bool rejectLocalRefresh: false
            property bool holdLocalRefresh: false
            property var heldLocalReplies: []
            property string guestNameAfterRecovery: ""
            property string bedrockGuestGamertag: ""
            property bool rejectTouch: true
            property bool rejectMinecraftList: false
            property bool rejectGuestProfile: false
            property bool guestSignInRequired: false
            property bool guestAccountConflict: false
            property bool guestLicenseRequired: false
            property bool bedrockNeedsInstall: false
            property bool bedrockProfileCreated: false
            property var menuCommands: []
            property var localInstances: [
                {"instance": "Instância antiga", "version": "26.1"},
                {"instance": "Vanilla", "version": "26.3"}
            ]

            function _request(method, path, payload, done) {
                let result
                if (method === "POST")
                    postings.push({"path": path, "payload": payload})
                if (path === "/session/menu" && method === "POST") {
                    const count = intent.sessionId === world.sessionId ? intent.sequence + 1 : 1
                    intent = {"sessionId": world.sessionId, "sequence": count}
                    result = {"accepted": true}
                } else if (path === "/session/menu") {
                    result = intent
                } else if (path === "/session/menu/focus") {
                    result = {"accepted": true}
                } else if (path === "/minecraft/local") {
                    if (rejectLocalRefresh) {
                        Qt.callLater(() => done(503, '{}'))
                        return
                    }
                    if (holdLocalRefresh) {
                        const snapshot = JSON.stringify(world)
                        heldLocalReplies.push(() => done(200, snapshot))
                        return
                    }
                    result = world
                } else if (path.startsWith("/minecraft/profile?")) {
                    const player = profiles.find(profile => path.endsWith(profile.id)) || harness.host
                    if (player.id === "guest" && rejectGuestProfile) {
                        Qt.callLater(() => done(503, '{"error":"Perfil temporariamente indisponível"}'))
                        return
                    }
                    result = Object.assign({}, player, {
                        "destinations": [harness.destination],
                        "localInstances": localInstances,
                        "avatarSupported": true,
                        "avatarEnabled": player.id === "guest" ? guestAvatar : hostAvatar,
                        "avatarRevision": player.id === "guest" ? guestAvatarRevision : "host-observation",
                        "playerName": player.id === "guest" && guestNameAfterRecovery
                            ? guestNameAfterRecovery : player.playerName
                    })
                    if (path.includes("minecraft-bedrock")) {
                        result.accountState = "provider"
                        result.bedrockDownloaded = !bedrockNeedsInstall
                        result.bedrockCompatible = true
                        result.bedrockGamertag = player.id === "guest" ? bedrockGuestGamertag : "Ela"
                        result.avatarSupported = !!result.bedrockGamertag
                    } else if (player.id === "guest") {
                        result.accountState = guestAccountConflict ? "multiple-accounts"
                            : guestLicenseRequired ? "license-required"
                            : guestSignInRequired ? "sign-in" : player.accountState
                    }
                } else if (path === "/minecraft" && method === "GET") {
                    if (rejectMinecraftList) {
                        Qt.callLater(() => done(503, '{"error":"Lista temporariamente indisponível"}'))
                        return
                    }
                    result = {preferredProfile: {componentId: "minecraft-java", profileId: "guest"}, editions: [
                        {"id": "minecraft-bedrock", "label": "Bedrock", "available": true,
                         "profiles": bedrockNeedsInstall && !bedrockProfileCreated
                             ? [harness.host] : [harness.host, harness.guest]},
                        {"id": "minecraft-java", "label": "Java", "available": true,
                         "profiles": profiles}
                    ]}
                } else if (path === "/minecraft" && payload.action === "local-join") {
                    if (payload.sessionId !== world.sessionId) {
                        Qt.callLater(() => done(409, '{"error":"A partida Minecraft mudou."}'))
                        return
                    }
                    if (payload.profileId === "guest" && guestSignInRequired) {
                        Qt.callLater(() => done(409, '{"error":"Entre na conta pelo Prism."}'))
                        return
                    }
                    const player = profiles.find(profile => profile.id === payload.profileId)
                    const players = world.players.concat([{
                        "profileId": player.id, "name": player.playerName,
                        "avatar": guestAvatar ? harness.imageData : null, "gamepadMenu": "available",
                        "connection": "connecting",
                        "controlMode": "gamepad", "controlModes": ["auto", "gamepad", "keyboard-mouse", "touch"]
                    }])
                    world = Object.assign({}, world, {"players": players}, world.failedProfileId === player.id
                        ? {"failedProfileId": null, "message": ""} : {})
                    result = world
                } else if (path === "/minecraft" && payload.action === "avatar") {
                    const guest = payload.profileId === "guest"
                    const revision = guest ? guestAvatarRevision : "host-observation"
                    if (payload.enabled && payload.avatarRevision !== revision) {
                        Qt.callLater(() => done(409, '{"error":"A conta exibida mudou. Confira o perfil e tente novamente."}'))
                        return
                    }
                    if (guest)
                        guestAvatar = payload.enabled
                    else
                        hostAvatar = payload.enabled
                    world = Object.assign({}, world, {players: world.players.map(row =>
                        row.profileId === payload.profileId
                            ? Object.assign({}, row, {avatar: payload.enabled ? harness.imageData : null}) : row)})
                    result = {profile: Object.assign({}, guest ? harness.guest : harness.host, {
                        "destinations": [harness.destination],
                        "localInstances": localInstances,
                        "avatarSupported": true, "avatarEnabled": payload.enabled,
                        "avatarRevision": revision
                    })}
                } else if (path === "/minecraft" && payload.action === "local-leave") {
                    world = Object.assign({}, world, {"players": world.players.slice(0, 1)})
                    result = world
                } else if (path === "/minecraft" && payload.action === "local-solo") {
                    world = Object.assign({}, world, {"soloPending": true})
                    result = world
                } else if (path === "/minecraft" && payload.action === "local-resize") {
                    world = Object.assign({}, world, {
                        "targetPlayerCount": payload.playerCount < world.players.length ? payload.playerCount : null,
                        "guestJoinCancelling": !!world.preparingProfileId
                    })
                    result = world
                } else if (path === "/minecraft" && payload.action === "local-focus") {
                    result = {"sessionId": world.sessionId, "accepted": true}
                } else if (path === "/minecraft" && payload.action === "recover-profile") {
                    result = {"status": "requested"}
                } else if (path === "/minecraft" && payload.action === "open"
                        && (guestSignInRequired || guestAccountConflict || guestLicenseRequired)) {
                    result = {"status": "requested", "profile": {"id": "guest",
                        "accountState": guestAccountConflict ? "multiple-accounts"
                            : guestLicenseRequired ? "license-required" : "sign-in"}}
                } else if (path === "/minecraft" && payload.action === "create" && bedrockNeedsInstall) {
                    result = {"status": "preparing", "jobId": "bedrock-component"}
                } else if (path === "/minecraft" && payload.action === "prepare-profile" && bedrockNeedsInstall) {
                    bedrockProfileCreated = true
                    rejectMinecraftList = true
                    result = {"status": "requested", "profile": {"id": "guest", "accountState": "provider"}}
                } else if (path === "/minecraft" && payload.action === "local-menu") {
                    result = {"sessionId": world.sessionId, "accepted": true}
                } else if (path === "/minecraft" && payload.action === "local-menu-input") {
                    result = {"sessionId": world.sessionId, "commands": menuCommands}
                    menuCommands = []
                } else if (path === "/minecraft" && payload.action === "local-cancel-controls") {
                    const players = world.players.map(player => player.profileId === payload.profileId
                            && player.controlPreparationId === payload.controlPreparationId
                        ? Object.assign({}, player, {preparingControls: false, controlPreparationId: null}) : player)
                    world = Object.assign({}, world, {players})
                    result = world
                } else if (path === "/minecraft" && payload.action === "local-controls") {
                    if (payload.mode === "touch" && rejectTouch) {
                        Qt.callLater(() => done(409, '{"error":"Toque indisponível"}'))
                        return
                    } else {
                        const players = world.players.map(player => player.profileId === payload.profileId
                            ? Object.assign({}, player, {controlMode: payload.mode}) : player)
                        world = Object.assign({}, world, {players})
                        result = world
                    }
                }
                Qt.callLater(function() { done(result ? 200 : 503, JSON.stringify(result || {})) })
            }
        }
    }

    TestCase {
        name: "MinecraftSessionMenu"
        when: windowShown

        function test_java_provider_return_refreshes_the_same_profile_data() {
            return [
                {"tag": "novo login", "state": "sign-in", "button": "Entrar no Prism"},
                {"tag": "contas no mesmo perfil", "state": "multiple-accounts", "button": "Gerenciar contas no Prism"},
                {"tag": "conta sem acesso", "state": "license-required", "button": "Conferir acesso no Prism"}
            ]
        }

        function test_java_provider_return_refreshes_the_same_profile(data) {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.world = {"state": "idle", "players": []}
            scene.guestSignInRequired = data.state === "sign-in"
            scene.guestAccountConflict = data.state === "multiple-accounts"
            scene.guestLicenseRequired = data.state === "license-required"
            const dialog = findChild(scene, "launcherMinecraftDialog")
            dialog.open()
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            const account = findChild(dialog, "minecraft-open-profile")
            compare(account.text, data.button)
            const hint = findChild(dialog, "minecraft-account-conflict")
            const license = findChild(dialog, "minecraft-account-license")
            compare(hint.visible, scene.guestAccountConflict)
            compare(license.visible, scene.guestLicenseRequired)
            account.clicked()
            tryCompare(dialog, "recoveryProfileId", "guest")
            verify(dialog.opened && !dialog.canPlay)
            scene.guestNameAfterRecovery = "Gui atualizado"
            scene.guestSignInRequired = false
            scene.guestAccountConflict = false
            scene.guestLicenseRequired = false
            tryCompare(dialog, "canPlay", true, 5000)
            compare(dialog.selected.id, "guest")
            compare(findChild(dialog, "minecraft-profile").displayText, "Gui atualizado")
            compare(dialog.recoveryProfileId, "")
            verify(!hint.visible)
            verify(!license.visible)
            compare(dialog.message, "Perfil pronto para jogar.")
        }

        function test_prepared_bedrock_profile_waits_for_provider_download() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.world = {"state": "idle", "players": []}
            scene.bedrockNeedsInstall = true
            const dialog = findChild(scene, "launcherMinecraftDialog")
            dialog.open()
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            const edition = findChild(dialog, "minecraft-edition")
            edition.currentIndex = 0
            edition.activated(0)
            tryVerify(() => dialog.profile?.id === "host" && !dialog.pending)
            findChild(dialog, "minecraft-add-account").clicked()
            tryCompare(dialog, "preparationJobId", "bedrock-component")
            const retry = findChild(dialog, "minecraft-retry-profile-load")
            tryCompare(retry, "visible", true)
            scene.rejectMinecraftList = false
            retry.clicked()
            tryVerify(() => dialog.recoveryProfileId === "guest" && dialog.profile?.id === "guest")
            const play = findChild(dialog, "minecraft-bedrock-play")
            verify(dialog.opened && !play.visible)
            scene.bedrockNeedsInstall = false
            tryCompare(play, "visible", true, 5000)
            verify(play.enabled)
            compare(dialog.selected.id, "guest")
            compare(dialog.recoveryProfileId, "guest")
            scene.bedrockGuestGamertag = "GuiXbox"
            tryCompare(dialog, "recoveryProfileId", "", 5000)
            compare(dialog.message, "Perfil pronto para jogar.")
        }

        function test_expired_guest_can_sign_in_and_join_the_same_world() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "guest", "expired-account"))
            const join = findChild(dialog, "minecraft-local-open")
            const recover = findChild(dialog, "minecraft-recover-participant")
            tryCompare(join, "enabled", true)
            verify(!recover.visible)

            scene.guestSignInRequired = true
            join.clicked()
            tryCompare(recover, "visible", true)
            compare(dialog.message, "Entre na conta pelo Prism.")
            verify(!join.enabled)
            compare(scene.world.players.length, 1)

            recover.clicked()
            tryVerify(() => scene.postings.some(row => row.payload?.action === "recover-profile"
                && row.payload.profileId === "guest" && row.payload.sessionId === harness.currentId))
            scene.guestSignInRequired = false
            tryCompare(join, "enabled", true, 4000)
            join.clicked()
            tryCompare(dialog, "localJoined", true)
            compare(dialog.local.sessionId, harness.currentId)
            compare(scene.world.players[0].profileId, "host")
        }

        function test_recover_only_the_failed_participant_without_closing_the_menu() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            scene.world = Object.assign({}, scene.world, {failedProfileId: "guest"})
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "recovery-test"))
            tryVerify(() => dialog.selected?.id === "host" && !!dialog.profile && !dialog.pending)
            const recover = findChild(dialog, "minecraft-recover-participant")
            verify(recover && !recover.visible)
            const picker = findChild(dialog, "minecraft-profile")
            picker.currentIndex = 1
            picker.activated(1)
            tryCompare(recover, "visible", true)
            recover.clicked()
            tryVerify(() => dialog.message.includes("volte para entrar"))
            scene.guestNameAfterRecovery = "Gui atual"
            tryVerify(() => dialog.profile?.playerName === "Gui atual", 4000)
            verify(dialog.opened && scene.world.players.length === 1)
            verify(scene.postings.some(row => row.payload?.action === "recover-profile"
                && row.payload.profileId === "guest" && row.payload.sessionId === harness.currentId))
            verify(!scene.postings.some(row => row.payload?.action === "local-stop"))
            dialog.close()
        }

        function test_outdated_join_closes_only_the_old_menu_and_ignores_its_late_poll() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "guest", "old-world"))
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)

            scene.holdLocalRefresh = true
            dialog.refreshLocal()
            dialog.refreshLocal()
            compare(scene.heldLocalReplies.length, 1)
            const oldReply = scene.heldLocalReplies[0]
            scene.holdLocalRefresh = false
            scene.world = Object.assign({}, scene.world, {sessionId: harness.staleId})

            dialog.localAction("local-join")
            tryCompare(dialog, "opened", false, 750)
            compare(scene.minecraftWorld?.sessionId, harness.staleId)
            const joins = scene.postings.filter(row => row.payload?.action === "local-join")
            compare(joins.length, 1)
            compare(joins[0].payload.sessionId, harness.currentId)
            verify(!scene.postings.some(row => row.payload?.action === "local-focus"))

            verify(dialog.openParticipants(scene.world, "guest", "new-world"))
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            oldReply()
            verify(dialog.opened)
            compare(dialog.local.sessionId, harness.staleId)
            compare(scene.world.players.length, 1)
        }

        function test_guest_can_retry_a_failed_lookup_with_gamepad() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.rejectMinecraftList = true
            scene.rejectGuestProfile = true
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "retry-test"))
            const retry = findChild(dialog, "minecraft-retry-profile-load")
            tryCompare(retry, "visible", true)
            compare(dialog.message, "Lista temporariamente indisponível")
            scene.rejectMinecraftList = false
            dialog.navigateParticipants("accept")
            tryVerify(() => dialog.profile?.id === "host" && !dialog.pending)

            const picker = findChild(dialog, "minecraft-profile")
            picker.currentIndex = 1
            picker.activated(1)
            tryCompare(retry, "visible", true)
            compare(dialog.message, "Perfil temporariamente indisponível")
            verify(!findChild(dialog, "minecraft-local-open").enabled)
            verify(picker.enabled)
            picker.forceActiveFocus()
            dialog.navigateParticipants("down")
            tryCompare(retry, "activeFocus", true)
            scene.rejectGuestProfile = false
            dialog.navigateParticipants("accept")
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            verify(!retry.visible && dialog.opened)
            verify(findChild(dialog, "minecraft-local-open").enabled)
            compare(scene.world.players.length, 1)

            dialog.close()
            tryCompare(dialog, "opened", false)
            scene.rejectMinecraftList = true
            verify(dialog.openParticipants(scene.world, "host", "retry-test"))
            tryCompare(retry, "visible", true)
            compare(dialog.profile, null)
            verify(!findChild(dialog, "minecraft-local-open").enabled)
        }

        function test_bedrock_guest_can_recover_xbox_account_with_gamepad() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            scene.world = Object.assign({}, scene.world, {componentId: "minecraft-bedrock",
                players: [{profileId: "host", name: "Ela", gamepadMenu: "available"}]})
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "recovery-test"))
            tryVerify(() => dialog.selected?.id === "host" && !!dialog.profile && !dialog.pending)
            const picker = findChild(dialog, "minecraft-profile")
            picker.currentIndex = 1
            picker.activated(1)
            const recover = findChild(dialog, "minecraft-recover-participant")
            const join = findChild(dialog, "minecraft-local-open")
            tryCompare(recover, "visible", true)
            verify(!join.enabled)
            picker.forceActiveFocus()
            dialog.navigateParticipants("down")
            tryCompare(recover, "activeFocus", true)
            dialog.navigateParticipants("accept")
            tryVerify(() => scene.postings.some(row => row.payload?.action === "recover-profile"
                && row.payload.componentId === "minecraft-bedrock" && row.payload.profileId === "guest"
                && row.payload.sessionId === harness.currentId))
            scene.bedrockGuestGamertag = "GuiXbox"
            tryCompare(join, "enabled", true, 4000)
            verify(!recover.visible && dialog.opened)
            compare(scene.world.players.length, 1)
        }

        function test_authored_scene_opens_canonical_selectors_and_obeys_avatar_opt_in() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.hostAvatar = true
            scene.world = Object.assign({}, scene.world, {componentId: "minecraft-java", players: [
                {"profileId": "host", "name": "Ela", "avatar": harness.imageData,
                 "connection": "connected", "pane": 1},
                {"profileId": "new", "name": "Entrando", "avatar": harness.imageData,
                 "connection": "connecting", "pane": null},
                {"profileId": "guest", "name": "Gui", "avatar": null,
                 "connection": "connected", "pane": 2}
            ]})
            const portrait = (id, field, x) => ({
                id: id, kind: "image", source: harness.imageData,
                layout: {x: x, y: 0.1, width: 0.15, height: 0.2},
                contextualImage: {source: "minecraftPlayers", field: field, valueType: "string"}
            })
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                "focusMap": {"initial": "", "rows": [], "nodes": {}},
                "journey": {"active": true, "appearance": {"mode": "authored-scene"},
                    "theme": {"compiledScene": {"views": [{"id": "minecraft-menu", "elements": [
                        portrait("host-avatar", "minecraftP1Avatar", 0.1),
                        portrait("guest-avatar", "minecraftP2Avatar", 0.3),
                        {"id": "profile", "kind": "text", "text": "Escolher perfil",
                         "sceneAction": "open-minecraft",
                         "layout": {"x": 0.1, "y": 0.45, "width": 0.2, "height": 0.12}},
                        {"id": "players", "kind": "boundText", "fallbackText": "Jogadores",
                         "binding": {"source": "minecraftPlayers", "field": "minecraftP2Name", "valueType": "string"},
                         "sceneAction": "open-minecraft-participants",
                         "layout": {"x": 0.1, "y": 0.65, "width": 0.2, "height": 0.12}}
                    ]}]}}
                }
            }
            scene.loadState = "ready"
            const dialog = findChild(scene, "launcherMinecraftDialog")
            const authored = findChild(scene, "launcherJourneyAuthoredScene")
            verify(dialog && authored)
            tryVerify(() => authored.canRunSceneAction("open-minecraft-participants") && authored.elementAt(0))
            const avatar = findChild(authored.elementAt(0), "sceneArtwork")
            tryCompare(avatar, "status", Image.Ready)
            verify(!authored.elementAt(1), "O avatar sem opt-in deve ficar vazio sem usar o master")
            compare(authored.bindingValue({source: "minecraftPlayers", field: "minecraftP2Name"}, null), "Gui")
            compare(authored.bindingValue({source: "minecraftPlayers", field: "minecraftP3Name"}, null), "")
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.filter(row => row.profileId !== "new")})

            verify(authored.runSceneAction("open-minecraft"))
            tryCompare(dialog, "opened", true)
            compare(dialog.participantSessionId, "")
            dialog.close()
            tryCompare(dialog, "opened", false)
            verify(authored.runSceneAction("open-minecraft-participants"))
            tryVerify(() => dialog.opened && dialog.participantSessionId === harness.currentId)
            tryVerify(() => dialog.profile?.id === "host" && dialog.profile.avatarEnabled)
            scene.guestAvatar = true
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                row.profileId === "guest" ? Object.assign({}, row, {avatar: harness.imageData}) : row)})
            dialog.refreshLocal()
            tryVerify(() => dialog.local.players[1]?.avatar === harness.imageData)
            dialog.setLocalView(Object.assign({}, dialog.local, {players: dialog.local.players.map(row =>
                row.profileId === "host" ? Object.assign({}, row, {avatar: null}) : row)}))
            scene.readMinecraftWorld(() => {})
            tryVerify(() => scene.minecraftWorld?.players[0]?.avatar === harness.imageData)
            verify(!dialog.local.players[0].avatar)
            scene.holdLocalRefresh = true
            scene.readMinecraftWorld(() => {})
            const beforeOptOut = scene.heldLocalReplies.pop()
            verify(typeof beforeOptOut === "function")
            scene.holdLocalRefresh = false
            scene.rejectLocalRefresh = true
            dialog.saveAvatar()
            tryVerify(() => dialog.profile?.avatarEnabled === false
                         && !dialog.local.players[0].avatar && !scene.minecraftWorld?.players[0]?.avatar)
            beforeOptOut()
            verify(!scene.minecraftWorld?.players[0]?.avatar)
            compare(scene.minecraftWorld.players[1].avatar, harness.imageData)
            compare(dialog.local.players[1].avatar, harness.imageData)
            verify(!scene.postings.some(row => row.payload?.action === "local-join"))
            dialog.close()
            tryCompare(dialog, "opened", false)
            scene.rejectLocalRefresh = false
            tryVerify(() => !authored.elementAt(0) && !!authored.elementAt(1)
                         && authored.canRunSceneAction("open-minecraft-participants"), 4500)
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                row.profileId === "guest" ? Object.assign({}, row, {connection: "reconnecting"}) : row)})
            tryVerify(() => !authored.elementAt(1), 4500)
            compare(authored.bindingValue({source: "minecraftPlayers", field: "minecraftP2Name"}, null), "Gui")
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                Object.assign({}, row, {connection: "connected", pane: undefined, joinMs: 10}))})
            tryVerify(() => !!authored.elementAt(1), 4500)
            scene.world = Object.assign({}, scene.world, {state: "stopped", players: []})
            tryVerify(() => !authored.canRunSceneAction("open-minecraft-participants")
                         && !authored.elementAt(0) && !authored.elementAt(1), 4500)
        }

        function test_guide_retries_the_same_request_after_a_temporary_world_lookup_failure() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            scene.intent = {"sessionId": harness.currentId, "sequence": 1, "profileId": "guest"}
            scene.rejectLocalRefresh = true
            const dialog = findChild(scene, "launcherMinecraftDialog")

            scene.pollMinecraftMenu()
            tryCompare(scene, "minecraftMenuPollPending", false)
            verify(!dialog.opened)
            compare(scene.lastMinecraftMenuSequence, 0)

            scene.rejectLocalRefresh = false
            scene.pollMinecraftMenu()
            tryVerify(() => dialog.opened && dialog.participantSessionId === harness.currentId
                          && dialog.selected?.id === "guest")
            compare(scene.lastMinecraftMenuSequence, 1)
            tryVerify(() => scene.postings.some(row => row.payload?.action === "local-menu"
                && row.payload.sessionId === harness.currentId && row.payload.profileId === "guest"))
        }

        function test_shortcut_opens_the_current_match_and_returns_without_stopping_it() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.world = Object.assign({}, scene.world,
                {players: [{profileId: "host", name: "Ela", gamepadMenu: "available"}]})
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog !== null)

            scene.pollMinecraftMenu()
            tryCompare(scene, "minecraftMenuPollPending", false)
            verify(!dialog.opened)
            scene.toggleSessionMenuShortcut()
            tryVerify(() => scene.intent.sessionId === harness.currentId)
            scene.pollMinecraftMenu()
            tryVerify(() => dialog.opened && dialog.participantSessionId === harness.currentId
                      && dialog.selected?.id === "host")
            compare(findChild(dialog, "minecraft-edition").visible, false)
            const profiles = findChild(dialog, "minecraft-profile")
            profiles.currentIndex = 1
            dialog.loadProfile()
            tryVerify(() => dialog.selected?.id === "guest" && !!dialog.profile && !dialog.pending)

            const instance = findChild(dialog, "minecraft-local-instance")
            const join = findChild(dialog, "minecraft-local-open")
            verify(join.enabled && !instance.visible)
            compare(dialog.selectedLocalInstance.instance, "Vanilla")
            scene.world = Object.assign({}, scene.world, {version: "26.4"})
            dialog.refreshLocal()
            tryVerify(() => !join.enabled && findChild(dialog, "minecraft-no-compatible-instance").visible)
            scene.world = Object.assign({}, scene.world, {version: "26.3"})
            dialog.refreshLocal()
            tryCompare(join, "enabled", true)
            dialog.saveAvatar()
            tryVerify(() => dialog.profile.avatarEnabled)
            verify(join.enabled)
            profiles.forceActiveFocus()
            scene.menuCommands = ["down", "down", "accept"]
            scene.pollMinecraftInput()
            tryCompare(dialog, "localJoined", true)
            const joined = scene.postings.find(row => row.payload?.action === "local-join")
            compare(joined.payload.sessionId, harness.currentId)
            compare(joined.payload.profileId, "guest")
            compare(joined.payload.instance, "Vanilla")
            const participants = findChild(dialog, "minecraft-participants")
            tryVerify(() => participants.itemAt(0) && participants.itemAt(1))
            const guestAvatar = findChild(participants.itemAt(1), "minecraft-avatar-guest")
            tryCompare(guestAvatar, "status", Image.Ready)
            verify(guestAvatar.visible)
            verify(!findChild(participants.itemAt(0), "minecraft-avatar-host").visible)
            verify(findChild(participants.itemAt(0), "minecraft-gamepad-menu-host").visible)
            const gamepad = findChild(participants.itemAt(1), "minecraft-gamepad-menu-guest")
            verify(gamepad.visible)
            compare(gamepad.text, "Entrando no mundo…")
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                row.profileId === "guest" ? Object.assign({}, row, {connection: "connected"}) : row)})
            dialog.refreshLocal()
            tryVerify(() => findChild(participants.itemAt(1), "minecraft-gamepad-menu-guest")?.text
                      === "Guide abre o menu")
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                row.profileId === "guest" ? Object.assign({}, row, {gamepadGuide: false}) : row)})
            dialog.refreshLocal()
            tryVerify(() => findChild(participants.itemAt(1), "minecraft-gamepad-menu-guest")?.text
                      === "Controle conectado")
            const mode = findChild(dialog, "minecraft-live-input-mode")
            tryCompare(mode, "count", 4)
            scene.world = Object.assign({}, scene.world, {targetPlayerCount: 1})
            dialog.refreshLocal()
            tryCompare(mode, "enabled", false)
            const beforeResize = scene.postings.length
            mode.activated(2)
            compare(scene.postings.length, beforeResize)
            scene.world = Object.assign({}, scene.world, {targetPlayerCount: null})
            dialog.refreshLocal()
            tryCompare(mode, "enabled", true)
            mode.activated(2)
            tryVerify(() => dialog.localParticipant?.controlMode === "keyboard-mouse")
            const cancelPreparation = findChild(dialog, "minecraft-cancel-control-preparation")
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.map(row =>
                row.profileId === "guest" ? Object.assign({}, row, {
                    preparingControls: true, controlPreparationId: "pending-gamepad"
                }) : row)})
            dialog.refreshLocal()
            tryCompare(cancelPreparation, "visible", true)
            tryCompare(mode, "enabled", false)
            cancelPreparation.forceActiveFocus()
            dialog.navigateParticipants("accept")
            tryCompare(cancelPreparation, "visible", false)
            compare(dialog.localParticipant?.controlMode, "keyboard-mouse")
            verify(scene.postings.some(row => row.payload?.action === "local-cancel-controls"
                && row.payload.controlPreparationId === "pending-gamepad"))
            mode.currentIndex = 3
            mode.activated(3)
            tryVerify(() => dialog.message === "Toque indisponível")
            compare(mode.currentIndex, 2)
            scene.rejectTouch = false
            mode.activated(3)
            tryCompare(mode, "currentIndex", 3)
            tryVerify(() => dialog.localParticipant?.controlMode === "touch")
            dialog.localAction("local-leave")
            tryCompare(dialog, "localJoined", false)
            compare(scene.world.players.length, 1)

            scene.toggleSessionMenuShortcut()
            tryCompare(dialog, "opened", false)
            tryVerify(() => scene.postings.some(row => row.payload?.action === "local-focus"
                      && row.payload.sessionId === harness.currentId))
            verify(!scene.postings.some(row => row.payload?.action === "local-stop"))
            compare(scene.world.state, "running")
        }

        function test_compatible_instance_choice_survives_session_refresh() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.localInstances = [
                {instance: "Modificado", version: "26.3"},
                {instance: "Vanilla", version: "26.3"}
            ]
            scene.world = Object.assign({}, scene.world, {instance: "Vanilla"})
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            scene.toggleSessionMenuShortcut()
            tryVerify(() => scene.intent.sessionId === harness.currentId)
            scene.pollMinecraftMenu()
            const dialog = findChild(scene, "launcherMinecraftDialog")
            tryVerify(() => dialog.opened && dialog.selected?.id === "host")
            findChild(dialog, "minecraft-profile").currentIndex = 1
            dialog.loadProfile()
            tryVerify(() => dialog.selected?.id === "guest" && dialog.profile?.id === "guest")

            const instance = findChild(dialog, "minecraft-local-instance")
            tryCompare(instance, "visible", true)
            compare(dialog.selectedLocalInstance.instance, "Vanilla")
            instance.currentIndex = 0
            scene.world = Object.assign({}, scene.world, {message: "Atualizado"})
            dialog.refreshLocal()
            tryVerify(() => dialog.local.message === "Atualizado")
            compare(dialog.selectedLocalInstance.instance, "Modificado")
            dialog.localAction("local-join")
            tryCompare(dialog, "localJoined", true)
            compare(scene.postings.find(row => row.payload?.action === "local-join").payload.instance,
                    "Modificado")
        }

        function test_avatar_opt_in_refreshes_after_the_account_changes() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "guest", "stale-avatar"))
            const avatar = findChild(dialog, "minecraft-show-avatar")
            tryVerify(() => avatar.visible && avatar.enabled && !avatar.checked)

            scene.guestAvatarRevision = "new-guest-observation"
            scene.guestNameAfterRecovery = "Outra conta"
            avatar.clicked()
            tryVerify(() => dialog.profile?.playerName === "Outra conta" && !dialog.pending)
            verify(dialog.message.includes("A conta exibida mudou"))
            verify(!avatar.checked && !scene.guestAvatar)
            compare(scene.postings.filter(row => row.payload?.action === "avatar").length, 1)

            avatar.clicked()
            tryVerify(() => avatar.checked && scene.guestAvatar)
            const requests = scene.postings.filter(row => row.payload?.action === "avatar")
            compare(requests.length, 2)
            compare(requests[1].payload.avatarRevision, "new-guest-observation")
            dialog.close()
        }

        function test_guest_can_join_after_a_slot_opens() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            scene.world = Object.assign({}, scene.world, {
                players: [
                    {profileId: "host", name: "Ela"},
                    {profileId: "second", name: "Segundo"},
                    {profileId: "third", name: "Terceiro"},
                    {profileId: "fourth", name: "Quarto", connection: "connecting"}
                ]
            })
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "seat-test"))
            tryVerify(() => dialog.profile?.id === "host" && !dialog.pending)
            const picker = findChild(dialog, "minecraft-profile")
            picker.currentIndex = 1
            picker.activated(1)
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            const join = findChild(dialog, "minecraft-local-open")
            compare(join.text, "Partida cheia")
            verify(!join.enabled)

            scene.world = Object.assign({}, scene.world, {players: scene.world.players.slice(0, 3),
                soloPending: true})
            dialog.refreshLocal()
            tryCompare(join, "text", "Aguarde a volta a 1 jogador")
            verify(!join.enabled)
            scene.world = Object.assign({}, scene.world, {players: scene.world.players.slice(0, 1),
                soloPending: false})
            dialog.refreshLocal()
            tryCompare(join, "enabled", true)
            compare(join.text, "Entrar no mundo")
            verify(!scene.postings.some(row => row.payload?.action === "local-join"))
            join.clicked()
            tryCompare(dialog, "localJoined", true)
            compare(scene.world.sessionId, harness.currentId)
            compare(scene.world.players.length, 2)
        }

        function test_guest_download_progress_keeps_running_world_visible() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "guest", "guest-download"))
            tryVerify(() => dialog.profile?.id === "guest" && !dialog.pending)
            const status = findChild(dialog, "minecraft-local-status")
            scene.world = Object.assign({}, scene.world, {preparingProfileId: "guest",
                guestPreparationProgress: {current: 3, total: 8}})
            dialog.refreshLocal()
            tryVerify(() => status.text.includes("Baixando um pacote de controle… 37%"))
            verify(status.text.includes("Clientes abertos (1/4)"))
            scene.world = Object.assign({}, scene.world, {guestPreparationProgress: {current: 8, total: 8}})
            dialog.refreshLocal()
            tryVerify(() => status.text.includes("Verificando o pacote de controle…"))
            scene.world = Object.assign({}, scene.world, {guestJoinCancelling: true})
            dialog.refreshLocal()
            tryVerify(() => status.text.includes("Cancelando a entrada…"))
            verify(!status.text.includes("Verificando o pacote"))
        }

        function test_host_can_choose_four_players_and_return_to_one() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.profiles = [harness.host, harness.guest,
                {"id": "third", "playerName": "Dani", "accountState": "remembered"},
                {"id": "fourth", "playerName": "Bia", "accountState": "remembered"}]
            scene.world = Object.assign({}, scene.world, {
                players: [{"profileId": "host", "name": "Ela", "connection": "connected"}]
            })
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "grow-test"))
            tryVerify(() => dialog.selected?.id === "host" && !dialog.pending)
            const picker = findChild(dialog, "minecraft-player-count")
            const apply = findChild(dialog, "minecraft-apply-player-count")
            const guide = findChild(dialog, "minecraft-player-count-guide")
            const profiles = findChild(dialog, "minecraft-profile")
            verify(picker.visible && picker.enabled)
            compare(picker.currentValue, 1)
            picker.forceActiveFocus()
            dialog.navigateParticipants("left")
            compare(picker.currentValue, 4)
            dialog.navigateParticipants("down")
            dialog.navigateParticipants("accept")
            tryVerify(() => guide.visible && dialog.selected?.id === "guest" && !dialog.pending)
            verify(!scene.postings.some(row => ["local-resize", "local-join"].includes(row.payload?.action)))

            const join = findChild(dialog, "minecraft-local-open")
            for (let index = 1; index < scene.profiles.length; ++index) {
                profiles.currentIndex = index
                profiles.activated(index)
                tryVerify(() => join.visible && join.enabled)
                join.clicked()
                tryVerify(() => dialog.localPlayers.length === index + 1 && !dialog.pending)
                verify(guide.visible)
                const requests = scene.postings.filter(row => row.payload?.action === "local-join")
                compare(requests.length, index)
                compare(requests[index - 1].payload.profileId, scene.profiles[index].id)
                compare(requests[index - 1].payload.sessionId, harness.currentId)
                scene.world = Object.assign({}, scene.world, {
                    players: scene.world.players.map(player => Object.assign({}, player, {connection: "connected"}))
                })
                dialog.refreshLocal()
                tryCompare(dialog, "connectedPlayerCount", index + 1)
                compare(guide.visible, index + 1 < scene.profiles.length)
            }
            profiles.currentIndex = 0
            profiles.activated(0)
            tryVerify(() => picker.visible && picker.enabled)
            compare(picker.currentValue, 4)
            picker.forceActiveFocus()
            dialog.navigateParticipants("right")
            compare(picker.currentValue, 1)
            dialog.navigateParticipants("down")
            dialog.navigateParticipants("accept")
            tryCompare(dialog, "resizeTarget", 1)
            const resize = scene.postings.find(row => row.payload?.action === "local-resize")
            compare(resize.payload.playerCount, 1)
            compare(resize.payload.sessionId, harness.currentId)
            scene.world = Object.assign({}, scene.world, {
                "targetPlayerCount": null, "players": scene.world.players.slice(0, 1)
            })
            dialog.refreshLocal()
            tryCompare(dialog, "localPlayerCount", 1)
            compare(dialog.local.sessionId, harness.currentId)
            compare(dialog.local.state, "running")
            verify(!scene.postings.some(row => ["local-stop", "local-start"].includes(row.payload?.action)))
            dialog.close()
        }

        function test_failed_guest_is_recoverable_after_reopening_the_count_guide() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const host = {"profileId": "host", "name": "Ela", "connection": "connected"}
            scene.world = Object.assign({}, scene.world, {"players": [host]})
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "first-menu"))
            const picker = findChild(dialog, "minecraft-player-count")
            const apply = findChild(dialog, "minecraft-apply-player-count")
            const join = findChild(dialog, "minecraft-local-open")
            const guide = findChild(dialog, "minecraft-player-count-guide")
            tryVerify(() => picker.visible && picker.enabled)
            picker.currentIndex = picker.indexOfValue(2)
            apply.clicked()
            tryCompare(join, "enabled", true)
            join.clicked()
            tryVerify(() => dialog.localPlayers.length === 2 && !dialog.pending)
            dialog.close()
            tryCompare(dialog, "opened", false)

            scene.world = Object.assign({}, scene.world, {
                "players": [host], "failedProfileId": "guest",
                "message": "O cliente de Gui encerrou. Tente adicionar o perfil novamente."
            })
            verify(dialog.openParticipants(scene.world, "host", "second-menu"))
            tryVerify(() => guide.visible && dialog.selected?.id === "host" && !dialog.pending)
            const failure = findChild(dialog, "minecraft-join-failure")
            const selectFailed = findChild(dialog, "minecraft-select-failed-profile")
            tryCompare(failure, "visible", true)
            compare(failure.text, scene.world.message)
            verify(selectFailed.visible && selectFailed.enabled)
            selectFailed.forceActiveFocus()
            dialog.navigateParticipants("accept")
            tryVerify(() => dialog.selected?.id === "guest" && join.enabled)
            verify(!selectFailed.visible)
            join.clicked()
            tryVerify(() => dialog.localPlayers.length === 2 && !failure.visible)
            compare(dialog.localPlayers[0], host)

            scene.world = Object.assign({}, scene.world, {
                "players": [host, Object.assign({}, scene.world.players[1], {"connection": "connected"})]
            })
            dialog.refreshLocal()
            tryCompare(guide, "visible", false)
            const joins = scene.postings.filter(row => row.payload?.action === "local-join")
            compare(joins.length, 2)
            verify(joins.every(row => row.payload.profileId === "guest" && row.payload.sessionId === harness.currentId))
            verify(!scene.postings.some(row => ["local-stop", "local-start", "recover-profile"].includes(row.payload?.action)))
            compare(dialog.local.sessionId, harness.currentId)
            dialog.close()
        }

        function test_host_can_keep_two_players_while_cancelling_a_third() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene)
            const players = [
                {"profileId": "host", "name": "Ela", "connection": "connected"},
                {"profileId": "guest", "name": "Gui", "connection": "connected"}
            ]
            scene.profiles = [harness.host, harness.guest,
                {"id": "third", "playerName": "Dani", "accountState": "remembered"}]
            scene.world = Object.assign({}, scene.world, {
                "players": players, "preparingProfileId": "third", "joinPreparationId": harness.staleId
            })
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "cancel-third"))
            const picker = findChild(dialog, "minecraft-player-count")
            const apply = findChild(dialog, "minecraft-apply-player-count")
            tryVerify(() => picker.enabled && picker.visible)
            compare(picker.currentValue, 2)
            verify(apply.enabled)
            compare(apply.text, "Manter 2 jogadores")
            apply.forceActiveFocus()
            dialog.navigateParticipants("accept")
            tryVerify(() => dialog.local.guestJoinCancelling && !apply.enabled)
            const request = scene.postings.find(row => row.payload?.action === "local-resize")
            compare(request.payload.playerCount, 2)
            compare(request.payload.profileId, "host")
            compare(request.payload.sessionId, harness.currentId)
            scene.world = Object.assign({}, scene.world, {
                "preparingProfileId": null, "joinPreparationId": null, "guestJoinCancelling": false
            })
            dialog.refreshLocal()
            tryVerify(() => !dialog.local.preparingProfileId)
            verify(!apply.enabled)
            compare(dialog.localPlayers, players)
            verify(!scene.postings.some(row => ["local-start", "local-stop", "local-leave"].includes(row.payload?.action)))
            dialog.close()
        }

        function test_host_can_return_to_one_player_without_stopping() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            const players = [
                {"profileId": "host", "name": "Ela", "connection": "connected"},
                {"profileId": "guest", "name": "Gui", "connection": "connected"},
                {"profileId": "third", "name": "Dani", "connection": "connected"},
                {"profileId": "fourth", "name": "Bia", "connection": "connected"}
            ]
            scene.world = Object.assign({}, scene.world, {players: players})
            const dialog = findChild(scene, "launcherMinecraftDialog")
            verify(dialog.openParticipants(scene.world, "host", "solo-test"))
            tryVerify(() => dialog.selected?.id === "host" && !dialog.pending)
            const solo = findChild(dialog, "minecraft-return-to-solo")
            const picker = findChild(dialog, "minecraft-player-count")
            const apply = findChild(dialog, "minecraft-apply-player-count")
            verify(picker.visible && picker.enabled)
            compare(picker.currentValue, 4)
            picker.forceActiveFocus()
            dialog.navigateParticipants("left")
            compare(picker.currentValue, 3)
            dialog.navigateParticipants("down")
            dialog.navigateParticipants("accept")
            tryVerify(() => dialog.resizeTarget === 3 && !solo.enabled && !apply.enabled)
            const resize = scene.postings.find(row => row.payload?.action === "local-resize")
            compare(resize.payload.playerCount, 3)
            compare(resize.payload.profileId, "host")
            compare(resize.payload.sessionId, harness.currentId)
            scene.world = Object.assign({}, scene.world,
                {targetPlayerCount: null, players: players.slice(0, 3)})
            dialog.refreshLocal()
            tryVerify(() => dialog.localPlayers.length === 3 && picker.currentValue === 3 && solo.enabled)
            verify(solo.visible && solo.enabled)
            solo.clicked()
            tryVerify(() => dialog.local.soloPending && !solo.enabled)
            const request = scene.postings.find(row => row.payload?.action === "local-solo")
            compare(request.payload.profileId, "host")
            compare(request.payload.sessionId, harness.currentId)
            scene.world = Object.assign({}, scene.world, {soloPending: false, players: players.slice(0, 1)})
            dialog.refreshLocal()
            tryVerify(() => dialog.localPlayers.length === 1 && !solo.visible && dialog.opened)
            verify(!scene.postings.some(row => row.payload?.action === "local-stop"))
            compare(dialog.local.state, "running")
            dialog.close()
        }

        function test_guide_captures_before_focus_and_returns_to_its_own_profile() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.model = {"minecraftAvailable": true, "sections": [], "catalogSummary": {},
                           "focusMap": {"initial": "", "rows": [], "nodes": {}}}
            scene.loadState = "ready"
            scene.world = Object.assign({}, scene.world,
                {players: scene.world.players.concat([{profileId: "guest", name: "Gui", gamepadMenu: "available"}])})
            scene.intent = {sessionId: harness.currentId, sequence: 1, profileId: "guest"}
            const dialog = findChild(scene, "launcherMinecraftDialog")
            scene.pollMinecraftMenu()
            tryVerify(() => dialog.opened && dialog.selected?.id === "guest" && !!dialog.profile)
            tryVerify(() => scene.postings.some(row => row.path === "/session/menu/focus"))
            const capture = scene.postings.findIndex(row => row.payload?.action === "local-menu")
            const focus = scene.postings.findIndex(row => row.path === "/session/menu/focus")
            verify(capture >= 0 && capture < focus)
            const token = scene.postings[capture].payload.menuToken
            verify(!!token)
            compare(scene.postings[capture].payload.profileId, "guest")
            scene.menuCommands = ["left"]
            scene.pollMinecraftInput()
            tryVerify(() => dialog.selected?.id === "host" && !dialog.pending)
            scene.menuCommands = ["right"]
            scene.pollMinecraftInput()
            tryVerify(() => dialog.selected?.id === "guest" && !dialog.pending)
            scene.menuCommands = ["down", "accept"]
            scene.pollMinecraftInput()
            tryVerify(() => dialog.profile?.avatarEnabled === true)
            verify(scene.postings.some(row => row.payload?.action === "avatar" && row.payload.profileId === "guest"))
            scene.menuCommands = ["back", "accept"]
            scene.pollMinecraftInput()
            tryVerify(() => scene.postings.some(row => row.payload?.action === "local-focus"
                && row.payload.profileId === "guest" && row.payload.menuToken === token))
        }
    }
}
