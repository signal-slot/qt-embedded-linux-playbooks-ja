// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
import QtQuick
Window {
    id: win
    width: 800; height: 480; visible: true; color: "#202020"
    property bool fixed: Qt.application.arguments.indexOf("--fixed") >= 0
    // global "now" ticking binding source: every delegate binds to it (binding fan-out)
    property real tick: 0
    Timer { interval: 16; running: true; repeat: true; onTriggered: win.tick += 1 }
    ListView {
        id: list
        objectName: "perfTargetList"
        anchors.fill: parent
        model: 2000
        spacing: 4
        reuseItems: win.fixed
        cacheBuffer: 0
        delegate: Card { width: ListView.view.width; fixed: win.fixed; tick: win.tick }
        NumberAnimation on contentY {
            id: scrollAnim
            objectName: "perfTargetAnimation"
            running: false
            from: 0; to: 40000; duration: 3000
        }
    }
}
