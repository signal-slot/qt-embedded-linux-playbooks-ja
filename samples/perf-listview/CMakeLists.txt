# SPDX-License-Identifier: MIT OR Apache-2.0
# SPDX-FileCopyrightText: 2026 Signal Slot Inc.
cmake_minimum_required(VERSION 3.21)
project(vetapp LANGUAGES CXX)
find_package(Qt6 REQUIRED COMPONENTS Quick)
qt_standard_project_setup(REQUIRES 6.5)
qt_add_executable(vetapp main.cpp)
qt_add_qml_module(vetapp URI VetApp VERSION 1.0 QML_FILES Main.qml Card.qml RESOURCES assets/photo.jpg)
target_link_libraries(vetapp PRIVATE Qt6::Quick)
if(VET_QML_DEBUG)
  target_compile_definitions(vetapp PRIVATE QT_QML_DEBUG)
endif()
