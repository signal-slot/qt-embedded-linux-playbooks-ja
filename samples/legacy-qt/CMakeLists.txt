# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
cmake_minimum_required(VERSION 3.22)
project(legacyapp LANGUAGES CXX)
find_package(Qt6 REQUIRED COMPONENTS Core Gui)
qt_standard_project_setup(REQUIRES 6.5)
qt_add_executable(legacyapp src/main.cpp src/worker.cpp src/worker.h)
target_link_libraries(legacyapp PRIVATE Qt6::Core Qt6::Gui)
