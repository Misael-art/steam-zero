// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Máscara de forma para uma camada da Cena, aplicada ao conteúdo passado em
// `source` (o conteúdo fica oculto e o efeito o desenha). A forma vem da
// receita declarativa da camada; o master não é alterado. Mesmo padrão de máscara do ReflectionLayer.
import QtQuick
import QtQuick.Effects

MultiEffect {
    id: effect
    // Definidos por quem carrega o efeito (Loader irmão do conteúdo).
    property string shape: "none"
    property real radius: 0

    maskEnabled: shape !== "none"
    maskThresholdMin: 0.5
    maskSpreadAtMin: 1.0
    maskSource: ShaderEffectSource {
        sourceItem: shapeItem
        hideSource: true
    }

    Item {
        id: shapeItem
        width: effect.width
        height: effect.height
        layer.enabled: true

        Rectangle {
            anchors.fill: parent
            visible: effect.shape === "rounded"
            radius: effect.radius * Math.min(width, height)
            color: "white"
            antialiasing: true
        }
        Rectangle {
            id: disc
            readonly property real side: Math.max(1, Math.min(shapeItem.width, shapeItem.height))
            visible: effect.shape === "ellipse"
            width: side
            height: side
            radius: side / 2
            color: "white"
            antialiasing: true
            transform: Scale {
                xScale: shapeItem.width / disc.side
                yScale: shapeItem.height / disc.side
            }
        }
    }
}
