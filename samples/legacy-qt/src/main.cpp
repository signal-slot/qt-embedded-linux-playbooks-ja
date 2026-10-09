// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
#include <QCoreApplication>
#include "worker.h"
int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    Worker *w = new Worker(0);                    // modernize-use-nullptr
    IntList v; v << 1 << 2 << 3;
    return w->sum(v) == 12 ? 0 : 1;
}
