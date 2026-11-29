// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: effectsDialog
    objectName: "sceneEffectsDialog"
    required property var definitions
    required property var effects
    property bool busy: false
    property string errorMessage: ""
    signal changed(var effects)

    modal: true
    title: qsTr("Efeitos da camada")
    padding: 14
    background: Rectangle {
        radius: 10
        color: effectsDialog.palette.window
        border.color: effectsDialog.palette.mid
    }
    header: Label {
        text: effectsDialog.title
        leftPadding: effectsDialog.padding
        topPadding: effectsDialog.padding
        bottomPadding: 6
        color: effectsDialog.palette.windowText
        font.pixelSize: 20
        font.bold: true
    }
    footer: DialogButtonBox {
        Button { text: qsTr("Fechar"); DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        onRejected: effectsDialog.close()
    }

    function labelFor(effect) {
        switch (effect) {
        case "contrast": return qsTr("Contraste")
        case "blur": return qsTr("Desfoque")
        case "colorize": return qsTr("Colorização")
        case "opacity": return qsTr("Opacidade")
        default: return effect
        }
    }

    function editParameter(index, name, value) {
        const next = Array.from(effects)
        next[index] = Object.assign({}, next[index])
        next[index][name] = value
        changed(next)
    }

    readonly property var available: Object.keys(definitions).filter(function(type) {
        return !Array.from(effects).some(function(node) { return node.type === type })
    })

    contentItem: ColumnLayout {
        spacing: 10
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: qsTr("A foto original permanece intacta. O motor aplica estes efeitos à camada.")
        }
        RowLayout {
            ComboBox {
                id: effectChoice
                objectName: "sceneEffectChoice"
                Layout.fillWidth: true
                model: effectsDialog.available.map(function(type) { return effectsDialog.labelFor(type) })
                Accessible.name: qsTr("Tipo de efeito")
                enabled: count > 0 && !effectsDialog.busy
            }
            Button {
                objectName: "sceneEffectAdd"
                text: qsTr("Adicionar")
                enabled: effectChoice.currentIndex >= 0 && !effectsDialog.busy
                onClicked: {
                    const next = Array.from(effectsDialog.effects)
                    next.push({type: effectsDialog.available[effectChoice.currentIndex]})
                    effectsDialog.changed(next)
                }
            }
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: 8
                Repeater {
                    model: Array.from(effectsDialog.effects)
                    delegate: GroupBox {
                        id: node
                        required property var modelData
                        required property int index
                        title: effectsDialog.labelFor(modelData.type)
                        Layout.fillWidth: true
                        readonly property var parameters: effectsDialog.definitions[modelData.type]
                        ColumnLayout {
                            anchors.fill: parent
                            Repeater {
                                model: Object.keys(node.parameters)
                                delegate: RowLayout {
                                    id: parameter
                                    required property string modelData
                                    readonly property var rule: node.parameters[modelData]
                                    readonly property real current: Number(node.modelData[modelData])
                                    Layout.fillWidth: true
                                    Label {
                                        Layout.preferredWidth: 90
                                        text: parameter.modelData === "color" ? qsTr("Cor")
                                            : parameter.modelData === "radius" ? qsTr("Raio") : qsTr("Intensidade")
                                    }
                                    Slider {
                                        objectName: "sceneEffectValue-" + node.modelData.type
                                        Layout.fillWidth: true
                                        visible: parameter.rule.kind === "number"
                                        from: visible ? parameter.rule.minimum : 0
                                        to: visible ? parameter.rule.maximum : 1
                                        stepSize: visible ? parameter.rule.step : 0.05
                                        value: visible ? parameter.current : 0
                                        enabled: !effectsDialog.busy
                                        Accessible.name: qsTr("Valor do efeito")
                                        onMoved: if (!pressed && value !== parameter.current)
                                            effectsDialog.editParameter(node.index, parameter.modelData, value)
                                        onPressedChanged: if (!pressed && value !== parameter.current)
                                            effectsDialog.editParameter(node.index, parameter.modelData, value)
                                    }
                                    Label {
                                        visible: parameter.rule.kind === "number"
                                        text: parameter.modelData === "radius" ? qsTr("%1 px").arg(parameter.current)
                                            : qsTr("%1%").arg(Math.round(parameter.current * 100))
                                    }
                                    TextField {
                                        visible: parameter.rule.kind === "color"
                                        Layout.fillWidth: true
                                        text: visible ? String(node.modelData[parameter.modelData]) : ""
                                        enabled: !effectsDialog.busy
                                        Accessible.name: qsTr("Cor hexadecimal")
                                        validator: RegularExpressionValidator { regularExpression: /#?[0-9a-fA-F]{6}/ }
                                        onAccepted: effectsDialog.editParameter(node.index, parameter.modelData,
                                            text.startsWith("#") ? text : "#" + text)
                                    }
                                }
                            }
                            Button {
                                objectName: "sceneEffectRemove-" + node.modelData.type
                                text: qsTr("Remover efeito")
                                enabled: !effectsDialog.busy
                                onClicked: {
                                    const next = Array.from(effectsDialog.effects)
                                    next.splice(node.index, 1)
                                    effectsDialog.changed(next)
                                }
                            }
                        }
                    }
                }
                Label { visible: effectsDialog.effects.length === 0; text: qsTr("Nenhum efeito adicional") }
            }
        }
        Label {
            Layout.fillWidth: true
            visible: effectsDialog.errorMessage !== ""
            wrapMode: Text.WordWrap
            color: effectsDialog.palette.brightText
            text: effectsDialog.errorMessage
        }
    }
}
