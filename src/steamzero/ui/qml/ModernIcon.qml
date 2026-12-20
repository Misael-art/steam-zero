// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

Canvas {
    id: icon

    property string iconName: "dialog-information"
    property color iconColor: "#9eabba"
    property real strokeWidth: Math.max(1.6, width / 12)

    implicitWidth: 22
    implicitHeight: 22
    Accessible.role: Accessible.Graphic
    Accessible.name: iconName

    onIconNameChanged: requestPaint()
    onIconColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    function roundedRect(context, x, y, width, height, radius) {
        context.beginPath()
        context.moveTo(x + radius, y)
        context.lineTo(x + width - radius, y)
        context.quadraticCurveTo(x + width, y, x + width, y + radius)
        context.lineTo(x + width, y + height - radius)
        context.quadraticCurveTo(x + width, y + height, x + width - radius, y + height)
        context.lineTo(x + radius, y + height)
        context.quadraticCurveTo(x, y + height, x, y + height - radius)
        context.lineTo(x, y + radius)
        context.quadraticCurveTo(x, y, x + radius, y)
        context.stroke()
    }

    onPaint: {
        const context = getContext("2d")
        const w = width
        const h = height
        const cx = w / 2
        const cy = h / 2
        context.reset()
        context.clearRect(0, 0, w, h)
        context.strokeStyle = iconColor
        context.fillStyle = iconColor
        context.lineWidth = strokeWidth
        context.lineCap = "round"
        context.lineJoin = "round"

        if (iconName.startsWith("align-")) {
            const edge = iconName.slice(6)
            if (["top", "bottom", "vcenter"].includes(edge)) {
                context.translate(w, 0)
                context.rotate(Math.PI / 2)
            }
            const offset = ["right", "bottom"].includes(edge) ? 1
                : ["left", "top"].includes(edge) ? 0 : 0.5
            for (const [y, length] of [[0.25, 0.78], [0.60, 0.48]])
                context.fillRect(w * (0.11 + (0.78 - length) * offset), h * y, w * length, h * 0.15)
            const x = w * (0.11 + 0.78 * offset)
            context.beginPath()
            context.moveTo(x, h * 0.1)
            context.lineTo(x, h * 0.9)
            context.stroke()
        } else if (iconName === "edit-copy" || iconName === "edit-duplicate") {
            roundedRect(context, w * 0.34, h * 0.34, w * 0.54, h * 0.54, w * 0.08)
            context.beginPath()
            context.moveTo(w * 0.12, h * 0.64)
            context.lineTo(w * 0.12, h * 0.12)
            context.lineTo(w * 0.64, h * 0.12)
            if (iconName === "edit-duplicate") {
                context.moveTo(w * 0.61, h * 0.49)
                context.lineTo(w * 0.61, h * 0.73)
                context.moveTo(w * 0.49, h * 0.61)
                context.lineTo(w * 0.73, h * 0.61)
            }
            context.stroke()
        } else if (iconName === "edit-paste") {
            roundedRect(context, w * 0.18, h * 0.19, w * 0.64, h * 0.70, w * 0.08)
            context.fillRect(w * 0.33, h * 0.08, w * 0.34, h * 0.22)
        } else if (iconName === "edit-delete") {
            context.fillRect(w * 0.35, h * 0.1, w * 0.3, h * 0.14)
            context.fillRect(w * 0.1, h * 0.23, w * 0.8, h * 0.09)
            roundedRect(context, w * 0.22, h * 0.3, w * 0.56, h * 0.58, w * 0.06)
        } else if (iconName === "document-revert") {
            context.beginPath()
            context.arc(cx, cy, w * 0.36, Math.PI, Math.PI * 0.78)
            context.moveTo(w * 0.14, h * 0.24)
            context.lineTo(w * 0.14, cy)
            context.lineTo(w * 0.36, cy)
            context.moveTo(cx, h * 0.3)
            context.lineTo(cx, cy)
            context.lineTo(w * 0.64, h * 0.6)
            context.stroke()
        } else if (iconName === "flip-horizontal" || iconName === "flip-vertical") {
            context.translate(cx, cy)
            if (iconName === "flip-vertical") context.rotate(Math.PI / 2)
            context.beginPath()
            context.moveTo(0, -h * 0.42)
            context.lineTo(0, h * 0.42)
            for (const side of [-1, 1]) {
                context.moveTo(side * w * 0.15, -h * 0.28)
                context.lineTo(side * w * 0.41, h * 0.28)
                context.lineTo(side * w * 0.15, h * 0.28)
                context.closePath()
            }
            context.stroke()
        } else if (iconName === "rotate") {
            context.beginPath()
            context.arc(cx, cy, w * 0.34, 0, Math.PI * 1.8)
            context.lineTo(w * 0.78, h * 0.09)
            context.moveTo(w * 0.78, h * 0.30)
            context.lineTo(w * 0.57, h * 0.30)
            context.stroke()
        } else if (iconName === "edit-undo" || iconName === "edit-redo") {
            if (iconName === "edit-redo") {
                context.translate(w, 0)
                context.scale(-1, 1)
            }
            context.beginPath()
            context.moveTo(w * 0.38, h * 0.12)
            context.lineTo(w * 0.12, h * 0.38)
            context.lineTo(w * 0.38, h * 0.64)
            context.moveTo(w * 0.12, h * 0.38)
            context.lineTo(w * 0.58, h * 0.38)
            context.quadraticCurveTo(w * 0.87, h * 0.38, w * 0.87, h * 0.81)
            context.stroke()
        } else if (iconName === "insert-text") {
            context.beginPath()
            context.moveTo(w * 0.15, h * 0.32)
            context.lineTo(w * 0.15, h * 0.16)
            context.lineTo(w * 0.85, h * 0.16)
            context.lineTo(w * 0.85, h * 0.32)
            context.moveTo(cx, h * 0.16)
            context.lineTo(cx, h * 0.84)
            context.moveTo(w * 0.33, h * 0.84)
            context.lineTo(w * 0.67, h * 0.84)
            context.stroke()
        } else if (iconName === "window-close") {
            context.beginPath()
            context.moveTo(w * 0.2, h * 0.2)
            context.lineTo(w * 0.8, h * 0.8)
            context.moveTo(w * 0.8, h * 0.2)
            context.lineTo(w * 0.2, h * 0.8)
            context.stroke()
        } else if (iconName === "folder-open") {
            context.beginPath()
            context.moveTo(w * 0.1, h * 0.82)
            context.lineTo(w * 0.1, h * 0.18)
            context.lineTo(w * 0.4, h * 0.18)
            context.lineTo(cx, h * 0.3)
            context.lineTo(w * 0.9, h * 0.3)
            context.lineTo(w * 0.9, h * 0.82)
            context.closePath()
            context.stroke()
        } else if (iconName === "view-mini") {
            roundedRect(context, w * 0.08, h * 0.16, w * 0.84, h * 0.68, w * 0.09)
            context.fillRect(w * 0.48, h * 0.46, w * 0.32, h * 0.25)
        } else if (iconName === "snap") {
            context.beginPath()
            context.moveTo(w * 0.2, h * 0.15)
            context.lineTo(w * 0.2, h * 0.55)
            context.arc(cx, h * 0.55, w * 0.3, Math.PI, 0, true)
            context.lineTo(w * 0.8, h * 0.15)
            context.lineWidth = w * 0.18
            context.stroke()
        } else if (iconName === "view-dashboard") {
            context.strokeRect(w * 0.12, h * 0.14, w * 0.29, h * 0.29)
            context.strokeRect(w * 0.58, h * 0.14, w * 0.29, h * 0.29)
            context.strokeRect(w * 0.12, h * 0.57, w * 0.29, h * 0.29)
            context.strokeRect(w * 0.58, h * 0.57, w * 0.29, h * 0.29)
        } else if (iconName === "document-encrypt") {
            roundedRect(context, w * 0.2, h * 0.43, w * 0.6, h * 0.43, w * 0.08)
            context.beginPath()
            context.arc(cx, h * 0.42, w * 0.22, Math.PI, 0)
            context.stroke()
            context.beginPath()
            context.arc(cx, h * 0.63, w * 0.04, 0, Math.PI * 2)
            context.fill()
            context.fillRect(cx - w * 0.025, h * 0.64, w * 0.05, h * 0.12)
        } else if (iconName === "download" || iconName === "system-software-update") {
            context.beginPath()
            context.moveTo(cx, h * 0.12)
            context.lineTo(cx, h * 0.62)
            context.moveTo(w * 0.3, h * 0.45)
            context.lineTo(cx, h * 0.67)
            context.lineTo(w * 0.7, h * 0.45)
            context.moveTo(w * 0.18, h * 0.84)
            context.lineTo(w * 0.82, h * 0.84)
            context.stroke()
        } else if (iconName === "video-display") {
            roundedRect(context, w * 0.1, h * 0.15, w * 0.8, h * 0.57, w * 0.06)
            context.beginPath()
            context.moveTo(cx, h * 0.72)
            context.lineTo(cx, h * 0.86)
            context.moveTo(w * 0.3, h * 0.87)
            context.lineTo(w * 0.7, h * 0.87)
            context.stroke()
        } else if (iconName === "input-gaming" || iconName === "applications-games"
                   || iconName === "preferences-desktop-peripherals") {
            context.beginPath()
            context.moveTo(w * 0.28, h * 0.37)
            context.quadraticCurveTo(w * 0.12, h * 0.38, w * 0.09, h * 0.72)
            context.quadraticCurveTo(w * 0.08, h * 0.9, w * 0.25, h * 0.78)
            context.lineTo(w * 0.39, h * 0.65)
            context.lineTo(w * 0.61, h * 0.65)
            context.lineTo(w * 0.75, h * 0.78)
            context.quadraticCurveTo(w * 0.92, h * 0.9, w * 0.91, h * 0.72)
            context.quadraticCurveTo(w * 0.88, h * 0.38, w * 0.72, h * 0.37)
            context.closePath()
            context.stroke()
            context.beginPath()
            context.moveTo(w * 0.25, h * 0.55)
            context.lineTo(w * 0.39, h * 0.55)
            context.moveTo(w * 0.32, h * 0.48)
            context.lineTo(w * 0.32, h * 0.62)
            context.stroke()
            context.beginPath()
            context.arc(w * 0.7, h * 0.51, w * 0.035, 0, Math.PI * 2)
            context.arc(w * 0.79, h * 0.59, w * 0.035, 0, Math.PI * 2)
            context.fill()
        } else if (iconName === "document-save") {
            roundedRect(context, w * 0.16, h * 0.1, w * 0.68, h * 0.8, w * 0.05)
            context.strokeRect(w * 0.28, h * 0.12, w * 0.37, h * 0.26)
            context.strokeRect(w * 0.28, h * 0.58, w * 0.44, h * 0.3)
        } else if (iconName === "applications-graphics" || iconName === "speedometer") {
            context.beginPath()
            context.arc(cx, cy, w * 0.34, Math.PI * 0.85, Math.PI * 2.15)
            context.stroke()
            context.beginPath()
            context.moveTo(cx, cy)
            context.lineTo(w * 0.72, h * 0.3)
            context.stroke()
            context.beginPath()
            context.arc(cx, cy, w * 0.06, 0, Math.PI * 2)
            context.fill()
        } else if (iconName === "image-x-generic") {
            roundedRect(context, w * 0.1, h * 0.13, w * 0.8, h * 0.72, w * 0.06)
            context.beginPath()
            context.arc(w * 0.67, h * 0.34, w * 0.08, 0, Math.PI * 2)
            context.stroke()
            context.beginPath()
            context.moveTo(w * 0.18, h * 0.72)
            context.lineTo(w * 0.39, h * 0.49)
            context.lineTo(w * 0.53, h * 0.63)
            context.lineTo(w * 0.63, h * 0.53)
            context.lineTo(w * 0.82, h * 0.73)
            context.stroke()
        } else if (iconName === "drive-harddisk") {
            context.beginPath()
            context.ellipse(cx, h * 0.24, w * 0.34, h * 0.13)
            context.stroke()
            context.beginPath()
            context.moveTo(w * 0.16, h * 0.24)
            context.lineTo(w * 0.16, h * 0.72)
            context.moveTo(w * 0.84, h * 0.24)
            context.lineTo(w * 0.84, h * 0.72)
            context.stroke()
            context.beginPath()
            context.ellipse(cx, h * 0.72, w * 0.34, h * 0.13)
            context.stroke()
        } else if (iconName === "configure") {
            const rows = [0.25, 0.5, 0.75]
            const knobs = [0.36, 0.68, 0.45]
            for (let i = 0; i < rows.length; i++) {
                context.beginPath()
                context.moveTo(w * 0.12, h * rows[i])
                context.lineTo(w * 0.88, h * rows[i])
                context.stroke()
                context.beginPath()
                context.arc(w * knobs[i], h * rows[i], w * 0.08, 0, Math.PI * 2)
                context.fill()
            }
        } else if (iconName === "globe") {
            context.beginPath()
            context.arc(cx, cy, w * 0.37, 0, Math.PI * 2)
            context.moveTo(w * 0.13, cy)
            context.lineTo(w * 0.87, cy)
            context.moveTo(cx, h * 0.13)
            context.bezierCurveTo(w * 0.32, h * 0.32, w * 0.32, h * 0.68, cx, h * 0.87)
            context.moveTo(cx, h * 0.13)
            context.bezierCurveTo(w * 0.68, h * 0.32, w * 0.68, h * 0.68, cx, h * 0.87)
            context.stroke()
        } else if (iconName === "media-playback-start") {
            context.beginPath()
            context.moveTo(w * 0.28, h * 0.16)
            context.lineTo(w * 0.82, cy)
            context.lineTo(w * 0.28, h * 0.84)
            context.closePath()
            context.stroke()
        } else if (iconName === "computer-laptop") {
            roundedRect(context, w * 0.18, h * 0.14, w * 0.64, h * 0.5, w * 0.04)
            context.beginPath()
            context.moveTo(w * 0.08, h * 0.78)
            context.lineTo(w * 0.92, h * 0.78)
            context.lineTo(w * 0.8, h * 0.88)
            context.lineTo(w * 0.2, h * 0.88)
            context.closePath()
            context.stroke()
        } else if (iconName === "dialog-ok-apply") {
            context.beginPath()
            context.arc(cx, cy, w * 0.38, 0, Math.PI * 2)
            context.moveTo(w * 0.29, h * 0.51)
            context.lineTo(w * 0.44, h * 0.66)
            context.lineTo(w * 0.73, h * 0.34)
            context.stroke()
        } else if (iconName === "preferences-desktop-theme") {
            context.beginPath()
            context.ellipse(w * 0.15, h * 0.12, w * 0.72, h * 0.55)
            context.stroke()
            context.beginPath()
            context.ellipse(w * 0.05, h * 0.12, w * 0.14, h * 0.18)
            context.fill()
            const dots = [
                [0.35, 0.24], [0.55, 0.18], [0.72, 0.28],
                [0.68, 0.50], [0.45, 0.56], [0.28, 0.44]
            ]
            for (let i = 0; i < dots.length; i++) {
                context.beginPath()
                context.arc(w * dots[i][0], h * dots[i][1], w * 0.045, 0, Math.PI * 2)
                context.fill()
            }
        } else if (iconName === "dialog-warning") {
            context.beginPath()
            context.moveTo(cx, h * 0.1)
            context.lineTo(w * 0.91, h * 0.84)
            context.lineTo(w * 0.09, h * 0.84)
            context.closePath()
            context.stroke()
            context.beginPath()
            context.moveTo(cx, h * 0.35)
            context.lineTo(cx, h * 0.59)
            context.stroke()
            context.beginPath()
            context.arc(cx, h * 0.71, w * 0.035, 0, Math.PI * 2)
            context.fill()
        } else {
            context.beginPath()
            context.arc(cx, cy, w * 0.37, 0, Math.PI * 2)
            context.stroke()
            context.beginPath()
            context.arc(cx, h * 0.31, w * 0.035, 0, Math.PI * 2)
            context.fill()
            context.beginPath()
            context.moveTo(cx, h * 0.45)
            context.lineTo(cx, h * 0.72)
            context.stroke()
        }
    }
}
