// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQuickWindow>
#include <QElapsedTimer>
#include <QScreen>
#include <QThread>
#include <QTimer>
#include <atomic>
#include <cstdio>
#include <ctime>
// ---- measurement-harness.md 実行手順1 (verbatim) ----
// 測定用。production buildでは無効にする。
static qint64 perfThreadCpuNs()          // 呼んだthread自身のCPU時間（POSIX、CLOCK_THREAD_CPUTIME_ID）
{
    timespec ts;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
    return qint64(ts.tv_sec) * 1000000000 + ts.tv_nsec;
}
static QElapsedTimer perfFrameClock;
static std::atomic_bool perfAnimActive{false};
static std::atomic_bool perfInOp{false};
static std::atomic_int perfOpFrames{0};
static std::atomic<qint64> perfRenderCpuNs{-1};   // frameSwappedを出すthread（threaded loopではrender thread）の最新CPU時間
static Qt::HANDLE perfGuiThread = nullptr;
static qint64 perfGuiCpu0 = 0, perfRenderCpu0 = -1;
static QElapsedTimer perfOpClock;

static void perfInstall(QQuickWindow *window)
{
    perfGuiThread = QThread::currentThreadId();
    QObject *anim = window->findChild<QObject *>(QStringLiteral("perfTargetAnimation"));
    QObject::connect(window, &QQuickWindow::afterAnimating, window, [anim] {
        perfAnimActive = anim && anim->property("running").toBool();
    });
    QObject::connect(window, &QQuickWindow::frameSwapped, window, [window] {
        if (QThread::currentThreadId() != perfGuiThread)
            perfRenderCpuNs = perfThreadCpuNs();
        if (perfInOp)
            ++perfOpFrames;
        if (!perfFrameClock.isValid()) {
            perfFrameClock.start();
            fprintf(stderr, "READY\nrefresh_hz %.3f\n", window->screen() ? window->screen()->refreshRate() : 0.0);
            return;
        }
        static bool wasActive = false;       // frameSwappedを出すthreadだけが触る
        const qint64 ns = perfFrameClock.nsecsElapsed();
        perfFrameClock.start();
        const bool active = perfAnimActive;
        if (active && wasActive)             // animation開始frameの間隔（前のidle時間を含む）は出さない
            fprintf(stderr, "frame_interval_ns %lld\n", (long long)ns);
        wasActive = active;
    }, Qt::DirectConnection);
}
static void perfOpBegin(int waitMs)          // gui threadから呼ぶ。waitMsはREADY後に待った時間
{
    perfOpFrames = 0;
    perfGuiCpu0 = perfThreadCpuNs();
    perfRenderCpu0 = perfRenderCpuNs;
    perfOpClock.start();
    perfInOp = true;
    fprintf(stderr, "op_begin\nop_wait_ms %d\n", waitMs);
}
static void perfOpEnd()                      // gui threadから呼ぶ
{
    perfInOp = false;
    const qint64 gui = perfThreadCpuNs() - perfGuiCpu0;
    const qint64 r1 = perfRenderCpuNs;
    const qint64 render = (perfRenderCpu0 >= 0 && r1 >= 0) ? r1 - perfRenderCpu0 : -1;   // -1: render threadが無い（basic、software）
    fprintf(stderr, "headroom op_ns %lld gui_cpu_ns %lld render_cpu_ns %lld frames %d\nop_end\n",
            (long long)perfOpClock.nsecsElapsed(), (long long)gui, (long long)render, int(perfOpFrames));
}
// ---- end ----
int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    QQmlApplicationEngine engine;
    // 環境の安定性を測る軽い基準画面（measurement-harness.md 実行手順4）
    if (app.arguments().contains("--perf-reference"))
        engine.loadData("import QtQuick\nWindow { width: 800; height: 480; visible: true\n"
                        "  Rectangle { id: r; width: 100; height: 100; color: \"red\"\n"
                        "    NumberAnimation on x { objectName: \"perfTargetAnimation\"; running: false; from: 0; to: 700; duration: 3000 } } }");
    else
        engine.loadFromModule("VetApp", "Main");
    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().value(0));
    if (!window) return 1;
    if (app.arguments().contains("--perf-run")) {
        perfInstall(window);
        QObject *anim = window->findChild<QObject *>(QStringLiteral("perfTargetAnimation"));
        const int waitMs = 500, opMs = 3200;
        QString grab; int gi = app.arguments().indexOf("--grab"); if (gi > 0 && gi + 1 < app.arguments().size()) grab = app.arguments().at(gi + 1);
        QTimer::singleShot(waitMs, [anim, waitMs] { perfOpBegin(waitMs); QMetaObject::invokeMethod(anim, "start"); });
        QTimer::singleShot(waitMs + opMs, [window, grab] {
            if (!grab.isEmpty()) window->grabWindow().save(grab);
            perfOpEnd(); QCoreApplication::quit(); });
    }
    return app.exec();
}
