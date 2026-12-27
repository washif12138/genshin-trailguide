# 行迹 TrailGuide

行迹（TrailGuide）是一个 Windows 桌面攻略辅助工具，可在游玩时同步观看 B 站攻略视频，并通过识别视频与游戏小地图提供路线跟随提示。

## 功能

- 使用独立 Microsoft Edge 窗口播放 B 站视频，支持粘贴视频链接
- 识别视频路线并在游戏小地图上显示跟随轨迹
- 显示字幕及方向提示，可调整视频小窗、字幕和状态框外观
- 提供方向键热键，以及自动拾取和快速对话辅助
- 快速对话会跳过文本，并尝试选择列表末项

自动操作和画面识别受游戏分辨率、界面缩放、窗口模式和游戏更新影响。快速对话可能跳过剧情并选择错误选项。请先在可控场景测试。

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

## 构建

需要先安装依赖清单中的 PyInstaller。仓库内的 work/GuideEdgeBGI-Next.spec 用于目录版，work/GuideEdgeBGI-Portable-Next.spec 用于单文件便携版。两份配置依赖仓库现有目录结构，请从仓库根目录执行：

    python -m PyInstaller --noconfirm work/GuideEdgeBGI-Next.spec
    python -m PyInstaller --noconfirm work/GuideEdgeBGI-Portable-Next.spec

## 项目维护说明

本项目由纯 vibe coding 生成。作者没有长期维护该项目所需的技术和精力，因此不承诺长期维护、问题修复或及时响应。欢迎自行测试、修改和分叉。项目目前没有附带开源许可证，公开仓库不代表授予使用、修改或再分发许可。

## 品牌资源

应用名为“行迹（TrailGuide）”。图标源文件位于 outputs/branding/。

## 已知限制

- 尚未保证所有电脑、分辨率和游戏设置均能稳定识别小地图或自动操作
- B 站登录状态由每台电脑的 Edge 用户配置维护
- 游戏内的路线跟随、自动拾取和快速对话效果仍需实际游戏验证
- 目标帧率会受到截图与特征匹配耗时影响
