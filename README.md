# esp32-wroom-32e-2

ESPHome 双栈 BLE 网关：美的 HomLux 风扇灯本地控制 + 小米 SIG Mesh 蓝牙代理。
正式发布分支为 **`main`**（Arduino）；`workbuuy` 保留 Arduino；本分支 **`esp-idf`** 为 ESP-IDF 架构迁移分支，已编译并实机验证通过，尚未合并 `main`。

## 项目文档

- [三分支构建与 Release 发布流程](RELEASE_WORKFLOW_GUIDE.md) — main / workbuuy / esp-idf 独立构建、Tag 与 Release 规则

- [ESP-IDF 架构迁移说明（本分支）](ESP_IDF_MIGRATION.md) — 框架选择、改造清单、ESP-IDF vs Arduino 优势对比与实测数据
- [固件使用与构建指南（首选）](FIRMWARE_GUIDE.md) — 架构、功能清单、HA 设置、构建与 OTA 发布流程
- [固件优化记录与验证状态](OPTIMIZATION_LOG.md)
- [早期升级说明（历史参考）](README_UPGRADE.md)
