// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Prévia da cena compilada de um tema instalado.
//
// Os seletores não são refinamento estético: a proporção carrega a GEOMETRIA e
// o esquema de cor carrega as variáveis de fundo. Medido no xmb-menu, compilar
// sem escolhê-los deixava 2 de 27 elementos posicionados — a cena existia e não
// desenhava. Esconder essas dimensões faria o usuário ver uma tela vazia sem
// nenhuma pista do porquê.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: preview

    property var requestAction: function(_id, _payload, _cb, _ecb) {}
    property string themeId: ""
    property bool importedScene: false
    property int importedRequestGeneration: 0
    property color surfaceColor: "#0d1924"
    property color borderColor: "#2a3a49"
    property color textColor: "#f2f6fb"
    property color mutedColor: "#9eabba"
    property color focusColor: "#13bdf2"
    // Em fullscreen a cena é uma superfície de apresentação, não um painel de
    // diagnóstico. Os mesmos dados e o mesmo SceneEsdeView são usados; só o
    // chrome de seleção e fidelidade fica fora do caminho visual.
    property bool immersive: false
    property bool mediaMuted: true

    property var rendered: null
    // Um consumidor de Jornada pode fornecer o read model já filtrado pela
    // operação pública da jornada. A cena continua compilada pelo Engine; este
    // override só escolhe os dados declarativos que o SceneEsdeView desenha.
    property var runtimeModelOverride: null
    property var selections: ({})
    property string errorText: ""
    property bool loading: false
    property bool selectionDefaultsApplied: false
    property string viewId: "gamelist"
    property string systemId: "snes"
    property bool reducedMotion: false
    property bool highContrast: false
    signal gameFocused(string gameId)
    signal gameActivated(string gameId)

    readonly property var views: rendered && rendered.scene ? rendered.scene.views : []
    readonly property var currentView: {
        for (let i = 0; i < views.length; ++i) {
            if (views[i].id === preview.viewId)
                return views[i]
        }
        return views.length ? views[0] : null
    }
    readonly property var runtimeModel: rendered && rendered.runtimeModel
        ? (preview.runtimeModelOverride && typeof preview.runtimeModelOverride === "object"
            ? preview.runtimeModelOverride : rendered.runtimeModel)
        : (preview.runtimeModelOverride && typeof preview.runtimeModelOverride === "object"
            ? preview.runtimeModelOverride : ({}))

    // Um seletor vazio parece controle quebrado. O rótulo diz qual dimensão é,
    // e a ausência de escolha ganha nome em vez de virar espaço em branco.
    function labelFor(label, value, dimension) {
        if (value)
            return label + ": " + value
        // A engine resolve a dimensão não escolhida para o padrão que o tema
        // declara; dizer qual é evita um "padrão" que ninguém sabe o que vale.
        const defaults = rendered && rendered.selection && rendered.selection.themeDefault
            ? rendered.selection.themeDefault : ({})
        return label + ": " + (defaults[dimension]
            ? qsTr("padrão do tema (%1)").arg(defaults[dimension]) : qsTr("padrão do tema"))
    }

    function optionsFor(dimension) {
        // "" é a ausência de escolha, e precisa ser oferecida: um tema pode não
        // declarar a dimensão, e forçar uma escolha inventaria seleção.
        const declared = selections && selections[dimension] ? selections[dimension] : []
        return [""].concat(declared)
    }

    function selectionBoxes() {
        return [aspectBox, colorBox, fontBox, variantBox]
    }

    function applyFirstSelections() {
        const boxes = preview.selectionBoxes()
        let changed = false
        for (let i = 0; i < boxes.length; ++i) {
            const box = boxes[i]
            if (box.model && box.model.length > 1 && box.currentIndex < 1) {
                box.currentIndex = 1
                changed = true
            }
        }
        preview.selectionDefaultsApplied = true
        return changed
    }

    // Prévia usa dados sintéticos isolados por padrão; só um consumidor de
    // runtime, com ação explícita, desliga isto.
    property bool synthetic: true

    function render() {
        if (!themeId)
            return
        if (preview.importedScene) {
            const generation = ++preview.importedRequestGeneration
            preview.rendered = null
            preview.loading = true
            preview.errorText = ""
            const dispatched = preview.requestAction("theme.scene.render-imported",
                {sceneId: preview.themeId, synthetic: true}, function(result) {
                    if (generation !== preview.importedRequestGeneration)
                        return
                    preview.loading = false
                    preview.rendered = result
                }, function(error) {
                    if (generation !== preview.importedRequestGeneration)
                        return
                    preview.loading = false
                    preview.errorText = String((error && error.detail) || error || qsTr("Falha ao abrir a cena"))
                })
            if (dispatched === false && preview.loading) {
                preview.loading = false
                preview.errorText = qsTr("Aguarde a leitura anterior e tente novamente.")
            }
            return
        }
        preview.loading = true
        preview.errorText = ""
        preview.requestAction("theme.scene.render", {
            "themeId": preview.themeId,
            "systemId": preview.systemId,
            "aspectRatio": aspectBox.currentValue || "",
            "colorScheme": colorBox.currentValue || "",
            "fontSize": fontBox.currentValue || "",
            "variant": variantBox.currentValue || "",
            // Preview nunca lê a biblioteca real: dados sintéticos isolados.
            "synthetic": preview.synthetic
        }, function(result) {
            preview.loading = false
            preview.rendered = result
            if (result && result.selections)
                preview.selections = result.selections
            if (preview.immersive && !preview.selectionDefaultsApplied
                    && preview.applyFirstSelections()) {
                // A proporção costuma carregar toda a geometria do ES-DE. A
                // primeira resposta enumera as opções; a segunda materializa
                // a escolha real antes de mostrar a cena ao usuário.
                Qt.callLater(function() { preview.render() })
                return
            }
            Qt.callLater(function() { sceneView.resetFocus() })
        }, function(error) {
            preview.loading = false
            // A prévia anterior permanece: sumir com ela esconderia o que já
            // havia funcionado e faria o erro parecer estado vazio.
            preview.errorText = error && error.detail ? String(error.detail) : qsTr("falhou")
        })
    }

    onThemeIdChanged: {
        preview.selectionDefaultsApplied = false
        if (preview.importedScene) {
            ++preview.importedRequestGeneration
            preview.rendered = null
            preview.errorText = ""
            preview.loading = false
        } else if (preview.themeId)
            Qt.callLater(preview.render)
    }

    onImmersiveChanged: {
        preview.selectionDefaultsApplied = false
        if (preview.immersive && preview.themeId)
            Qt.callLater(preview.render)
    }

    Component.onCompleted: if (preview.themeId && !preview.importedScene) preview.render()

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        // Flow, não RowLayout: com o padrão do tema escrito no rótulo a linha
        // passa da largura do painel compacto, e uma linha que não quebra
        // empurrava a cena para fora do diálogo.
        Flow {
            id: previewControls
            objectName: "previewControls"
            visible: !preview.immersive && !preview.importedScene
            Layout.fillWidth: true
            spacing: 8

            SteamComboBox {
                id: aspectBox
                objectName: "aspectRatioBox"
                height: Math.max(48, implicitHeight)
                width: Math.min(previewControls.width, Math.max(130, implicitWidth))
                model: preview.optionsFor("aspectRatio")
                displayText: preview.labelFor(qsTr("Proporção"), currentValue, "aspectRatio")
                Accessible.name: qsTr("Proporção de tela")
                onActivated: preview.render()
            }
            SteamComboBox {
                id: colorBox
                objectName: "colorSchemeBox"
                height: Math.max(48, implicitHeight)
                width: Math.min(previewControls.width, Math.max(150, implicitWidth))
                model: preview.optionsFor("colorScheme")
                displayText: preview.labelFor(qsTr("Cor"), currentValue, "colorScheme")
                Accessible.name: qsTr("Esquema de cor")
                onActivated: preview.render()
            }
            SteamComboBox {
                id: fontBox
                objectName: "fontSizeBox"
                height: Math.max(48, implicitHeight)
                width: Math.min(previewControls.width, Math.max(120, implicitWidth))
                model: preview.optionsFor("fontSize")
                displayText: preview.labelFor(qsTr("Fonte"), currentValue, "fontSize")
                Accessible.name: qsTr("Tamanho de fonte")
                onActivated: preview.render()
            }
            SteamComboBox {
                id: variantBox
                objectName: "variantBox"
                height: Math.max(48, implicitHeight)
                width: Math.min(previewControls.width, Math.max(180, implicitWidth))
                model: preview.optionsFor("variant")
                displayText: preview.labelFor(qsTr("Variante"), currentValue, "variant")
                Accessible.name: qsTr("Variante")
                onActivated: preview.render()
            }
            SteamComboBox {
                id: viewBox
                objectName: "viewBox"
                height: Math.max(48, implicitHeight)
                width: Math.min(previewControls.width, Math.max(130, implicitWidth))
                model: ["system", "gamelist", "menu"]
                currentIndex: 1
                Accessible.name: qsTr("View do tema")
                onActivated: preview.viewId = currentValue
            }
        }

        Label {
            objectName: "previewError"
            textFormat: Text.PlainText
            visible: preview.errorText !== ""
            text: preview.errorText
            color: "#ff6b73"
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#000000"
            border.color: preview.borderColor
            border.width: 1
            clip: true

            SceneEsdeView {
                id: sceneView
                objectName: "sceneView"
                anchors.fill: parent
                anchors.margins: 1
                visible: preview.currentView !== null
                viewData: preview.currentView ? preview.currentView : ({"id": "", "elements": []})
                runtimeModel: preview.runtimeModel
                mediaMuted: preview.mediaMuted
                interactive: true
                focusColor: preview.focusColor
                reducedMotion: preview.reducedMotion
                highContrast: preview.highContrast
                onItemFocused: function(itemId) { preview.gameFocused(itemId) }
                onItemActivated: function(itemId) { preview.gameActivated(itemId) }
                Accessible.name: qsTr("Cena do tema, use as setas para navegar")
            }

            Label {
                anchors.centerIn: parent
                visible: preview.loading
                text: qsTr("compilando…")
                color: preview.mutedColor
            }
        }

        Label {
            objectName: "focusHint"
            Layout.fillWidth: true
            visible: sceneView.focusableElements.length > 0
            color: preview.focusColor
            text: qsTr("Foco na cena: %1 · setas navegam · Enter/Space ativam")
                .arg(sceneView.currentFocusId || qsTr("nenhum elemento"))
            Accessible.name: text
        }

        // A distinção entre COMPILADO e DESENHADO fica na tela porque confundir
        // as duas foi o que produziu um relatório de 95% de fidelidade para uma
        // cena que não desenhava nada.
        Label {
            objectName: "fidelityLine"
            Layout.fillWidth: true
            visible: !preview.immersive
            wrapMode: Text.WordWrap
            color: preview.mutedColor
            text: {
                if (!preview.rendered)
                    return ""
                const total = preview.currentView ? preview.currentView.elements.length : 0
                return qsTr("%1 de %2 elementos desenhados nesta view · %3 assets resolvidos")
                    .arg(sceneView.renderedCount).arg(total)
                    .arg(preview.rendered.assets ? preview.rendered.assets.resolved : 0)
            }
        }

        Label {
            objectName: "notDrawnLine"
            Layout.fillWidth: true
            visible: !preview.immersive
                && (sceneView.notDrawn.length > 0 || sceneView.unsupportedTimelines.length > 0)
            wrapMode: Text.WordWrap
            color: preview.mutedColor
            text: {
                const counts = {}
                for (let i = 0; i < sceneView.notDrawn.length; ++i) {
                    const reason = sceneView.notDrawn[i].reason
                    counts[reason] = (counts[reason] || 0) + 1
                }
                const reasons = []
                for (const reason in counts)
                    reasons.push(counts[reason] + "× " + reason)
                const lines = []
                if (reasons.length)
                    lines.push(qsTr("Não desenhados: ") + reasons.join(" · "))
                if (sceneView.unsupportedTimelines.length)
                    lines.push(qsTr("Animações sem suporte nesta cena: %1")
                        .arg(sceneView.unsupportedTimelines.length))
                return lines.join("\n")
            }
        }
    }
}
