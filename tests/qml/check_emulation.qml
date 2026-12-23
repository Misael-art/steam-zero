// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Window
import "../../src/steamzero/ui/qml"
import "readiness_fixture.js" as Fixtures

Window {
    id: harness
    visible: true
    width: 1400
    height: 900
    property int failures: 0
    property int checks: 0
    property int firstFailure: 0

    function check(condition, message) {
        checks += 1
        if (condition)
            return
        if (firstFailure === 0)
            firstFailure = checks
        failures += 1
        console.error("FAIL: " + message)
    }

    function makePage(payload, preserveInitialContext) {
        const object = pageComponent.createObject(harness, {"emulation": payload})
        check(object !== null, "Emulation.qml deve ser instanciável")
        if (object && preserveInitialContext !== true)
            object.globalManagementActive = false
        return object
    }

    function allChildren(item, result) {
        if (!item)
            return result
        const children = item.childItems !== undefined ? item.childItems : item.children
        if (!children)
            return result
        for (let index = 0; index < children.length; index++) {
            const child = children[index]
            result.push(child)
            allChildren(child, result)
        }
        return result
    }

    function itemWithObjectName(root, name, requireGeometry) {
        const children = allChildren(root, [])
        for (let index = 0; index < children.length; index++) {
            const candidate = children[index]
            if (candidate.objectName !== name)
                continue
            if (requireGeometry && (candidate.width <= 0 || candidate.height <= 0))
                continue
            let current = candidate
            let visible = true
            while (current) {
                if (current.visible === false) {
                    visible = false
                    break
                }
                current = current.parent
            }
            if (visible)
                return candidate
        }
        return null
    }

    function visibleTexts(item) {
        const texts = []
        const nodes = allChildren(item, [])
        for (let index = 0; index < nodes.length; index++) {
            const node = nodes[index]
            if (typeof node.text === "string" && node.visible)
                texts.push(node.text)
        }
        return texts
    }

    function imageSources(item) {
        const sources = []
        const nodes = allChildren(item, [])
        for (let index = 0; index < nodes.length; index++) {
            const node = nodes[index]
            if (node.fillMode === Image.PreserveAspectFit && node.source)
                sources.push(String(node.source))
        }
        return sources
    }

    function testHierarchy() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "iconKey": "switch",
                "state": "ready",
                "statusLabel": "Pronto",
                "readiness": Fixtures.medido("attention", 3, 4, {"label": "Quase pronto"}),
                "emulators": [{"id": "eden", "name": "Eden", "state": "ready", "iconAsset": "../assets/eden.svg"}],
                "games": [{"id": "0100", "name": "Jogo de teste"}],
                "runtimeProfiles": {
                    "activeScope": "handheld",
                    "observedScope": "handheld",
                    "desiredScope": null,
                    "diverged": null,
                    "autoTransition": {"supported": false, "reason": "Sem executor"},
                    "handheld": {
                        "resolution": {"width": 1280, "height": 720},
                        "renderScale": 1.0,
                        "controllers": {"activePlayers": 1, "maximumPlayers": 4},
                        "tdp": {"value": null, "source": "steam-game-profile"},
                        "fps": {"value": null, "source": "steam-game-profile"}
                    },
                    "dock": {
                        "resolution": {"width": 1920, "height": 1080},
                        "renderScale": 1.0,
                        "controllers": {"activePlayers": 2, "maximumPlayers": 4},
                        "tdp": {"value": null, "source": "steam-game-profile"},
                        "fps": {"value": null, "source": "steam-game-profile"}
                    }
                }
            }]
        }, true)
        if (!object)
            return
        check(object.globalManagementActive,
              "a central deve abrir na gestão global, não em uma plataforma")
        check(object.headerContext.id === "emulation-global",
              "o cabeçalho inicial deve representar a gestão global")
        check(object.selectedPlatform.id === "switch",
              "a seleção técnica preserva a primeira plataforma sem torná-la contexto inicial")
        check(object.readinessTone() === "amber", "o estado publicado decide a cor")
        check(object.readinessValueText() === "75%", "a proporção medida mostra o número")
        check(object.scopes.length === 5, "devem existir cinco escopos")
        check(object.areas.length === 11, "devem existir onze áreas especializadas")
        object.scopeIndex = 1
        check(object.scopeId() === "emulator", "escopo Emulador deve ser selecionável")
        check(object.contextTitle() === "Eden", "emulador deve definir o contexto")
        object.scopeIndex = 2
        check(object.contextTitle() === "Jogo de teste", "jogo deve definir o contexto")
        object.scopeIndex = 3
        check(object.contextTitle() === "Modo portátil", "escopo portátil deve ser explícito")
        check(object.scopedRuntimeProfile().resolution.width === 1280,
              "perfil portátil deve consumir a resolução publicada")
        check(object.inheritedValue("tdp", "perfil Steam/jogo").indexOf("herdado") === 0,
              "TDP sem valor observado deve ser identificado como herdado")
        object.scopeIndex = 4
        check(object.contextTitle() === "Modo dock", "escopo dock deve ser explícito")
        check(object.scopedRuntimeProfile().controllers.activePlayers === 2,
              "perfil dock deve consumir controles observados")

        object.scopeIndex = 1
        object.areaIndex = object.areaIndexById("controls")
        object.emulation = {
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "selectedScope": "global",
                "selectedArea": "overview",
                "readiness": {"percent": 80, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "eden", "name": "Eden", "state": "ready", "iconAsset": "../assets/eden.svg"}],
                "games": []
            }]
        }
        object.syncPublishedSelection()
        check(object.scopeId() === "emulator", "refresh da mesma plataforma deve preservar escopo local")
        check(object.selectedArea.id === "controls", "refresh deve preservar a área local")
        check(object.localPath("file:///tmp/keys%20de%20teste.keys") === "/tmp/keys de teste.keys",
              "URL de arquivo deve chegar ao backend como caminho local")
        object.destroy()
    }

    function testSafeFallback() {
        const object = makePage({})
        if (!object)
            return
        check(object.selectedPlatform.id === "unavailable",
              "fallback não pode escolher uma plataforma sem o catálogo")
        check(object.readinessValueText() === "—",
              "fallback não pode alegar prontidão: sem medição não há 0% nem 100%")
        check(object.readinessTone() === "muted", "fallback não recebe cor de sucesso")
        check(object.emulators.length === 0, "fallback não pode inventar emulador")
        check(object.games.length === 0, "fallback não pode inventar jogo")
        check(object.primaryAction().enabled === false, "ação sem backend deve ficar bloqueada")
        check(object.primaryAction().requiresConfirmation === true, "ação mutável deve exigir confirmação")
        object.destroy()
    }

    // Aceite instalado R0/R1 em 1280×800: padding de ScrollView reduz a viewport
    // (banda morta fixa) e texto do tema claro some sobre ciano escuro.
    function testGameDataPanelShowsDescriptiveFieldsWithSource() {
        const object = makePage({
            "platforms": [
                {"id": "nes", "name": "Nintendo Entertainment System e Famicom", "state": "ready",
                 "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                 "emulators": [],
                 "games": [
                    {"id": "smb", "path": "/roms/nes/smb.nes", "name": "Super Mario Bros.",
                     "state": "ready", "statusLabel": "NES",
                     "metadata": {"state": "available",
                        "fields": {"releaseDate": "1985-10-18", "genres": ["Platform", "Action"],
                                   "developer": "Nintendo R&D4", "description": "English description."},
                        "sources": {"releaseDate": "screenscraper", "genres": "screenscraper",
                                    "developer": "screenscraper", "description": "screenscraper"}}},
                    {"id": "blank", "path": "/roms/nes/blank.nes", "name": "Sem dados",
                     "state": "ready", "statusLabel": "NES"}
                 ]}
            ]
        })
        if (!object)
            return
        object.selectGame(object.games[0])
        const rows = object.gameMetadataRows()
        check(rows.length === 4, "quatro campos presentes devem virar quatro linhas")
        check(rows[0].key === "releaseDate" && rows[0].value === "1985", "ano vem da data de lançamento")
        check(rows[1].value === "Platform · Action", "gêneros juntam-se em uma linha")
        check(rows.every(function(row) { return row.source === "screenscraper" }),
              "cada linha deve mostrar a origem registrada")
        check(rows.every(function(row) { return row.key !== "publisher" }),
              "campo ausente não vira linha vazia")
        object.selectGame(object.games[1])
        check(object.gameMetadataRows().length === 0, "jogo sem metadado não inventa linhas")
        check(object.gameMetadata().state === "empty", "ausência de metadado é estado vazio explícito")
        object.destroy()
    }

    function testAtari2600SettingsAreScopedToTheCart() {
        const object = makePage({
            "platforms": [{
                "id": "atari-classics", "name": "Atari", "state": "ready",
                "selectedScope": "game", "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "retroarch", "name": "RetroArch", "state": "ready"}],
                "games": [
                    {"id": "2600", "name": "Cartucho 2600", "path": "/roms/cart.a26",
                     "stellaPresentation": {"selected": "pal", "choices": [{"id": "pal", "label": "PAL"}]},
                     "stellaControllers": {"ports": ["inherit", "inherit"], "choices": [
                         {"id": "inherit", "label": "Usar configuração do RetroArch"},
                         {"id": "paddles", "label": "Paddles"}
                     ]}},
                    {"id": "7800", "name": "Cartucho 7800", "path": "/roms/cart.a78"}
                ]
            }]
        })
        if (!object)
            return
        let action = null
        object.actionRequested.connect(function(request) { action = request })
        object.syncPublishedSelection()
        object.selectGame(object.games[0])
        object.gameDetailsOpen = true
        const presentation = itemWithObjectName(object, "gameAtariPresentation", false)
        const port = itemWithObjectName(object, "gameAtariDevice2", false)
        const save = itemWithObjectName(object, "gameAtariDeviceSave2", false)
        check(!!presentation && presentation.currentValue === "pal", "cartucho deve ler preset salvo")
        check(!!port && !!save, "as duas portas emuladas devem ter controles próprios")
        if (port && save) {
            port.currentIndex = 1
            check(save.enabled, "um controle novo deve poder ser salvo")
            save.clicked()
            check(action?.id === "game.atari-controller.set" && action.gameId === "2600"
                  && action.port === 2 && action.controllerId === "paddles",
                  "a alteração deve manter o jogo e a porta selecionados")
        }
        object.selectGame(object.games[1])
        check(!itemWithObjectName(object, "gameAtariPresentation", false), "Atari 7800 não usa preferências Stella")
        object.destroy()
    }

    function testGameBoyDisplayKeepsChoicesPerCartridge() {
        const object = makePage({
            "platforms": [{
                "id": "nintendo-handheld", "name": "Portáteis Nintendo", "state": "ready",
                "selectedScope": "game", "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "retroarch", "name": "RetroArch", "state": "ready"}],
                "games": [
                    {"id": "cart-gb", "name": "Cartucho de demonstração", "path": "/roms/cart.gb",
                     "gameBoyDisplay": {"selected": "original", "choices": [
                         {"id": "original", "label": "Game Boy original"},
                         {"id": "sgb-border", "label": "Super Game Boy · com borda"}
                     ]}},
                    {"id": "cart-gbc", "name": "Cartucho Color", "path": "/roms/cart.gbc",
                     "gameBoyDisplay": {"selected": "color", "choices": [
                         {"id": "color", "label": "Game Boy Color"}
                     ]}}
                ]
            }]
        })
        if (!object)
            return
        let action = null
        object.actionRequested.connect(function(request) { action = request })
        object.syncPublishedSelection()
        object.selectGame(object.games[0])
        object.gameDetailsOpen = true
        const display = itemWithObjectName(object, "gameGameBoyDisplay", false)
        const save = itemWithObjectName(object, "gameConsolePresentationSave", false)
        check(!!display && display.currentValue === "original", "o Game Boy deve ler o modelo salvo")
        if (display && save) {
            check(!save.enabled, "o modelo já salvo não deve oferecer outro salvamento")
            display.currentIndex = display.indexOfValue("sgb-border")
            check(save.enabled, "escolher a borda deve habilitar o salvamento")
            save.clicked()
            check(action?.id === "game.game-boy-display.set" && action.gameId === "cart-gb"
                  && action.presentationId === "sgb-border", "a escolha deve vincular o cartucho Game Boy")
            object.selectGame(object.games[1])
            check(display.currentValue === "color" && display.indexOfValue("sgb-border") === -1,
                  "o Game Boy Color deve reabrir seu modelo sem herdar a borda do outro cartucho")
            check(!save.enabled, "trocar de cartucho não deve criar uma alteração pendente")
        } else {
            check(false, "o Game Boy deve mostrar seleção e botão de salvamento")
        }
        object.destroy()
    }

    function testNesHdPackKeepsItsCartridgeAndExplainsNextLaunch() {
        const choices = [
            {"id": "inherit", "label": "Usar configuração do RetroArch"},
            {"id": "original", "label": "Original"},
            {"id": "enhanced", "label": "HD Pack"}
        ]
        const originalUrl = String(Qt.resolvedUrl("../../src/steamzero/ui/assets/steamzero-mark.png"))
        const enhancedUrl = String(Qt.resolvedUrl("../../src/steamzero/ui/assets/cemu.png"))
        const object = makePage({
            "platforms": [{
                "id": "nes-famicom", "name": "NES / Famicom", "state": "ready",
                "selectedScope": "game", "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "retroarch", "name": "RetroArch", "state": "ready"}],
                "games": [
                    {"id": "nes-ready", "name": "Cartucho com pacote", "path": "/roms/ready.nes",
                     "mesenHdPack": {"selected": "original", "choices": choices, "state": "ready",
                      "comparison": {"frames": "unavailable", "liveReload": false,
                       "reason": "O jogo em execução não é recarregado."}}},
                    {"id": "nes-missing", "name": "Cartucho sem pacote", "path": "/roms/missing.nes",
                     "mesenHdPack": {"selected": "enhanced", "choices": choices, "state": "missing"}},
                    {"id": "nes-observed", "name": "Cartucho com quadros", "path": "/roms/observed.nes",
                     "mesenHdPack": {"selected": "original", "choices": choices, "state": "ready",
                      "comparison": {"liveReload": false,
                       "reason": "Quadros observados em lançamentos anteriores. O jogo em execução não é recarregado.",
                       "frames": [
                           {"id": "original", "width": 256, "height": 240, "imageUrl": originalUrl,
                            "source": "observed-launch"},
                           {"id": "enhanced", "width": 512, "height": 480, "imageUrl": enhancedUrl,
                            "source": "observed-launch"}
                       ]}}}
                ]
            }]
        })
        if (!object)
            return
        let action = null
        object.actionRequested.connect(function(request) { action = request })
        object.syncPublishedSelection()
        object.selectGame(object.games[0])
        object.gameDetailsOpen = true
        const mode = itemWithObjectName(object, "gameNesHdPack", false)
        const save = itemWithObjectName(object, "gameNesHdPackSave", false)
        check(!!mode && !!save, "o NES deve mostrar o seletor de HD Pack por cartucho")
        if (mode && save) {
            check(mode.currentValue === "original" && !save.enabled,
                  "o seletor deve ler o perfil salvo")
            const comparison = itemWithObjectName(object, "gameNesHdPackComparison", false)
            check(!!comparison && comparison.visible
                  && comparison.text.indexOf("não é recarregado") >= 0,
                  "a comparação deve explicar que o jogo em execução não muda")
            const originalPane = itemWithObjectName(object, "gameNesHdPackFrame-original", true)
            const enhancedPane = itemWithObjectName(object, "gameNesHdPackFrame-enhanced", true)
            check(!!originalPane && !!enhancedPane,
                  "os dois painéis de quadro precisam aparecer sem captura")
            check(visibleTexts(originalPane).indexOf("Sem captura observada") >= 0
                  && visibleTexts(enhancedPane).indexOf("Sem captura observada") >= 0,
                  "sem par observado, cada painel diz que a captura não foi observada")
            check(imageSources(originalPane).length === 0 && imageSources(enhancedPane).length === 0,
                  "sem URI, o painel não abre uma imagem")
            mode.currentIndex = mode.indexOfValue("enhanced")
            check(save.enabled && save.text.indexOf("próximo lançamento") >= 0,
                  "o botão deve explicar quando a escolha entra em vigor")
            save.clicked()
            check(action?.id === "game.nes-hd-pack.set" && action.gameId === "nes-ready"
                  && action.presentationId === "enhanced", "o pedido deve identificar o cartucho e a opção")
            object.selectGame(object.games[1])
            check(!save.enabled && mode.currentValue === "enhanced",
                  "o pacote removido deve continuar identificado sem aceitar nova aplicação")
            mode.currentIndex = mode.indexOfValue("original")
            check(save.enabled, "o jogador deve conseguir voltar ao modo original")
            object.selectGame(object.games[2])
            check(comparison.text.indexOf("lançamentos anteriores") >= 0,
                  "os quadros observados continuam valendo só no próximo lançamento")
            const observedOriginal = itemWithObjectName(object, "gameNesHdPackFrame-original", true)
            const observedEnhanced = itemWithObjectName(object, "gameNesHdPackFrame-enhanced", true)
            const originalSources = imageSources(observedOriginal)
            const enhancedSources = imageSources(observedEnhanced)
            check(!!observedOriginal && !!observedEnhanced
                  && originalSources.length === 1 && originalSources[0].indexOf("steamzero-mark.png") >= 0
                  && enhancedSources.length === 1 && enhancedSources[0].indexOf("cemu.png") >= 0,
                  "cada painel mostra a captura do próprio modo")
            check(!!observedOriginal && !!observedEnhanced
                  && visibleTexts(observedOriginal).indexOf("Sem captura observada") < 0
                  && visibleTexts(observedEnhanced).indexOf("Sem captura observada") < 0
                  && visibleTexts(observedOriginal.parent).indexOf("256×240") >= 0
                  && visibleTexts(observedEnhanced.parent).indexOf("512×480") >= 0,
                  "as dimensões observadas substituem o aviso de captura ausente")
        }
        object.destroy()
    }

    function testSnesAudioReportsObservedTrackCount() {
        const object = makePage({
            "platforms": [{
                "id": "snes", "name": "Super Nintendo", "state": "ready",
                "selectedScope": "game", "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [],
                "games": [{
                    "id": "snes-demo", "name": "Cartucho", "path": "/roms/cart.sfc",
                    "snesMsuAudio": {"state": "detected", "trackCount": 2, "invalidTrackCount": 0}
                }]
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        object.selectGame(object.games[0])
        object.gameDetailsOpen = true
        const label = itemWithObjectName(object, "gameSnesMsuAudio", false)
        check(!!label && label.text.indexOf("2 faixa") === 0, "o SNES deve informar o total de faixas observadas")
        object.destroy()
    }

    function testPlatformPickerKeepsSelectionAcrossRefresh() {
        const payload = {
            "platforms": [
                {"id": "switch", "name": "Nintendo Switch", "state": "ready",
                 "readiness": {"percent": 80, "title": "Pronto", "blockers": []}, "emulators": [], "games": []},
                {"id": "nes", "name": "Nintendo Entertainment System e Famicom", "state": "ready",
                 "readiness": {"percent": 100, "title": "Pronto", "blockers": []}, "emulators": [], "games": []}
            ]
        }
        const object = makePage(payload)
        if (!object)
            return
        const picker = allChildren(object, []).filter(function(child) {
            return child.objectName === "platformPicker"
        })[0]
        check(picker !== undefined, "seletor de plataforma deve existir")
        if (!picker) {
            object.destroy()
            return
        }
        picker.currentIndex = 2
        picker.activated(2)
        check(object.platformIndex === 1, "escolha deve selecionar NES")
        // O refresh real passa por um payload com outra contagem antes do
        // definitivo; trocar o modelo com a mesma contagem não reproduzia.
        object.emulation = {"platforms": [payload.platforms[1]]}
        object.emulation = JSON.parse(JSON.stringify(payload))
        check(picker.currentIndex === object.platformIndex + 1,
              "após refresh o seletor deve continuar na plataforma da página, não em Gestão geral")
        object.destroy()
    }

    function testGameContentFollowsPlatformManifest() {
        const nesContent = [
            {"id": "patches", "label": "Patches", "state": "planned", "detail": "IPS/BPS/UPS"},
            {"id": "cheats", "label": "Cheats", "state": "planned", "detail": "Game Genie"},
            {"id": "saves", "label": "Saves", "state": "planned", "detail": "SRAM"},
            {"id": "achievements", "label": "RetroAchievements", "state": "planned", "detail": "hash"},
            {"id": "hdPacks", "label": "HD packs", "state": "planned", "detail": "Mesen"}
        ]
        const switchContent = [
            {"id": "updates", "label": "Updates", "state": "ready", "detail": "Title ID"},
            {"id": "dlc", "label": "DLC", "state": "ready", "detail": "Title ID"},
            {"id": "mods", "label": "Mods", "state": "ready", "detail": "Build ID"},
            {"id": "cheats", "label": "Cheats", "state": "ready", "detail": "Atmosphere"},
            {"id": "saves", "label": "Saves", "state": "ready", "detail": "backup"}
        ]
        const object = makePage({
            "platforms": [
                {"id": "nes", "name": "NES", "state": "ready", "gameContent": nesContent,
                 "readiness": {"percent": 100, "title": "Pronto", "blockers": []}, "emulators": [], "games": []},
                {"id": "switch", "name": "Nintendo Switch", "state": "ready", "gameContent": switchContent,
                 "readiness": {"percent": 100, "title": "Pronto", "blockers": []}, "emulators": [], "games": []},
                {"id": "amiga", "name": "Amiga", "state": "ready",
                 "readiness": {"percent": 100, "title": "Pronto", "blockers": []}, "emulators": [], "games": []}
            ]
        })
        if (!object)
            return
        object.platformIndex = 0
        check(!object.gameContentDeclares("mods") && !object.gameContentDeclares("dlc"),
              "NES não pode herdar updates/DLC/mods do Switch")
        check(object.gameContentRows().map(function(r) { return r.id }).join(",")
              === "patches,cheats,saves,achievements,hdPacks", "NES lista o conteúdo declarado")
        check(object.gameContentStateLabel("planned") === "Planejado", "planejado não vira ação disponível")
        object.platformIndex = 1
        check(object.gameContentDeclares("mods"), "Switch mantém os botões de mods/DLC")
        check(object.gameContentRows().map(function(r) { return r.id }).join(",") === "saves",
              "no Switch as linhas cobrem só o que não tem botão próprio")
        object.platformIndex = 2
        check(object.gameContentItems().length === 0 && object.gameContentRows().length === 0,
              "plataforma sem declaração não mostra conteúdo inventado")
        object.platformIndex = 0
        check(object.gameFeatures({}).map(function(c) { return c.content }).join(",") === "saves",
              "NES mostra só o chip de saves declarado")
        check(!object.firmwareApplies(), "NES sem requisito de firmware não mostra 'FW em análise'")
        object.platformIndex = 1
        check(object.gameFeatures({}).length === 4, "Switch mantém saves, mods, DLC e updates")
                check(object.canConvertToNsz({"format": "nsp"}) && !object.canConvertToNsz({"format": "zip"})
              && !object.canConvertToNsz({"format": "nsz"}), "conversão NSZ só para NSP")
        object.destroy()
    }

    function testInstalledViewportAndContrastRegressions() {
        const object = makePage({
            "contextLabel": "Nintendo Switch · Global",
            "platforms": [
                {"id": "switch", "name": "Nintendo Switch", "state": "ready",
                 "readiness": {"percent": 80, "title": "Pronto", "blockers": []},
                 "emulators": [], "games": []},
                {"id": "nes", "name": "Nintendo Entertainment System e Famicom",
                 "state": "ready",
                 "readiness": {"contractVersion": 2, "state": "ready", "label": "Pronto",
                     "verification": "verified", "basis": "preflight", "blockers": [],
                     "measure": {"dimension": "launch_preflight", "percent": null,
                         "absentReason": "not_measured"}},
                 "emulators": [], "games": []}
            ]
        })
        if (!object)
            return
        object.platformIndex = 1
        object.resetContext()
        check(object.headerContext.name === "Nintendo Entertainment System e Famicom",
              "contexto do cabeçalho deve seguir a plataforma selecionada")
        check(object.readinessValueText() === "Pronto",
              "estado verificado sem medição deve mostrar o rótulo, não um traço")
        const labels = allChildren(object, []).filter(function(child) {
            return child.text !== undefined && String(child.text).indexOf("Nintendo Switch ·") === 0
        })
        check(labels.length === 0, "contexto não pode ficar preso no Switch após trocar de plataforma")
        const scrolls = allChildren(object, []).filter(function(child) {
            return String(child).indexOf("ScrollView") >= 0
        })
        check(scrolls.length > 0, "página deve publicar ScrollViews")
        for (let index = 0; index < scrolls.length; index++)
            check(scrolls[index].bottomPadding < object.bottomSafeInset,
                  "inset inferior deve rolar com o conteúdo, não encolher a viewport")
        object.textColor = "#16212a"
        object.backgroundColor = "#e7ebec"
        object.surfaceColor = "#f1f4f5"
        check(object._contrastRatio(object.textColor, object.selectedRowColor()) >= 4.5,
              "nome do jogo na linha selecionada deve ser legível no tema claro")
        check(object._contrastRatio(object._contrastTextColor(object.cyanDarkColor),
                                    object.cyanDarkColor) >= 4.5,
              "texto sobre ciano escuro deve manter contraste AA no tema claro")
        // Verde escuro do tema claro sobre a tinta fixa de "pronto".
        object.greenColor = "#1f6b3a"
        const readinessLabels = allChildren(object, []).filter(function(child) {
            return ["readinessHeadline", "readinessCause", "readinessValue"]
                .indexOf(child.objectName) >= 0
        })
        check(readinessLabels.length > 0, "faixa de prontidão deve publicar seus rótulos")
        for (let index = 0; index < readinessLabels.length; index++)
            check(object._contrastRatio(readinessLabels[index].color, object.readinessSurface()) >= 4.5,
                  "rótulo " + readinessLabels[index].objectName + " deve ser legível sobre a faixa de prontidão")
        object.destroy()
    }

    function testManifestDrivenPlatformSelection() {
        const object = makePage({
            "platforms": [
                {
                    "id": "switch",
                    "name": "Nintendo Switch",
                    "shortName": "Switch",
                    "iconKey": "switch",
                    "state": "ready",
                    "readiness": {"percent": 80, "title": "Pronto", "blockers": []},
                    "areas": [
                        {"id": "overview", "label": "Visão geral", "iconKey": "view-dashboard"}
                    ],
                    "media": {"extensions": ["nsp", "xci"]},
                    "emulators": [],
                    "games": []
                },
                {
                    "id": "arcade",
                    "name": "Arcade",
                    "shortName": "Arcade",
                    "iconKey": "applications-games",
                    "state": "planned",
                    "readiness": {"percent": 0, "title": "Planejado", "blockers": []},
                    "areas": [
                        {"id": "controls", "label": "Controles especializados",
                         "iconKey": "input-gaming"}
                    ],
                    "media": {"extensions": ["zip", "chd"]},
                    "areaData": {
                        "controls": {
                            "cards": [],
                            "primaryAction": {
                                "id": "feature.planned",
                                "label": "Planejado",
                                "enabled": false,
                                "reason": "Depende do F6",
                                "requiresConfirmation": false
                            }
                        }
                    },
                    "emulators": [],
                    "games": []
                }
            ]
        })
        if (!object)
            return
        object.platformIndex = 1
        object.resetContext()
        check(object.selectedPlatform.id === "arcade",
              "seletor deve consumir a plataforma publicada")
        check(object.areas.length === 1 && object.selectedArea.id === "controls",
              "áreas devem vir do manifesto da plataforma selecionada")
        check(object.primaryAction().enabled === false
              && object.primaryAction().reason === "Depende do F6",
              "ação indisponível deve preservar a causa publicada")
        check(object.platformContentFilters()[0].indexOf("*.chd") >= 0,
              "filtro de conteúdo deve vir das extensões da plataforma")
        object.destroy()
    }

    function testGlobalManagementOpensPlatformWithoutCreatingAnotherTechnicalId() {
        const object = makePage({
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "attention",
                "technicalPlatformCount": 36,
                "editorialDestinationCount": 37,
                "editorialExperienceCount": 155,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": "Origem adicional"},
                "platformCards": [{
                    "id": "arcade", "name": "Arcade", "identity": "emulated",
                    "gameCount": 2, "state": "attention",
                    "readiness": {"percent": 45, "title": "Revisar", "detail": "Core ausente", "blockers": ["Core ausente"]},
                    "runtime": "RetroArch", "coreRequired": ["fbneo"],
                    "keysStatus": {"kind": "keys", "status": "not-required", "required": null, "installed": null, "detail": "Não requer", "blocksPlay": false},
                    "firmwareStatus": {"kind": "firmware", "status": "not-required", "required": null, "installed": null, "detail": "Não requer", "blocksPlay": false},
                    "biosStatus": null, "blocker": "Core ausente",
                    "action": {"id": "platform.open", "label": "Abrir plataforma", "enabled": true, "reason": null, "requiresConfirmation": false}
                }],
                "emulators": [], "directories": [], "mediaProviders": []
            },
            "platforms": [{
                "id": "arcade", "name": "Arcade", "shortName": "Arcade",
                "iconKey": "applications-games", "state": "attention", "statusLabel": "Revisar",
                "readiness": {"percent": 45, "title": "Revisar", "blockers": ["Core ausente"]},
                "emulators": [], "games": []
            }]
        }, true)
        if (!object)
            return
        check(object.platformChoices.length === 4
              && object.platformChoices[2].id === "minecraft"
              && object.platformChoices[3].id === "roblox",
              "o seletor inclui Minecraft e Roblox depois das plataformas técnicas")
        check(object.globalManagement.technicalPlatformCount === 36
              && object.globalManagement.editorialDestinationCount === 37,
              "contagens técnica e editorial devem permanecer distintas")
        check(object.openServicePlatform("roblox") && object.servicePlatformId === "roblox"
              && !object.globalManagementActive,
              "Roblox abre pelo seletor sem entrar no catálogo técnico")
        object.openPlatformFromGlobal("arcade")
        check(!object.servicePlatformActive && !object.globalManagementActive
              && object.selectedPlatform.id === "arcade",
              "abrir card global deve entrar apenas no escopo da plataforma")
        object.destroy()
    }

    function testGlobalInstallPanelHelpers() {
        const object = makePage({
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "attention",
                "statusLabel": "Revisar",
                "technicalPlatformCount": 1,
                "editorialDestinationCount": 2,
                "editorialExperienceCount": 0,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": ""},
                "platformCards": [{
                    "id": "wii", "name": "Wii", "identity": "emulated",
                    "gameCount": 0, "state": "attention",
                    "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                    "runtime": "Dolphin, PPSSPP, melonDS, Azahar, DuckStation",
                    "coreRequired": [],
                    "keysStatus": {"status": "not-required"},
                    "firmwareStatus": {"status": "not-required"},
                    "biosStatus": null,
                    "blocker": "o emulador desta plataforma não está instalado",
                    "action": {"id": "platform.open", "label": "Abrir plataforma", "enabled": true}
                }],
                "emulators": [
                    {"id": "dolphin", "name": "Dolphin", "state": "unavailable",
                        "installState": "not-installed", "statusLabel": "Não instalado",
                        "action": {"id": "emulator.install:dolphin", "label": "Instalar", "enabled": true}},
                    {"id": "citron", "name": "Citron", "state": "ready",
                        "installState": "installed", "statusLabel": "Instalado",
                        "action": {"id": "emulator.launch:citron", "label": "Abrir", "enabled": true}},
                    {"id": "eden", "name": "Eden", "state": "attention",
                        "installState": "degraded", "statusLabel": "Reparar",
                        "action": {"id": "emulator.repair:eden", "label": "Reparar", "enabled": true}}
                ],
                "directories": [],
                "mediaProviders": []
            },
            "platforms": [{
                "id": "wii", "name": "Wii", "state": "attention",
                "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                "emulators": [], "games": []
            }]
        }, true)
        if (!object)
            return
        const summary = object.globalEmulatorInstallSummary()
        check(summary.total === 3 && summary.installed === 1
              && summary.missing === 1 && summary.attention === 1,
              "resumo global deve separar instalados, ausentes e atenção")
        const runtime = object.formatPlatformRuntime(
            "Dolphin, PPSSPP, melonDS, Azahar, DuckStation")
        check(runtime.indexOf("Dolphin") >= 0 && runtime.indexOf("PPSSPP") >= 0,
              "runtime deve manter os dois primeiros nomes")
        check(runtime.indexOf("e mais 3") >= 0,
              "runtime longo deve colapsar o restante com contagem")
        check(object.platformMissingEmulator(object.globalManagement.platformCards[0]),
              "bloqueador de emulador ausente deve ser detectado")
        check(!object.platformMissingEmulator({"blocker": ""}),
              "card sem bloqueador não deve exigir Ver emuladores")
        object.destroy()
    }

    function testPlatformCardJourney() {
        const object = makePage({
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "attention",
                "technicalPlatformCount": 1,
                "editorialDestinationCount": 2,
                "editorialExperienceCount": 0,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": ""},
                "platformCards": [{
                    "id": "gamecube", "name": "Nintendo GameCube", "identity": "emulated",
                    "gameCount": 0, "state": "attention",
                    "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                    "runtime": "Dolphin", "coreRequired": [],
                    "keysStatus": {"status": "not-required"},
                    "firmwareStatus": {"status": "not-required"},
                    "biosStatus": null,
                    "blocker": "o emulador desta plataforma não está instalado",
                    "action": {"id": "emulator.install:dolphin", "label": "Instalar Dolphin",
                        "enabled": true, "reason": null, "requiresConfirmation": true},
                    "secondaryAction": {"id": "platform.open:gamecube",
                        "label": "Abrir plataforma", "enabled": true}
                }],
                "emulators": [], "directories": [], "mediaProviders": []
            },
            "platforms": [{
                "id": "gamecube", "name": "Nintendo GameCube", "state": "attention",
                "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                "emulators": [], "games": []
            }]
        }, true)
        if (!object)
            return
        let dispatched = null
        object.actionRequested.connect(function(action) {
            dispatched = action
        })
        const primary = itemWithObjectName(object, "emulation.platform.gamecube.primary", true)
        check(primary !== null && primary.text === "Instalar Dolphin",
              "card sem emulador deve oferecer Instalar <emulador> como primária")
        check(primary !== null && primary.Accessible.name === "Nintendo GameCube: Instalar Dolphin",
              "primária precisa de nome acessível específico do card")
        if (primary)
            primary.clicked()
        check(dispatched !== null && dispatched.id === "emulator.install:dolphin",
              "Instalar <emulador> deve despachar a ação publicada do lifecycle")
        const secondary = itemWithObjectName(object, "emulation.platform.gamecube.secondary", true)
        check(secondary !== null && secondary.text === "Abrir plataforma",
              "Instalar deve manter Abrir plataforma como secundária")
        check(secondary !== null
              && secondary.Accessible.name === "Nintendo GameCube: Abrir plataforma",
              "secundária precisa de nome acessível específico do card")
        if (secondary)
            secondary.clicked()
        check(dispatched !== null && dispatched.id === "platform.open:gamecube",
              "Abrir plataforma deve despachar o alvo da própria plataforma")
        object.destroy()
    }

    function testEmulatorRepairRowDispatchesRepairAction() {
        const object = makePage({
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "attention",
                "technicalPlatformCount": 1,
                "editorialDestinationCount": 2,
                "editorialExperienceCount": 0,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": ""},
                "platformCards": [],
                "emulators": [
                    {"id": "eden", "name": "Eden", "displayName": "Eden", "state": "attention",
                        "installState": "degraded", "statusLabel": "Reparar",
                        "action": {"id": "emulator.repair:eden", "label": "Reparar",
                            "enabled": true, "reason": null, "requiresConfirmation": true}}
                ],
                "directories": [], "mediaProviders": []
            },
            "platforms": [{
                "id": "switch", "name": "Nintendo Switch", "state": "attention",
                "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                "emulators": [], "games": []
            }]
        }, true)
        if (!object)
            return
        let component = null
        object.componentActionRequested.connect(function(candidate) {
            component = candidate
        })
        const repair = itemWithObjectName(object, "emulation.emulator.eden.action", true)
        check(repair !== null && repair.text === "Reparar",
              "linha degradada deve oferecer Reparar na gestão")
        check(repair !== null && repair.Accessible.name === "Eden: Reparar",
              "linha degradada precisa de nome acessível específico")
        if (repair)
            repair.clicked()
        check(component !== null && component.action.id === "emulator.repair:eden",
              "Reparar deve despachar a ação de reparo do lifecycle")
        object.destroy()
    }

    function testPlatformCardTransitionAfterInstall() {
        const payload = {
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "attention",
                "technicalPlatformCount": 1,
                "editorialDestinationCount": 2,
                "editorialExperienceCount": 0,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": ""},
                "platformCards": [{
                    "id": "gamecube", "name": "Nintendo GameCube", "identity": "emulated",
                    "gameCount": 0, "state": "attention",
                    "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                    "runtime": "Dolphin", "coreRequired": [],
                    "keysStatus": {"status": "not-required"},
                    "firmwareStatus": {"status": "not-required"},
                    "biosStatus": null,
                    "blocker": "o emulador desta plataforma não está instalado",
                    "action": {"id": "emulator.install:dolphin", "label": "Instalar Dolphin",
                        "enabled": true, "reason": null, "requiresConfirmation": true},
                    "secondaryAction": {"id": "platform.open:gamecube",
                        "label": "Abrir plataforma", "enabled": true}
                }],
                "emulators": [], "directories": [], "mediaProviders": []
            },
            "platforms": [{
                "id": "gamecube", "name": "Nintendo GameCube", "state": "attention",
                "readiness": {"percent": 10, "title": "Bloqueado", "blockers": []},
                "emulators": [], "games": []
            }]
        }
        const object = makePage(payload, true)
        if (!object)
            return
        object.emulation = {
            "globalManagement": {
                "id": "emulation-global",
                "name": "Gestão geral",
                "iconKey": "applications-games",
                "state": "ready",
                "technicalPlatformCount": 1,
                "editorialDestinationCount": 2,
                "editorialExperienceCount": 0,
                "editorialSource": {"id": "steam", "name": "Steam", "detail": ""},
                "platformCards": [{
                    "id": "gamecube", "name": "Nintendo GameCube", "identity": "emulated",
                    "gameCount": 0, "state": "ready",
                    "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                    "runtime": "Dolphin", "coreRequired": [],
                    "keysStatus": {"status": "not-required"},
                    "firmwareStatus": {"status": "not-required"},
                    "biosStatus": null,
                    "blocker": null,
                    "action": {"id": "platform.open:gamecube", "label": "Abrir plataforma",
                        "enabled": true, "reason": null, "requiresConfirmation": false}
                }],
                "emulators": [], "directories": [], "mediaProviders": []
            },
            "platforms": [{
                "id": "gamecube", "name": "Nintendo GameCube", "state": "ready",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [], "games": []
            }]
        }
        const primary = itemWithObjectName(object, "emulation.platform.gamecube.primary", false)
        check(primary !== null && primary.text === "Abrir plataforma",
              "após instalar, o card deve trocar o CTA para Abrir plataforma")
        check(itemWithObjectName(object, "emulation.platform.gamecube.secondary", false) === null,
              "após instalar, a ação secundária deve desaparecer")
        object.destroy()
    }

    function testPublishedPrimaryAndPlatformArtwork() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "statusLabel": "Pronto",
                "defaultEmulatorId": "citron",
                "primaryEmulator": {
                    "id": "citron", "name": "Citron", "state": "ready",
                    "statusLabel": "Instalado", "source": "configured"
                },
                "fallbackArtworkAsset": "../assets/switch.svg",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [
                    {"id": "eden", "name": "Eden", "state": "ready",
                        "installState": "installed"},
                    {"id": "citron", "name": "Citron", "state": "ready",
                        "installState": "installed"}
                ],
                "games": [{
                    "id": "fixture", "name": "Sem artwork", "platformId": "switch",
                    "fallbackArtworkUrl": "../assets/switch.svg"
                }]
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        check(object.selectedEmulator.id === "citron",
              "emulador primário publicado deve selecionar o contexto inicial")
        const primaryCard = object.overviewCards().find(function(card) {
            return card.id === "health-emulator"
        })
        check(primaryCard.statusLabel.indexOf("Citron") >= 0,
              "visão geral deve nomear o emulador primário publicado")
        check(primaryCard.statusLabel.indexOf("Padrão não definido") < 0,
              "visão geral não pode manter placeholder após receber a preferência")
        check(primaryCard.state === "ready",
              "emulador primário pronto deve produzir estado pronto no card")
        check(object.gameArtwork(object.games[0]) === "../assets/switch.svg",
              "ROM sem mídia deve usar um único fallback da própria plataforma")
        object.destroy()
    }

    function testApplicableRequirements() {
        const object = makePage({"platforms": [
            {"id": "nes-famicom", "name": "NES", "requirements": {},
             "emulators": [{"id": "retroarch", "name": "RetroArch"}],
             "games": [{"id": "nes-fixture", "name": "NES fixture", "path": "/fixture.nes",
                 "emulatorId": "retroarch", "playAction": {"id": "game.launch:nes-fixture",
                     "label": "Jogar", "enabled": false, "reason": "core ausente"}}]},
            {"id": "amiga", "name": "Amiga", "requirements": {
                "bios": {"kind": "bios", "status": "unverified", "installed": null,
                    "detail": "BIOS ainda não verificada", "blocksPlay": false}
             }, "emulators": [], "games": []}
        ]})
        if (!object)
            return
        let requests = 0
        object.actionRequested.connect(function() { requests += 1 })
        object.selectEmulator(0)
        check(requests === 0, "navegar emulador sem writer publicado não altera preferência global")
        object.selectScope(1)
        check(itemWithObjectName(object, "emulation.emulator.retroarch.keys", false) === null,
              "emulador sem requisito de keys não pode receber Keys pendentes")
        object.selectScope(2)
        object.selectGame(object.games[0])
        object.openGameArea("graphicsPerformance")
        object.selectScope(2)
        object.closeGameDetails()
        object.syncPublishedSelection()
        check(object.selectedGameId === "nes-fixture" && object.selectedEmulator.id === "retroarch",
              "retorno de ajustes conserva seleção de jogo e emulador")
        check(object.gamePlayAction(object.selectedGame).reason === "core ausente",
              "preparação pendente deve preservar motivo real e permitir voltar")
        check(object.overviewCards().every(function(card) {
            return card.id !== "health-keys" && card.id !== "health-firmware"
        }), "NES não pode receber Keys/Firmware por fallback")
        check(object.defaultCards("keysFirmware").length === 0,
              "área sem requisito não pode inventar importações")
        object.platformIndex = 1
        let bios = object.overviewCards().find(function(card) { return card.id === "health-bios" })
        check(bios !== undefined, "Amiga deve publicar BIOS no resumo")
        if (bios) {
            check(bios.state === "unverified", "BIOS desconhecida não é pronta nem ausente")
            check(object.cardActions(bios).length === 0, "não inventar writer para BIOS")
        }
        for (const status of ["missing", "ok"]) {
            object.emulation = {"platforms": [{"id": "amiga", "name": "Amiga",
                "requirements": {"bios": {"kind": "bios", "status": status,
                    "detail": status, "blocksPlay": status === "missing"}},
                "emulators": [], "games": []}]}
            object.platformIndex = 0
            bios = object.overviewCards().find(function(card) { return card.id === "health-bios" })
            check(bios && bios.state === (status === "ok" ? "ready" : "missing"),
                  "estado da BIOS deve preservar resultado do serviço: " + status)
        }
        object.emulation = {"platforms": [{"id": "playstation-3", "name": "PS3",
            "requirements": {"firmware": {"kind": "firmware", "status": "unverified",
                "detail": "Não verificado", "action": null}}, "emulators": [], "games": []}]}
        const firmware = object.overviewCards().find(function(card) {
            return card.id === "health-firmware"
        })
        check(firmware && object.cardActions(firmware).length === 0,
              "firmware sem porta não pode ganhar importação universal")
        object.destroy()
    }

    function testBackendArea() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "degraded",
                "selectedScope": "emulator",
                "selectedArea": "keysFirmware",
                "readiness": {"percent": 20, "title": "Preparação", "blockers": ["Keys"]},
                "areaData": {
                    "keysFirmware": {
                        "cards": [{
                            "title": "Firmware",
                            "state": "compatible",
                            "statusLabel": "18.0.1",
                            "detail": "Validado",
                            "count": 2
                        }],
                        "primaryAction": {
                            "id": "keys-import",
                            "label": "Importar",
                            "enabled": true,
                            "requiresConfirmation": true
                        }
                    }
                }
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        check(object.scopeId() === "emulator", "seleção de escopo publicada deve ser restaurada")
        check(object.selectedArea.id === "keysFirmware", "seleção de área publicada deve ser restaurada")
        check(object.cards().length === 1, "cards do backend devem substituir o fallback")
        check(object.cards()[0].statusLabel === "18.0.1", "status do backend deve ser preservado")
        check(object.cardMetric(object.cards()[0]) === "2", "contagem do backend deve ser apresentada")
        check(object.primaryAction().id === "keys-import", "ação versionada deve ser consumida")
        check(object.primaryAction().enabled === true, "capacidade confirmada pode liberar a ação")
        object.width = 949
        object.height = 593
        check(object.compactPrimaryActionControl.contentItem.color === object.textColor,
              "CTA primário compacto habilitado deve preservar contraste claro")
        object.destroy()
    }

    function testGameLibraryJourney() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "selectedScope": "game",
                "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "eden", "name": "Eden", "state": "ready"}],
                "games": [
                    {"id": "b", "path": "/roms/b.nsp", "name": "Zelda", "titleId": "010000000000B000", "size": 20, "format": "nsp", "state": "ready", "statusLabel": "NSP", "steamSelected": true, "steamPublished": true},
                    {"id": "a", "path": "/roms/a.nsz", "name": "Mario", "titleId": "010000000000A000", "size": 10, "format": "nsz", "state": "ready", "statusLabel": "NSZ", "coverUrl": Qt.resolvedUrl("../../src/steamzero/ui/assets/switch.svg"), "playAction": {"id": "game.launch:a", "label": "Jogar", "enabled": true}}
                ]
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        check(object.isGameLibrary(), "escopo Por jogo deve abrir a biblioteca estruturada")
        check(object.filteredGames()[0].name === "Mario", "ordenação inicial deve usar o nome")
        object.gameSearchText = "zelda"
        check(object.filteredGames().length === 1, "busca deve filtrar pelo nome")
        check(object.filteredGames()[0].id === "b", "busca deve preservar o jogo correspondente")
        object.gameSearchText = "010000000000A000"
        check(object.filteredGames()[0].id === "a", "busca deve aceitar Title ID")
        object.gameSearchText = ""
        object.setGameSort("size")
        check(object.filteredGames()[0].id === "a", "ordenação crescente deve aceitar tamanho")
        object.setGameSort("size")
        check(object.filteredGames()[0].id === "b", "segunda seleção deve inverter a ordenação")
        object.selectGame(object.games[1])
        check(object.selectedGame.id === "a", "seleção da linha deve atualizar o painel do jogo")
        check(object.compatibilityState(object.selectedGame, "eden") === "unknown",
              "compatibilidade ausente não pode ser inventada")
        object.selectedGame.compatibility = {"eden": {"state": "unknown", "build": "0.0.3", "reason": "não publicada"}}
        check(object.compatibilityDetail(object.selectedGame, "eden", "Eden").indexOf("0.0.3") >= 0,
              "compatibilidade deve publicar a build observada no detalhe")
        check(object.compatibilityLabel("menus") === "Menus",
              "compatibilidade deve preservar os estados oficiais do SharpEmu")
        object.selectedGame.contentState = "content-incomplete"
        object.selectedGame.contentReason = "param.sfo ausente"
        check(object.contentDetail(object.selectedGame).indexOf("param.sfo") >= 0,
              "card PS5 deve explicar dump incompleto")
        object.selectedGame.platformId = "playstation-5"
        object.selectedGame.sourceIdentity = {
            "sourceKind": "removable",
            "relativePath": "Demo/eboot.bin"
        }
        check(object.sourceDetail(object.selectedGame).indexOf("Origem removível") >= 0,
              "card PS5 deve mostrar o tipo da origem")
        check(object.sourceDetail(object.selectedGame).indexOf("Demo/eboot.bin") >= 0,
              "card PS5 deve mostrar somente o caminho relativo da origem")
        check(object.gamePlayAction(object.selectedGame).enabled === true,
              "Jogar deve consumir a ação publicada pelo backend")
        object.pendingEmulatorGameId = object.selectedGame.id
        object.pendingEmulatorId = "eden"
        check(object.gamePlayAction(object.selectedGame).enabled === false,
              "Jogar deve bloquear enquanto a troca de emulador não foi confirmada")
        object.cancelPendingEmulatorSelection()
        check(object.gamePlayAction(object.selectedGame).enabled === true,
              "cancelar a troca deve restaurar a ação persistida")
        check(object.steamSelectedCount() === 1, "seleção Steam deve ser contada")
        check(object.steamPublishedCount() === 1, "atalho Steam publicado deve ser contado")
        check(object.coverCount() === 1, "contagem de capas deve refletir apenas mídia publicada")
        object.width = 949
        object.height = 593
        object.selectGame(object.games[1])
        check(!object.libraryListControl.visible,
              "ajustes compactos devem substituir a lista sem sobreposição")
        check(object.gameDetailsControl.visible,
              "ajustes do jogo devem ocupar a largura handheld")
        object.gameDetailsOpen = false
        check(object.libraryListControl.visible,
              "fechar ajustes deve restaurar a biblioteca")
        object.destroy()
    }

    function testEmulatorMaintenanceListsEveryManagedEmulator() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "selectedScope": "emulator",
                "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [
                    {"id": "eden", "name": "Eden", "state": "ready", "isDefault": true, "running": true, "version": "0.0.3", "targetVersion": "0.0.3", "libraryRootCount": 1, "health": {"versionCurrent": true, "keysReady": true}},
                    {"id": "citron", "name": "Citron", "state": "ready"},
                    {"id": "ryubing", "name": "Ryubing", "state": "ready"}
                ],
                "games": []
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        check(object.emulatorMaintenanceCount === 3,
              "a aba Emulador deve exibir os três emuladores")
        check(object.emulators[0].isDefault === true,
              "emulador padrão publicado deve permanecer identificável")
        check(object.emulators[0].running === true,
              "estado em execução publicado deve permanecer identificável")
        object.destroy()
    }

    function testLibraryRootManagementIsScrollableAndTouchSafe() {
        const actions = [
            "Abrir pasta", "Varrer agora", "Auditar/higienizar",
            "Corrigir nomes", "Remover da biblioteca", "Adicionar mídia para um jogo"
        ].map(function(label, index) {
            return {
                "id": "library.root.test:" + index,
                "label": label,
                "enabled": true,
                "reason": null,
                "requiresConfirmation": index > 0
            }
        })
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "selectedScope": "global",
                "selectedArea": "media",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [],
                "games": [{"id": "game", "name": "Jogo", "state": "ready"}],
                "areaData": {
                    "media": {
                        "cards": [{
                            "id": "library-root-test",
                            "title": "Diretório de ROMs",
                            "state": "ready",
                            "statusLabel": "Acessível",
                            "detail": "~/Games/ROMs · 10 bases · última varredura agora",
                            "actions": actions
                        }],
                        "primaryAction": {
                            "id": "library.root.add",
                            "label": "Adicionar diretório",
                            "enabled": true,
                            "reason": null,
                            "requiresConfirmation": true
                        }
                    }
                }
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        const viewports = [
            {"width": 949, "height": 593},
            {"width": 1280, "height": 800}
        ]
        for (let viewportIndex = 0; viewportIndex < viewports.length; viewportIndex++) {
            object.width = viewports[viewportIndex].width
            object.height = viewports[viewportIndex].height
            check(object.contentScrollControl && object.contentScrollControl.contentItem,
                  "gestão de diretórios deve usar ScrollView real")
            check(object.contentScrollControl.contentItem.contentWidth
                  <= object.contentScrollControl.availableWidth + 1,
                  "diretórios não podem produzir overflow horizontal")
            const card = object.cardsRepeaterControl.itemAt(0)
            check(card && card.actionRepeaterControl.count === 6,
                  "cada root deve manter seis ações isoladas")
            if (card) {
                object.setActionMessage(actions[2].id, "E-TEST: auditoria recusada")
                check(object.cardActionMessage(object.cards()[0])
                      === "E-TEST: auditoria recusada",
                      "erro deve permanecer junto ao card da ação")
                for (let actionIndex = 0;
                        actionIndex < card.actionRepeaterControl.count; actionIndex++) {
                    const button = card.actionRepeaterControl.itemAt(actionIndex)
                    check(button.height >= 48 && button.width >= 120,
                          "ação de root deve manter alvo legível e 48×48")
                }
                const last = card.actionRepeaterControl.itemAt(5)
                last.forceActiveFocus(Qt.TabFocusReason)
                object.revealFocusedItem(last)
                const bottom = last.mapToItem(
                    object.contentScrollControl.contentItem, 0, last.height).y
                check(bottom <= object.contentScrollControl.contentItem.contentY
                      + object.contentScrollControl.height + 1,
                      "última ação do root deve permanecer acima da borda inferior")
            }
        }
        object.destroy()
    }

    function testResponsiveProfiles() {
        const object = makePage({})
        if (!object)
            return
        object.width = 1208
        object.height = 650
        check(object.compactLayout, "Deck deve ativar o perfil compacto")
        check(!object.showAreaSidebar, "Deck deve substituir a sub-sidebar de áreas")
        check(!object.showContextPanel, "Deck não deve disputar largura com contexto lateral")
        check(object.compactPrimaryActionControl.visible,
              "ação primária compacta deve permanecer visível")
        check(object.minimumTouchTarget >= 48,
              "ação primária compacta deve manter alvo mínimo de 48 px")

        object.width = 1656
        object.height = 950
        check(!object.compactLayout, "Full HD deve preservar o perfil desktop")
        check(object.showAreaSidebar, "Full HD deve manter navegação de áreas")
        check(object.showContextPanel, "Full HD deve aproveitar o painel contextual")

        object.width = 2296
        object.height = 950
        check(object.ultrawideLayout, "21:9 deve ativar contenção ultrawide")
        check(object.contentMaxWidth === 1400,
              "conteúdo ultrawide deve limitar-se a 1400 px")
        object.destroy()
    }

    function testPublishedStateFixtures() {
        const states = ["ready", "empty", "degraded", "offline"]
        for (let index = 0; index < states.length; ++index) {
            const state = states[index]
            const object = makePage({
                "platforms": [{
                    "id": "switch", "name": "Nintendo Switch", "state": state,
                    "statusLabel": state,
                    "readiness": {"percent": state === "ready" ? 100 : 0,
                        "title": state, "blockers": []},
                    "emulators": [], "games": []
                }]
            })
            if (!object)
                continue
            check(object.selectedPlatform.state === state,
                  "fixture " + state + " deve permanecer distinta na UI")
            check(object.stateIcon(state).length > 0,
                  "fixture " + state + " deve ter ícone não dependente apenas de cor")
            object.destroy()
        }
    }

    function testRemoteExtrasCatalogPresentation() {
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "state": "ready",
                "selectedScope": "game",
                "selectedArea": "modsCheats",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "eden", "name": "Eden", "state": "ready"}],
                "games": [{
                    "id": "game", "name": "Jogo", "titleId": "0100000000001000",
                    "state": "ready", "statusLabel": "Pronto",
                    "catalogSearchAction": {
                        "id": "extras.catalog.search:game",
                        "label": "Buscar mods e cheats",
                        "enabled": true,
                        "reason": null,
                        "requiresConfirmation": true,
                        "gameId": "game"
                    },
                    "modCandidates": [{
                        "id": "mod1", "name": "60 FPS", "source": "github:test",
                        "buildId": "A1", "matchConfidence": 1.0, "type": "performance",
                        "installAction": {
                            "id": "mod.catalog.install:mod1",
                            "label": "Preparar instalação",
                            "enabled": false,
                            "reason": "Pacote ainda não preparado",
                            "requiresConfirmation": true
                        }
                    }],
                    "cheatCandidates": [{
                        "id": "cheat1", "name": "Vida infinita", "source": "nsecm:test",
                        "buildId": "B2", "matchConfidence": 1.0, "type": "infinite",
                        "codeCount": 1,
                        "installAction": {
                            "id": "cheat.catalog.install:cheat1",
                            "label": "Instalar cheat",
                            "enabled": true,
                            "reason": null,
                            "requiresConfirmation": true
                        }
                    }],
                    "mods": [],
                    "cheats": []
                }],
                "areaData": {"modsCheats": {"cards": [], "primaryAction": null}}
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        const cards = object.cards()
        check(cards.some(function(card) { return card.id === "extras-catalog-search" }),
              "área por jogo deve publicar a busca nos catálogos")
        const modCard = cards.find(function(card) { return card.id === "catalog-mod-mod1" })
        check(modCard.actions[0].enabled === false,
              "mod remoto sem pacote preparado deve permanecer bloqueado")
        const cheatCard = cards.find(function(card) {
            return card.id === "catalog-cheat-cheat1"
        })
        check(cheatCard.actions[0].enabled === true,
              "cheat remoto validado deve expor instalação confirmável")
        object.destroy()
    }

    function testLargeLibraryUsesBoundedWindow() {
        const games = []
        for (let index = 0; index < 1000; index++) {
            games.push({
                "id": "game-" + index,
                "path": "/roms/game-" + index + ".nsp",
                "name": "Jogo " + index,
                "format": "nsp",
                "state": "ready",
                "statusLabel": "Pronto"
            })
        }
        const object = makePage({
            "platforms": [{
                "id": "switch",
                "name": "Nintendo Switch",
                "iconKey": "switch",
                "state": "ready",
                "selectedScope": "game",
                "selectedArea": "overview",
                "readiness": {"percent": 100, "title": "Pronto", "blockers": []},
                "emulators": [{"id": "eden", "name": "Eden", "state": "ready"}],
                "games": games
            }]
        })
        if (!object)
            return
        object.syncPublishedSelection()
        check(object.filteredGameRows.length === 1000,
              "a busca deve preservar os mil jogos")
        check(object.visibleGameRows.length === 60,
              "a janela inicial deve limitar os dados visíveis")
        check(object.renderedGameCount <= 60,
              "a biblioteca não deve instanciar delegates fora da janela")
        object.growGameWindow()
        check(object.visibleGameRows.length === 120,
              "o crescimento explícito deve ampliar a janela incrementalmente")
        object.destroy()
    }

    Component {
        id: pageComponent
        Emulation {
            width: 1360
            height: 820
            backgroundColor: "#071019"
            sidebarColor: "#09131d"
            surfaceColor: "#0d1924"
            raisedColor: "#122131"
            borderColor: "#2a3a49"
            textColor: "#f2f6fb"
            mutedColor: "#9eabba"
            cyanColor: "#13bdf2"
            cyanDarkColor: "#0a5f85"
            greenColor: "#59d35d"
            amberColor: "#ff9f1a"
            redColor: "#ff6b73"
        }
    }

    Timer {
        // Wait for deferred destruction of each fixture before creating the next one.
        interval: 1
        repeat: true
        running: true
        readonly property int splitIndex: 13
        readonly property bool firstBatch: Qt.application.arguments.includes("--emulation-suite=1")
        readonly property bool secondBatch: Qt.application.arguments.includes("--emulation-suite=2")
        property int nextCase: secondBatch ? splitIndex : 0
        readonly property var cases: [
            testHierarchy,
            testSafeFallback,
            testManifestDrivenPlatformSelection,
            testInstalledViewportAndContrastRegressions,
            testGameDataPanelShowsDescriptiveFieldsWithSource,
            testAtari2600SettingsAreScopedToTheCart,
            testGameBoyDisplayKeepsChoicesPerCartridge,
            testNesHdPackKeepsItsCartridgeAndExplainsNextLaunch,
            testSnesAudioReportsObservedTrackCount,
            testPlatformPickerKeepsSelectionAcrossRefresh,
            testGameContentFollowsPlatformManifest,
            testGlobalManagementOpensPlatformWithoutCreatingAnotherTechnicalId,
            testGlobalInstallPanelHelpers,
            testPlatformCardJourney,
            testEmulatorRepairRowDispatchesRepairAction,
            testPublishedPrimaryAndPlatformArtwork,
            testApplicableRequirements,
            testBackendArea,
            testGameLibraryJourney,
            testEmulatorMaintenanceListsEveryManagedEmulator,
            testLibraryRootManagementIsScrollableAndTouchSafe,
            testResponsiveProfiles,
            testPublishedStateFixtures,
            testRemoteExtrasCatalogPresentation,
            testLargeLibraryUsesBoundedWindow,
            testPlatformCardTransitionAfterInstall
        ]
        onTriggered: {
            if (nextCase < (firstBatch ? splitIndex : cases.length)) {
                const runCase = cases[nextCase++]
                runCase()
                return
            }
            stop()
            if (failures === 0)
                console.log("PASS: hierarquia, fallback seguro e contrato de áreas")
            Qt.exit(failures === 0 ? 0 : firstFailure)
        }
    }
}
