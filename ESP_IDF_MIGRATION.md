# ESP32 BLE 网关 ESP-IDF 架构迁移说明

> 适用仓库：`xxcccccccdswvbna/esp32-wroom-32e-2`
> 文档分支：`esp-idf`（ESP-IDF 架构分支，尚未合并 `main`）
> 文档日期：2026-12-24 · 对应 ESP-IDF 测试固件 `r505`

---

## 1. 分支与框架总览

| 分支 | 框架 | 用途 | 当前状态 |
|---|---|---|---|
| `main` | **Arduino** | 现行正式发布分支，自动创建 GitHub Release | 保持 Arduino（commit `a52fc15`），未受本次迁移影响 |
| `workbuuy` | **Arduino** | 原始旧项目分支，保留作为参照/回退 | Arduino（commit `0b7223c`），未改动 |
| `esp-idf` | **ESP-IDF** | 本次迁移的新架构分支，双板编译与实机均已通过 | 从 `main` 分出，独立验证，等待确认后再决定是否并入 `main` |
| `backup/main-arduino-r490` | Arduino | 迁移前 `main` 的备份点 | 保留，可随时回退 |

**一句话结论**：本次没有修改 `main` 与 `workbuuy`；ESP-IDF 架构只在独立分支 `esp-idf` 上完成，并已用该分支固件把两块设备实测通过。

---

## 2. 这次改造了什么

所有改动都围绕「把 ESPHome 的构建框架从 Arduino 换成 ESP-IDF，同时保持功能与 BLE 共存行为不变」。

### 2.1 框架切换（`ble_gateway.yaml.j2`）

```yaml
esp32:
  board: esp32dev
  flash_size: 4MB
  framework:
    type: esp-idf                    # 原为 arduino
    sdkconfig_options:
      CONFIG_FREERTOS_UNICORE: y     # 与 Arduino 版一致的单核稳定设置
      CONFIG_MBEDTLS_AES_C: y        # 见 2.3
      CONFIG_MBEDTLS_CCM_C: y        # 保证 xiaomi_mesh.h 的 AES-CCM 可链接
    advanced:
      ignore_efuse_mac_crc: true
      ignore_efuse_custom_mac: true
```

`CONFIG_FREERTOS_UNICORE`、`ignore_efuse_*` 均原样保留。ESPHome 2026.12.2 的 `esp32` 组件对 ESP-IDF 与 Arduino 两套 schema 都支持这些选项，因此不是「换框架就要重配」。

### 2.2 去掉 Arduino 专有头文件（`midea_ble_controller.h.j2`）

- 原：`#include <Arduino.h>  // millis()`
- 新：`#include "esphome/core/hal.h"`，全部 `millis()` 改为 `esphome::millis()`

`esphome/core/hal.h` 在 ESP32 上由 ESPHome 提供跨框架实现（内部基于 `esp_timer_get_time()`），Arduino 与 ESP-IDF 下都可用。这样美的灯控状态机（色温确认窗口、60 秒离线判定、巴法云节流等）不再依赖 Arduino 运行库，且**两份框架的代码可以完全一致**。

### 2.3 本地小米 Mesh 加密适配（`generate.py` 内嵌的 `xiaomi_mesh.h`）

ESP-IDF 启用硬件 AES（`CONFIG_MBEDTLS_HARDWARE_AES`）时，`mbedtls_aes_*` 软件接口不提供符号，首轮 CI 在链接阶段报 `undefined reference to mbedtls_aes_init / setkey_enc / crypt_ecb / free`。

按框架隔离 AES-ECB 原语：

```cpp
extern "C" {
#ifdef USE_ESP_IDF
#include "aes/esp_aes.h"     // ESP-IDF 官方硬件 AES 加速 API
#else
#include "mbedtls/aes.h"     // Arduino 保留原 mbedTLS 软件接口
#endif
#include "mbedtls/ccm.h"
}

inline void aes_ecb(const uint8_t key[16], const uint8_t in[16], uint8_t out[16]) {
#ifdef USE_ESP_IDF
  esp_aes_context ctx;
  esp_aes_init(&ctx);
  esp_aes_setkey(&ctx, key, 128);
  esp_aes_crypt_ecb(&ctx, ESP_AES_ENCRYPT, in, out);
  esp_aes_free(&ctx);
#else
  // 原 mbedtls_aes_* 实现
#endif
}
```

两者均为标准 AES-128-ECB 加密，用于 SIG Mesh 的 AES-CMAC（K1/K2/K4 密钥派生）与 Network PDU 混淆；上层 `mbedtls_ccm_*` 保持不变。MQTT/HA/按键/队列等其余业务逻辑**零改动**。

### 2.4 改动清单（按 commit）

| Commit | 内容 |
|---|---|
| `3eee34f` | `ble_gateway.yaml.j2` 切到 `type: esp-idf`；`midea_ble_controller.h.j2` 去 `Arduino.h`、改 `esphome::millis()` |
| `bd761ec` | `sdkconfig_options` 补 `CONFIG_MBEDTLS_AES_C` / `CONFIG_MBEDTLS_CCM_C` |
| `fde9896` | `xiaomi_mesh.h` 按 `USE_ESP_IDF` 分支使用 `esp_aes_*` 硬件 API |
| 迁移文档 | 本文件 `ESP_IDF_MIGRATION.md` + `README.md` 索引 |

> 原 `main` 上曾短暂跑过 ESP-IDF 转换，已按你的要求回退到 `0fdb9a6`，相关改动全部迁到本分支；`backup/main-arduino-r490` 保留回退点。

---

## 3. ESP-IDF vs Arduino 优势对比

### 3.1 总览

| 维度 | Arduino（原 `main`/`workbuuy`） | ESP-IDF（本分支 `esp-idf`） | 对本项目的实际意义 |
|---|---|---|---|
| 构建链 | PlatformIO + `arduino-esp32`（在 ESP-IDF 之上再套 Arduino 兼容层） | ESPHome 直接生成原生 ESP-IDF CMake 工程 | 少一层兼容层，编译产物更小、依赖更透明 |
| OTA 固件体积（实测） | ble-3 `1,421,088 B` / ble-4 `1,436,704 B`（r490） | ble-3 `1,378,032 B` / ble-4 `1,393,648 B`（r505） | 两块板各省约 **43 KB（≈3%）** Flash |
| BLE 栈 | Bluedroid（经 Arduino 兼容层） | Bluedroid（ESPHome 原生管理） | 同一协议栈；ESP-IDF 下能吃到 ESPHome 的 Bluedroid 专项补丁 |
| Bluedroid 稳定性补丁 | 不启用 | 启用 `bluedroid_hex_wraps`、`bluedroid_bond_keys`、`bluedroid_gattc_queue`、`bluedroid_gattc_order`、`bluedroid_conn_fail_handle` | 这些补丁仅对 `!CORE.using_arduino` 生效，处理 GATT 发现乱序、连接失败误断链、MTU 队列溢出等已知问题，对长时间 BLE 代理在线更有利 |
| AES 加密 | mbedTLS 软件 `mbedtls_aes_*` | `esp_aes_*` 硬件加速 | 本地 Mesh 每次命令都要做 CMAC + CCM + 混淆，硬件 AES 降低 CPU 占用 |
| mbedTLS / sdkconfig 裁剪 | Arduino 预置配置 | ESPHome 按需生成，默认排除 50+ 未用 IDF 组件 | 更省资源，但需显式开启用到的原语（本次已补 CCM/AES） |
| 任务与看门狗 | Arduino `loopTask` 包装 | ESP-IDF 原生 FreeRTOS 任务与 WDT | `ble_tx` 与 `bluetooth_proxy` 的耗时统计更贴近真实调度 |
| 后续维护 | 兼容层，新特性跟进滞后 | ESPHome 新芯片/新 BLE 特性优先支持 ESP-IDF | 后续升级 ESPHome 或扩展板型更顺畅 |

### 3.2 对「小米 Mesh + 美的共存」的具体好处

1. **BLE 接收更稳**：`esp32_ble` 在 ESP-IDF 下启用的 Bluedroid 补丁直接针对 GATT 客户端队列、乱序响应和连接失败处理；ble-3 作为小米 Mesh 外置天线主网关、ble-4 同时承担 `bluetooth_proxy` 与美的广播接收，长期在线更受益。
2. **发射调度不打折**：`ble_tx` 的事件驱动 GAP 状态机、`register_gap_event_handler`、双队列公平调度、美的控制帧+END 帧原子发送全部保留，实测并发行为与 Arduino r490 一致。
3. **Mesh 本地加密更快**：`esp_aes_*` 硬件加速替代软件 AES-ECB，按键本地控灯与 HA 服务下发 Mesh 命令的加密开销更低。
4. **固件更精简**：无 Arduino 兼容层，OTA 包小约 43 KB，OTA 传输与回滚更快。

### 3.3 客观代价与风险（不夸大）

- **不能把 ESP-IDF 的改动直接套回 Arduino 分支**：`esp_aes_*` 与 `esphome::millis()` 是按框架隔离的，本分支代码不适用于 `workbuuy`；Arduino 分支继续独立维护。
- **跨框架 OTA 需保留退路**：本次 ble-3/ble-4 从 Arduino r490 直接网页 OTA 到 ESP-IDF r505 已实测成功，但首次跨框架升级仍建议保留 `.factory.bin`（含 ESP-IDF bootloader/分区表）及上一版 Arduino OTA `.bin`。
- **长时间高负载压测未做**：只做了 3 轮并发与场景实测，不宣称具体吞吐/延迟提升百分比；AirTime 与队列性能仍由 `ble_tx` 调度器决定，换框架不会改变射频物理上限。
- **既有功能限制不变**：`自定义` 场景仍靠广播亮度字节回填，与框架无关。

---

## 4. 实机验证记录（ESP-IDF r505）

- **CI**：`#51597179378`（`esp-idf` 分支，手动 `workflow_dispatch` 触发），prepare / ble-3 / ble-4 三项成功；因 `release` job 仅限 `main`，未生成正式 Release，只产出 Artifacts。
- **OTA**：`ble-3-nobtn-r505.bin` → `192.168.6.74`、`ble-4-btn-r505.bin` → `192.168.6.45`，均 `Update Successful!`，Build Time `21:43:47` / `21:43:38`。
- **服务与代理**：`ble_3_*` / `ble_4_*` 全部 API 服务正常；`cluster_primary = 192.168.6.74:6053`，`adv_tx_proxies` 含直连 + 两个服务节点。
- **状态显示**：四房间灯/风扇、`binary_sensor`、亮度/色温/风速反馈全部有数值，无 `unknown`，双格式广播解析正常。
- **本地 Mesh 加密**：`ble_4_mesh_onoff` 走 `esp_aes` 下发 200，阳台灯 on/off 正确。
- **3 轮并行压测**（Mesh 阳台灯 + 客厅灯色温 + 风扇 + 餐厅灯色温同时下发）：全部成功，API 下发 0.20~0.39s；客厅 3000K→2998K、5000K→4994K，餐厅 3500K→3500K / 4607K 稳定不跳回。
- **场景**：明亮 2.5s、柔和 1.5s 回填；`自定义` 调一次亮度后 2.5s 回填。
- **日志**：无本次相关 ERROR/WARNING，无 `gap event timeout` / `queue full` / `ESPHome ADV TX failed`。
- **现场已恢复**：客厅灯 on（80%、4994K）、风扇 off、场景自定义；餐厅灯 on；次卧/主卧 off；Mesh 阳台灯 off。

---

## 5. 如何构建与升级（本分支）

1. 在 `esp-idf` 分支提交改动；因 `build.yml` 的 `push` 触发仅监听 `main`，测试阶段在 Actions 页面对该分支点 **Run workflow**（`workflow_dispatch`），只会编译并上传 Artifacts，不会发正式 Release。
2. 从 Artifacts 下载对应板型的 `<label>-r<N>.bin`（OTA）或 `<label>-r<N>.factory.bin`（串口首烧）。
3. 网页 OTA：`http://<板子IP>/update` 上传 OTA `.bin`，显示 `Update Successful!` 后等待重启。
4. 回滚：通过同一 `/update` 页面重刷 `_ota_v8/ble-*-r490.bin`（Arduino r490 备份）即可回到迁移前状态。

---

## 6. 后续同步 `main` 的前置条件

本分支**尚未合并 `main`**。按约定，需要你明确同意后才会：

1. 将 `esp-idf` 同步到 `main`，由 `main` 触发正式 Release（保持 `workbuuy` 为 Arduino）；
2. 或继续让 `main` 保持 Arduino、两块设备先跑 `esp-idf` 分支固件观察；
3. 或整体回退到 Arduino r490。

在此之前，`main` 与 `workbuuy` 都是 Arduino，不会有任何变更。
