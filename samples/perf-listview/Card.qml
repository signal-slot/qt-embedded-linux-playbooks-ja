// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
import QtQuick
import QtQuick.Effects
Item {
    id: root
    required property int index
    property bool fixed: false
    property real tick: 0
    height: 96
    // heavy JS in a binding that depends on tick: re-evaluated every frame for every delegate
    function score(i, t) { var s = 0; for (var k = 0; k < 3000; ++k) s += Math.sin(i * 0.01 + k + t * 0.001); return s }
    Rectangle {
        id: bg
        anchors.fill: parent; anchors.margins: 4
        radius: 8; color: "#3a3a3a"; clip: true
        layer.enabled: !root.fixed
        layer.effect: MultiEffect { shadowEnabled: true; shadowBlur: 0.6 }
        Image {
            id: thumb
            width: 120; height: 80; anchors.verticalCenter: parent.verticalCenter; x: 8
            source: "assets/photo.jpg"
            sourceSize: root.fixed ? Qt.size(120, 80) : undefined
            fillMode: Image.PreserveAspectCrop
            asynchronous: root.fixed
        }
        Text {
            x: 140; y: 12; color: "white"; font.pixelSize: 20
            text: "Item " + root.index
        }
        Text {
            x: 140; y: 48; color: "#c0c0c0"; font.pixelSize: 16
            text: root.fixed ? ("score " + (root.index % 97)) : ("score " + root.score(root.index, root.tick).toFixed(2))
        }
    }
}
