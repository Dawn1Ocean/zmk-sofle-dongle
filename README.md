# Sofle 固件

本分支维护 **Sofle（原有 nice!nano v2 硬件）**。Cornix 固件独立维护在 `cornix-v3.0.0-dongle`，不要将两套固件混用。

## 固件下载

从 [GitHub Actions](https://github.com/Dawn1Ocean/zmk-sofle-dongle/actions/workflows/build.yml) 打开最新成功的 **Build Sofle firmware** 工作流，在 Artifacts 中下载 `firmware`。

| 文件 | 用途 |
|---|---|
| `eyelash_sofle_central_dongle_oled.uf2` | USB Dongle（含 OLED） |
| `eyelash_sofle_peripheral_left.uf2` | 左半键盘 |
| `eyelash_sofle_peripheral_right.uf2` | 右半键盘 |
| `eyelash_sofle_settings_reset.uf2` | 设置清除工具，不用于日常升级 |

日常升级只刷对应设备的 normal UF2。**不要把 settings-reset 固件当作普通升级固件**；运行它会清除设备保存的设置。正常升级前仍建议备份 DYA Studio 中的键位配置。

## 功能与使用

- ZMK Studio / DYA Studio 改键支持。
- DYA Studio Runtime Input Processor、宏、Combo 和 Keymap Stream 等功能以当前固件编译配置为准。
- Dongle OLED 显示连接、电量和层状态；支持息屏、唤醒及像素偏移。
- 左右半区使用独立身份识别和电量状态。

DYA Studio：<https://studio.dya.cormoran.works/>

## 更新与故障排查

- 更新固件时确认下载的是 Sofle 工作流产物，并按文件名刷入对应设备。
- 正常升级不需要例行清除配对或刷入 settings-reset。
- 若升级后出现异常，先记录固件 commit、设备端现象和是否涉及 DYA 保存设置；不要先清空设置。
- 上游依赖升级必须从当前 `main` 创建独立分支，经过上游兼容性检查、回归测试、全部固件目标构建及实机验收后再合并。

## 键位图

![Sofle keymap](keymap-drawer/eyelash_sofle.svg)

## 维护分支

- `main`：Sofle。
- `cornix-v3.0.0-dongle`：Cornix，使用独立硬件配置和固件产物。

[English](README_EN.md) · [维护说明](docs/upstream-upgrades.md)
