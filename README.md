# esp32-wroom-32e-2

ESPHome 双栈 BLE 网关：美的 HomLux 风扇灯本地控制 + 小米 SIG Mesh 蓝牙代理。

本分支 **`refactor/unified-gateway`** 为**正式发布分支**：统一网关架构
（设备/型号/协议三层分离，HA / 本地 Web / 巴法云 / 按键共用统一命令
通道，状态三分离），ESPHome + ESP-IDF，ble-3 / ble-4 两块板完整编译
成功并已交付 OTA 固件实机验证。增减风扇灯/小米灯只改 `devices.yaml`
条目，不改代码；网页 OTA 打开 `http://板子IP/update` 上传对应板子的
OTA 包即可。原有 `main`（Arduino 正式主线）、`workbuuy`、`esp-idf`、
`backup/main-arduino-r490` 分支保持不动。

## 项目文档

- [统一网关正式版说明（本分支，首选）](docs/统一网关正式版说明.md) — 分支定位、架构、增减设备、网页 OTA、产生固件、资源占用、回滚与已知限制
- [重构审计与架构文档](docs/refactor/05-统一架构与实施清单.md) — 阶段 0 审计、功能保留清单、分支差异、协议与共存机制

- [三分支构建与 Release 发布流程](RELEASE_WORKFLOW_GUIDE.md) — main / workbuuy / esp-idf 独立构建、Tag 与 Release 规则

- [ESP-IDF 架构迁移说明（本分支）](ESP_IDF_MIGRATION.md) — 框架选择、改造清单、ESP-IDF vs Arduino 优势对比与实测数据
- [固件使用与构建指南（首选）](FIRMWARE_GUIDE.md) — 架构、功能清单、HA 设置、构建与 OTA 发布流程
- [固件优化记录与验证状态](OPTIMIZATION_LOG.md)
- [早期升级说明（历史参考）](README_UPGRADE.md)
