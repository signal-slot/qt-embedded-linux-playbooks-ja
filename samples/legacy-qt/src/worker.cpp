// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
#include "worker.h"
int Base::sum(const IntList &v) const {
    int s = 0;
    for (int i = 0; i < v.size(); ++i) s += v[i];   // modernize-loop-convert
    return s;
}
int Worker::sum(const IntList &v) const { return Base::sum(v) * 2; }
