// SPDX-License-Identifier: GPL-3.0-or-later
.pragma library

const identity = [1, 0, 0, 1]

function mappedVector(basis, x, y) {
    return Qt.point(basis[0] * x + basis[1] * y, basis[2] * x + basis[3] * y)
}

function inverseVector(basis, x, y) {
    const [a, b, c, d] = basis
    const determinant = a * d - b * c
    return Qt.point((d * x - b * y) / determinant, (a * y - c * x) / determinant)
}

function centered(basis, width, height) {
    const [a, b, c, d] = basis
    const x = width / 2
    const y = height / 2
    return Qt.matrix4x4(a, b, 0, x - a * x - b * y,
                        c, d, 0, y - c * x - d * y,
                        0, 0, 1, 0,
                        0, 0, 0, 1)
}

function mappedBounds(item, target) {
    const points = [
        item.mapToItem(target, 0, 0),
        item.mapToItem(target, item.width, 0),
        item.mapToItem(target, item.width, item.height),
        item.mapToItem(target, 0, item.height)
    ]
    const xs = points.map(point => point.x)
    const ys = points.map(point => point.y)
    const x = Math.min(...xs), y = Math.min(...ys)
    return {x: x, y: y, width: Math.max(...xs) - x, height: Math.max(...ys) - y}
}

function resizedMember(geometry, basis, from, to) {
    const sx = to.w / from.w
    const sy = to.h / from.h
    const cx = geometry.x + geometry.w / 2
    const cy = geometry.y + geometry.h / 2
    return {
        x: to.x + (cx - from.x) * sx - geometry.w / 2,
        y: to.y + (cy - from.y) * sy - geometry.h / 2,
        basis: [sx * basis[0], sx * basis[1], sy * basis[2], sy * basis[3]]
    }
}

function rotatedMember(geometry, basis, frame, degrees, ratio) {
    const radians = degrees * Math.PI / 180
    const cosine = Math.cos(radians), sine = Math.sin(radians)
    const cx = frame.x + frame.w / 2, cy = frame.y + frame.h / 2
    const dx = geometry.x + geometry.w / 2 - cx, dy = geometry.y + geometry.h / 2 - cy
    const [a, b, c, d] = basis
    return {
        x: cx + cosine * dx - sine * dy / ratio - geometry.w / 2,
        y: cy + sine * dx * ratio + cosine * dy - geometry.h / 2,
        basis: [cosine * a - sine * c, cosine * b - sine * d,
                sine * a + cosine * c, sine * b + cosine * d]
    }
}
