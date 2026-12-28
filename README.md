# 行迹 TrailGuide

> [!IMPORTANT]
> **本项目完全由 AI 通过纯 Vibe Coding 生成。作者没有长期维护该项目所需的技术和精力。**

行迹是一款 Windows 桌面工具，方便玩家边玩《原神》边看 B 站攻略。它对比攻略视频与游戏里的小地图，将视频中走过的路线叠加到游戏小地图上。随着你跟上路线，已经走过的轨迹会逐渐消失。

## 功能

- 使用独立 Microsoft Edge 窗口播放 B 站视频，支持粘贴视频链接
- 识别视频路线并在游戏小地图上显示跟随轨迹
- 显示字幕及方向提示，可调整视频小窗、字幕和状态框外观
- 提供方向键热键，以及自动拾取和快速对话辅助
- 快速对话会跳过文本，并尝试选择列表末项

自动操作和画面识别受游戏分辨率、界面缩放、窗口模式和游戏更新影响。快速对话可能跳过剧情并选择错误选项。请先在可控场景测试。

- 如果本项目的功能对你有帮助的话，麻烦给一个star

## 第一次跟跑

1. 复制包含 BV 号的 B 站攻略链接，点击「粘贴并打开」。如需登录，请在行迹打开的 Edge 窗口中完成。
2. 将视频定位到能看到小地图的片段，让游戏角色走到视频起点附近。检查两边的小地图圆心和半径，必要时点击圆心并滚动鼠标滚轮调整。
3. 点击「开始跟跑」，切回游戏并保持小地图可见。若没有轨迹，可先打开「未匹配时显示校准圈」检查位置。
4. 启用方向键监听后，在游戏前台按 ↑ 播放或暂停，按 ← 和 → 快退或快进，按 ↓ 显示或隐藏视频小窗。

开启字幕暂停功能后，遇到“传送到”或“传送点”会在 5 秒后暂停，等待小地图匹配成功再恢复。遇到“镇守”会暂停，需手动恢复播放。

## 运行环境

- Windows 10 或 Windows 11
- Microsoft Edge
- Python 3.12（源码运行和构建时）
- 若原神以管理员权限运行，建议也以管理员权限启动行迹

## 从源码运行

在仓库根目录运行：

    python -m pip install -r outputs/EdgeSource/requirements.txt
    python outputs/EdgeSource/main.py

运行测试：

    python -m pytest outputs/EdgeSource -q
    
或者直接把本项目链接发给work Buddy，让它帮你编译成可用的exe

## 构建

需要先安装依赖清单中的 PyInstaller。仓库内的 work/GuideEdgeBGI-Next.spec 用于目录版，work/GuideEdgeBGI-Portable-Next.spec 用于单文件便携版。两份配置依赖仓库现有目录结构，请从仓库根目录执行：

    python -m PyInstaller --noconfirm work/GuideEdgeBGI-Next.spec
    python -m PyInstaller --noconfirm work/GuideEdgeBGI-Portable-Next.spec

## 更新计划

待更新事项：
- 自动剧情和字幕暂停联动

## 已知限制

- 尚未保证所有电脑、分辨率和游戏设置均能稳定识别小地图或自动操作
- B 站登录状态由每台电脑的 Edge 用户配置维护
- 游戏内的路线跟随、自动拾取和快速对话效果仍需实际游戏验证
- 目标帧率会受到截图与特征匹配耗时影响

## 许可证

本仓库目前未附带开源许可证。
