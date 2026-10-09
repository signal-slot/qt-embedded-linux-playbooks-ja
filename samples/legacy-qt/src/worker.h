// SPDX-License-Identifier: MIT OR Apache-2.0
// SPDX-FileCopyrightText: 2026 Signal Slot Inc.
#pragma once
#include <QObject>
#include <QList>
typedef QList<int> IntList;                       // modernize-use-using
class Base : public QObject {
    Q_OBJECT
public:
    explicit Base(QObject *parent = 0) : QObject(parent) {}   // modernize-use-nullptr
    virtual ~Base() {}                            // modernize-use-equals-default, modernize-use-override
    virtual int sum(const IntList &v) const;
};
class Worker : public Base {
    Q_OBJECT
public:
    explicit Worker(QObject *parent = 0) : Base(parent) {}    // modernize-use-nullptr
    virtual int sum(const IntList &v) const;      // modernize-use-override
};
