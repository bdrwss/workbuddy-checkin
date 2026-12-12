#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 app.py + wb_helper.js 打成单文件 EXE（windowed，无控制台）。

用法：python build.py
产物：dist/WorkBuddy签到助手.exe

GitHub Actions 的 windows-latest 也跑这个脚本，保证本地与 CI 产物一致。
"""
from __future__ import annotations

import sys
from pathlib import Path

import PyInstaller.__main__

here = Path(__file__).resolve().parent

# Windows 用 ";" 分隔，macOS/Linux 用 ":"（CI 也可能在非 Windows 上跑本脚本）
SEP = ";" if sys.platform.startswith("win") else ":"

assets = ["wb_helper.js", "app.ico", "switch_on.png", "switch_off.png",
          "icon_ok.png", "icon_warn.png"]

args = [
    str(here / "app.py"),
    "--name=WorkBuddy签到助手",
    "--onefile",
    "--windowed",
    "--clean",
    "-y",
    *[f"--add-data={here / name}{SEP}." for name in assets],
    f"--icon={here / 'app.ico'}",
    "--exclude-module=numpy",
    "--exclude-module=pandas",
    "--exclude-module=matplotlib",
    "--exclude-module=PIL",
    "--exclude-module=scipy",
    "--distpath=" + str(here / "dist"),
    "--workpath=" + str(here / "build"),
    "--specpath=" + str(here),
]

PyInstaller.__main__.run(args)
