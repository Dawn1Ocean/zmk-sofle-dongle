# Cornix v3.0.0 固件

本分支维护 **Cornix v3.0.0 + 外置 USB Dongle**。Sofle 固件独立维护在 `main`，两套固件的硬件定义、固件目标和 UF2 不可混用。

## 固件下载

从 [GitHub Actions](https://github.com/Dawn1Ocean/zmk-sofle-dongle/actions/workflows/build.yml) 打开最新成功的 **Build Cornix firmware** 工作流，在 Artifacts 中下载 `firmware`。

| 文件 | 用途 |
|---|---|
| `cornix_dongle_nosd.uf2` | USB Dongle（nice!nano v2，无 SoftDevice 分区布局） |
| `cornix_left_for_dongle_nosd.uf2` | Cornix 左半 |
| `cornix_right_nosd.uf2` | Cornix 右半 |
| `reset_nicenano_nosd.uf2` | Dongle 设置清除工具 |
| `cornix_reset_nosd.uf2` | 右半设置清除工具 |

日常升级只刷对应设备的前三个 normal 固件。**两个 reset 固件只用于明确需要清除设置的恢复场景**，不要作为日常升级使用。正常升级前备份 DYA Studio 键位配置。

## 功能

- 外置 Dongle 作为 BLE Central，左右 Cornix 半区作为 Peripheral。
- Dongle OLED 显示左右半区身份、电量、连接状态和当前层。
- 支持 OLED 自动调暗、息屏、唤醒和轻微像素偏移。
- 支持 Cornix 状态指示灯、DYA Studio 改键、Runtime Macro、Combo 和 Keymap Stream。
- 正常固件与 reset 固件使用匹配的 no-SoftDevice 构建配置。

DYA Studio：<https://studio.dya.cormoran.works/>

## 更新与故障排查

- 确认下载的是 Cornix 工作流产物，并按文件名刷入 Dongle、左半和右半。
- 正常升级不要求例行清除配对或保存设置。
- 若连接、电量或 OLED 显示异常，先记录发生设备、连接顺序、固件 commit 和复现步骤；不要先刷 reset 固件。
- 上游升级必须从 `cornix-v3.0.0-dongle` 创建独立分支，经过兼容性预检、回归测试、五个固件目标构建和三设备实机验收后再合并。

## 键位图

![Cornix keymap](keymap-drawer/cornix.svg)

## 维护分支

- `cornix-v3.0.0-dongle`：Cornix。
- `main`：Sofle。不要将 Cornix PR 指向 `main`。

[English](README_EN.md) · [上游升级流程](docs/upstream-upgrades.md)
