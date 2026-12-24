# ESP32 BLE 网关固件使用与构建指南

> 适用仓库：`xxcccccccdswvbna/esp32-wroom-32e-2`
> 正式分支：`main`（Arduino）；`workbuuy` 保留 Arduino；本分支 `esp-idf` 为 ESP-IDF 架构迁移分支（详见 [ESP_IDF_MIGRATION.md](ESP_IDF_MIGRATION.md)）
> 文档版本：2026-12-24 · 对应 r488 及后续构建

---

## 目录

1. [这个项目做什么](#1-这个项目做什么)
2. [当前部署分工与双板架构](#2-当前部署分工与双板架构)
3. [完整功能清单](#3-完整功能清单)
4. [核心技术实现](#4-核心技术实现)
5. [如何设置与配置](#5-如何设置与配置)
6. [如何构建固件](#6-如何构建固件)
7. [如何发布与 OTA 升级](#7-如何发布与-ota-升级)
8. [验证状态与已知限制](#8-验证状态与已知限制)
9. [故障排查](#9-故障排查)

---

## 1. 这个项目做什么

一块 ESP32 同时承担两件事，并让它们共用同一个 BLE 控制器而互不干扰：

| 功能域 | 说明 |
|---|---|
| **美的 HomLux 风扇灯本地控制** | 直接通过 BLE 广播控制 4 个房间（餐厅 / 次卧 / 主卧 / 客厅）的灯与风扇，在 HA 中注册为原生 `light` / `fan` / `select` / `binary_sensor` / `sensor` 实体，不依赖米家云或 MQTT 中转 |
| **小米 SIG Mesh 蓝牙网关** | 为原版 `esphome_xiaomi_mesh` 集成提供 `send_mesh_pdu` 透传、本地 Mesh 加密发射与蓝牙广播接收，支持 Mesh 灯/开关控制与 MiBeacon 传感器 |

设计目标：**本地优先、云端兜底，多网关冗余不减路**。 firmware 不做"只留一路"的收敛，多路事件源由 HA 接收端去重，BLE 发送端由统一队列调度。

---

## 2. 当前部署分工与双板架构

### 2.1 两块板的实际角色

| 板子 | IP | HA 前缀 | 硬件特点 | 主要职责 |
|---|---|---|---|---|
| **ble-3** | `192.168.6.74` | `yyy1` | 外置天线、无按键 | **小米 Mesh 主网关**：`esphome_xiaomi_mesh` 中唯一的直连代理与 `cluster_primary`，Mesh 下行优先走它；无美的控制实体，空口基本只跑 Mesh |
| **ble-4** | `192.168.6.45` | `cct2` | 内置天线、四按键 + 蓝白 LED | **美的控制主节点**：全部 `light/fan/select.cct2_*` 实体在它上面；同时承担四按键本地控制与 Mesh 兜底发射 |

两块板都运行同一套固件模板，仅通过 `devices.yaml` 的 `board_overrides` 区分有无按键。Mesh 密钥、房间 MAC、GPIO 定义全板一致，控制的是同一批设备。

### 2.2 为什么这样分工是可行且最优的

- ble-3 的外置天线给 Mesh 提供更好的收发覆盖，且它是集成 `proxies` 中唯一的直连节点（`192.168.6.74:6053`）；Mesh 状态广播与下行命令主路径都集中在它上面。
- 集成同时通过 HA 服务发现了 `ble_3_send_mesh_pdu` 与 `ble_4_send_mesh_pdu`，作为直连池不可用时的兜底；ble-4 的四按键本地控小米设备也必然要发 Mesh，这条冗余不能砍。
- 美的控制全部落在 ble-4，与 ble-3 的 Mesh 发射物理分离；即使同一块板内两路并发，也由 `ble_tx` 双队列串行化，不会互相抢空口。

### 2.3 一板内部的数据流

```
HA 原生 light/fan/select  ─┐
HA 服务 midea_*            ├─► midea_ble_controller.h ─┐
巴法云 / 四按键             ─┘                          │
                                                        ├─► BLETx 双队列 ─► BLE 广播
HA esphome_xiaomi_mesh ─► send_mesh_pdu ──────────┐     │
板载本地 Mesh 引擎 / 按键 ─► mesh_set_sender ──────┴─► Mesh 队列 ┘
                                                        ▲
BLE 广播接收 ◄── esp32_ble_tracker / bluetooth_proxy ───┘
       └──► 广播解析 ─► 回填 HA 实体状态 / 巴法云心跳
```

---

## 3. 完整功能清单

### 3.1 HA 原生实体（每个美的房间 8 个，共 4 房间）

以客厅 `cct2` 为例，其余房间同构：

| 实体类型 | 实体 ID 示例 | 功能 |
|---|---|---|
| `light` | `light.cct2_ke_ting_deng` | 开关、亮度 1~100%、色温 2700~6500K |
| `fan` | `fan.cct2_ke_ting_feng_shan` | 开关、1~6 档风速、正反转 `direction`、预设模式 `手动 / 自然风` |
| `select` | `select.cct2_ke_ting_deng_chang_jing` | 灯场景：`自定义 / 明亮 / 柔和` |
| `binary_sensor` | `binary_sensor.cct2_ke_ting_deng_guang_zhuang_tai` | 灯光实际状态（60 秒收不到广播变 `unknown`，防断电后显示旧状态） |
| `binary_sensor` | `binary_sensor.cct2_ke_ting_feng_shan_zhuang_tai` | 风扇实际运行状态（同上） |
| `sensor` | `sensor.cct2_ke_ting_liang_du_fan_kui` | 亮度反馈 % |
| `sensor` | `sensor.cct2_ke_ting_se_wen_fan_kui` | 色温反馈 K |
| `sensor` | `sensor.cct2_ke_ting_feng_su_fan_kui` | 风速反馈档位 |

> 已移除旧版的灯/风扇 template switch、亮度/色温/风速/定时 number、正反转/自然风 button、冗余状态与 6 个 BLE 诊断计数，避免 HA 中同一设备出现多套互相打架的控件。

### 3.2 关键行为说明

- **色温修复**：`LightColorValues::as_ct()` 返回 0~1 归一化比例，旧代码误当 mired 再取倒数，导致任何色温都被 clamp 到 6500K 并下发 `0x55 0xFF`。现按 `mired = 1e6/6500 + r*(1e6/2700 - 1e6/6500)` 换算；加入 ±2K 色温容差、亮度容差、`0xFF` 占位广播不覆盖 HA 色温基线；`midea_kelvin_to_val(6500)` 封顶 `0xFE` 以避免与广播占位值 `0xFF` 冲突；`0x5B` 亮度路径携带已确认的有效色温。
- **场景范围**：1302 风扇灯仅支持已核实的 `0x5B` 明亮（`0xFF`）与柔和（`0x7F`）；`0x19~0x1D` 是 1301 吸顶灯场景，在 1302 上会误触风扇档位/自然风/正反转/定时，因此不使用。场景状态由广播亮度字节回填；选择 `自定义` 不发命令，依赖广播回填。
- **双格式广播解析**：按 6 字节倒序 MAC 在厂商数据中任意偏移定位设备，并兼容两种上报布局——`alt` 布局（`raw[i+8]` 为 `0x10/0x11/0x12/0x13/0x20/0x21/0x32/0x33`，客厅/主卧灯）与旧版布局（`raw[i+7]` 灯位、`raw[i+12]` 亮度、`raw[i+13]` 色温、`raw[i+16]` 风扇位、`raw[i+17]` 风速，餐厅/次卧灯）。仅锚定 `0x81 0x53 0x01` 头会漏掉旧版布局设备，导致对应实体显示 `unknown`。
- **状态只由真实广播回填**：控制命令不提前改写 HA 状态缓存，避免"看起来成功但设备没收到"。

### 3.3 ESPHome API 服务

| 服务 | 参数 | 用途 |
|---|---|---|
| `esphome.<板>_send_mesh_pdu` | `pdu_hex: string` | 供 `esphome_xiaomi_mesh` 透传纯 net_pdu（固件补 `0x2A` AD 头后发送） |
| `esphome.<板>_send_raw_hex` | `hex_data: string` | 直接发送原始广播 hex |
| `esphome.<板>_mesh_onoff` / `mesh_brightness` / `mesh_color_temp` | `light_index`, `is_on` / `pct` / `kelvin` | 板载本地 Mesh 引擎控制小米灯 |
| `esphome.<板>_midea_onoff` / `midea_brightness` / `midea_color_temp` / `midea_scene` | `room`, ... | 美的底层控制 |
| `esphome.<板>_midea_fan` / `_fan_reverse` / `_fan_nature` / `_fan_timer` | `room`, `is_on`, `speed`, `hours` | 美的风扇底层控制 |
| `esphome.<板>_midea_raw_cmd` | `room`, `cmd`, `arg1`, `arg2`, `ctrl_f`, `end_f` | 协议调试 |
| `esphome.<板>_ble_tx_power` | `mesh_level: int`, `midea_level: int` | 按来源调发射功率，0=N12 ~ 7=P9，**两路默认均为 7（P9 最大）**；运行时生效，重启恢复默认 |
| `esphome.<板>_ble_tx_mesh_duration` | `duration_ms: int` | Mesh 广播时长 100~500ms，默认 300ms；美的帧 500ms/300ms 不变 |

### 3.4 四按键板（ble-4 / `WITH-BUTTON`）按键功能

- KEY1 / KEY2 / KEY3 / KEY4 组合支持：选择当前美的房间与小米灯索引、灯的开关、色温 2700↔6500 切换、风速循环、蓝牙/HA 状态 LED 反馈、KEY2 五连击重启提示、KEY1+KEY4 长按恢复出厂等。
- 蓝白 LED 反馈颜色：0=灭 / 1=蓝 / 2=白 / 3=蓝白。

### 3.5 其他内置能力

- **巴法云同步**：保留缓存状态、200ms 发布节流与 60 秒心跳；设备离线不再取消待发布状态，避免 HA 离线判断影响巴法云。
- **蓝牙代理**：`bluetooth_proxy: active: true, cache_services: true` + `esp32_ble_tracker` 被动扫描，向 HA 回传广播（含小米设备状态）。
- **诊断实体**：`Build Time`、`ESPHome Ver`、`ESP IP`、`ESP SSID`、`WiFi dBm`、`WiFi Pct`、`ESP32 Temp`、`Uptime`、`Restart GW`。

---

## 4. 核心技术实现

### 4.1 BLE 发送调度（`components/ble_tx`）

- **GAP 事件驱动**：通过 ESPHome 官方 `esp32_ble.register_gap_event_handler` 订阅 `ADV_DATA_RAW_SET_COMPLETE` / `ADV_START_COMPLETE` / `ADV_STOP_COMPLETE`，完成事件直接推进状态机，取代旧的固定 80ms/80ms 等待；保留 400ms 超时兜底。**不覆盖** ESPHome 自己的 GAP 回调，`bluetooth_proxy` 与扫描完全保留。
- **统一广告所有权**：移除了也会裸调 `esp_ble_gap_start_advertising` 的 `ble_adv_proxy` 外部组件；最大发射功率由 `ble_tx` 通过 `esp_ble_tx_power_set` 直接设置，消除双广告管理器抢状态机的问题。
- **双队列公平调度**：Mesh 与 Midea 分队列；Mesh 有任务等待时最多连续放行 2 个 Midea 任务；美的控制帧与 END 帧打包为同一个 Job，不会被 Mesh 插到中间。
- **队列保护**：容量上限 24（含正在执行任务），记录丢弃、发送数量、排队等待、任务耗时、高水位与 GAP 超时计数。
- **扫描占空比**：`interval: 120ms / window: 75ms`（62.5%），`active: false`，提升广播接收率同时避免 SCAN_REQ 抢占发射。
- **单核稳定性**：`CONFIG_FREERTOS_UNICORE: y`，4MB flash；`main` / `workbuuy` 使用 Arduino 框架，本分支 `esp-idf` 使用 ESP-IDF 框架（框架差异与优势对比见 [ESP_IDF_MIGRATION.md](ESP_IDF_MIGRATION.md)）。

### 4.2 小米 Mesh 本地引擎

`xiaomi_mesh.h` + `mesh_devices.h` 提供本地加密/Mesh PDU 封装，密钥与源地址编译期写入；`mesh_set_sender` 注入 `ble_tx`。`mesh_devices.h` 由 `generate.py` 按板生成，保证每块板 `src_addr` 唯一递增，避免 SEQ 重放冲突。

> SIG Mesh SEQ 为 24 位单调递增（上限 16777215），**不能随意调低**；到顶的规范做法是全网同步 IV Update（IV Index +1，SEQ 归零），兜底为全量重新配网。

### 4.3 多板配置生成

`devices.yaml` 是唯一手工维护的配置源。`generate.py` 读取 `board_count` 与 `board_rules` 自动展开板子，渲染 `ble_gateway_<N>.yaml`、`midea_ble_controller.h`、`mesh_devices.h`、`xiaomi_mesh.h`，并在 CI 中按板生成构建矩阵。关键 Jinja2 模板必须以仓库文件为准，不依赖过期内嵌副本。

---

## 5. 如何设置与配置

### 5.1 首次准备

1. 克隆仓库：`git clone https://github.com/xxcccccccdswvbna/esp32-wroom-32e-2.git`
2. 创建 `secrets.yaml`（**不要提交到 Git**，CI 使用仓库已有 Secrets）：
   ```yaml
   wifi_ssid: "你的WiFi名称"
   wifi_password: "你的WiFi密码"
   ```
3. 确认 Python 依赖：`pip install esphome pyyaml jinja2`

### 5.2 修改设备与房间（仅编辑 `devices.yaml`）

- `board_count`：固件数量总开关（1~64），改这一个数字即可增减板子。
- `board_rules`：命名前缀、起始编号、Mesh `src_addr` 起始、输出文件名前缀。
- `devices`：美的房间表（`id` / `name` / `mac` / 巴法云 `light_topic` / `fan_topic`）。
- `mesh`：小米 Mesh `net_key` / `app_key` / `iv_index` / `seq_start` / 可本地控制的灯地址表。
- `board_overrides`：只写与默认规则不同的板子，例如 `ble-4` 设置 `with_button: true`。`src_addr` 覆盖时必须全局唯一。

改完推送到 `main`，CI 自动重新生成并编译全部板型。

### 5.3 HA 侧设置

1. 安装官方 `esphome_xiaomi_mesh` 集成（**无需任何补丁**）。
2. ESPHome 集成会自动发现 `ble-3` 与 `ble-4` 设备；确认 `light/fan/select.cct2_*` 实体可用。
3. 在集成的 `proxies` 中保留主 Mesh 网关的直连项（当前为 `192.168.6.74:6053`），其余板由 `*_send_mesh_pdu` 服务自动发现并作为兜底。
4. 多路按键触发的自动化如需去重，在接收端使用 `delay: 0.25` + `mode: restart`，**不要删除任一事件源**（保留蓝牙网关 / 本地 / 云端冗余）。
5. 可选的发射功率调整（运行时生效）：
   ```yaml
   service: esphome.ble_4_ble_tx_power
   data:
     mesh_level: 3      # 0=N12 .. 7=P9
     midea_level: 7     # 美的保持最大
   ```

---

## 6. 如何构建固件

### 6.1 本地构建（调试用）

```bash
# 只生成 ble-4 配置（避免多板 mesh_devices.h 互相覆盖）
python generate.py ble-4

# 可选：注入构建时间
sed -i 's|build_time: .*|build_time: "手动构建"|' ble_gateway_4.yaml

# 中文显示名实体身份补丁（CI 中也会执行）
python scripts/patch_esphome_identity.py

# 编译
esphome compile ble_gateway_4.yaml
```

产物路径：`.esphome/build/ble-4/.pioenvs/ble-4/firmware.bin`（OTA）与 `firmware.factory.bin`（首次烧录）。

> 本地构建需要 `secrets.yaml`，且不同板的 `mesh_devices.h` 的 `src_addr` 不同，因此每次只生成一块板的配置；CI 的每个 matrix job 也是独立 runner，互不覆盖。

### 6.2 CI 自动构建（正式方式）

`.github/workflows/build.yml` 在推送到 `main` 时自动运行：

1. **prepare**：`python generate.py --emit-matrix` 生成构建矩阵，`--emit-release-body` 生成发布说明。
2. **build**：每块板独立 checkout → `generate.py <board>` → 注入北京时间与 `v<run_number>` → `patch_esphome_identity.py` → `esphome compile` → 校验 `firmware.bin` 非空 → 命名为 `<label>-r<run_number>.bin` 上传 Artifact。
3. **release**：仅在 `refs/heads/main` 执行，下载全部 Artifact 与发布说明，创建 tag `v<run_number>-<北京时间>`，把 `.bin` / `.factory.bin` 作为正式 GitHub Release 附件发布。

也可以到 Actions 页面手动 `Run workflow`（`workflow_dispatch`）；只有 `main` 分支的运行会创建正式 Release。

---

## 7. 如何发布与 OTA 升级

### 7.1 发布正式固件的标准流程

1. 在 `feature/*` 分支开发并自测。
2. 合并到 `main`（或直接从 `main` 提交）。
3. 推送 `main` → 自动触发 CI → 等待 prepare / 全部 build job 成功。
4. 在 GitHub Releases 页面下载正式 Release 中对应板型的 `<label>-r<N>.bin`。
5. 网页 OTA 升级：打开 `http://<板子IP>/update`，上传 OTA `.bin`，显示 `Update Successful!` 后等待重启。
6. 在 HA 中检查 `sensor.<前缀>_build_time` 与功能实体，确认升级生效。

### 7.2 固件文件选择

| 文件 | 用途 |
|---|---|
| `<label>-r<N>.bin` | **OTA 在线升级**（`http://<IP>/update` 或 HA ESPHome 集成 OTA） |
| `<label>-r<N>.factory.bin` | **首次 USB/串口烧录**（含分区表与 bootloader） |

> 各板 `name` 不同，**不能互刷**（例如不能把 `ble-4` 的固件刷到 `ble-3`）。请按设备名选择对应文件。

### 7.3 回滚

每次 OTA 前建议保留当前正在使用的 `.bin` 副本。若新固件异常，可通过同一 `/update` 页面重新上传旧版 OTA 固件回退；首次烧录需使用 `.factory.bin`。

---

## 8. 验证状态与已知限制

### 8.1 已实机验证（r490，2026-12-24）

- 双板 `ble-3-nobtn-r490.bin` / `ble-4-btn-r490.bin` 均通过 GitHub Actions 编译并 OTA 上线；修复餐厅/次卧旧版广播布局解析后，四房间灯光/风扇状态与传感器全部正常显示并可控（餐厅、次卧色温 3500K/5500K 实测稳定，灯与风扇开关均跟随广播）。
- HA 客厅灯 3000K / 5000K 色温设置稳定不跳回；明亮 / 柔和场景、风扇开关 / 6 档 / 正反转 / 自然风预设正常。
- 小米 Mesh 与美的 6 轮并发控制全部成功：Mesh 0.02~0.07s、美的色温 0.03~0.31s、风扇 1.6~4.5s（广播回填周期）；HA 日志无 `gap event timeout` / `queue full` / `ESPHome ADV TX failed` 告警。
- 主卧/客厅等关键 `binary_sensor` 在断电 60 秒无广播后转为 `unknown`，不会显示断电前的旧状态。

### 8.2 已知限制

- 未做长时间高负载连续压测，不宣称具体吞吐或长期稳定性数值。
- 场景 `自定义` 不发 BLE 命令，仅靠广播亮度字节回填；并发关灯瞬间可能仍显示 `明亮`，单独点选或调一次亮度即恢复。
- `ble_tx_power` / `ble_tx_mesh_duration` 是运行时设置，重启后恢复默认（两路 P9、Mesh 300ms）；如需固化需写入配置重新编译。
- `ble_adv_proxy` 已从固件移除（其 4 个 HA 集成条目原已全部禁用、零自动化调用），相关 raw 广播事件不再产生。

---

## 9. 故障排查

| 现象 | 排查方向 |
|---|---|
| 某个房间一直 `unknown` | 广播布局不兼容：确认已升级到包含双格式解析的 r490+ 固件；`parse_ble_advertisement` 按 MAC 任意偏移扫描并兼容 alt/旧版两种布局 |
| 色温设置后跳回 6500K | 检查是否仍使用旧固件；确认 `0xFF` 广播占位未被当作有效色温、节点 `Build Time` 是否为新版本 |
| 按键一次触发既开又关 | 多路事件源（UniHome / 米家云 / 本地）100ms 内重复上报；检查对应自动化是否有 `delay: 0.25` + `mode: restart`；不要删事件源 |
| 断电后 HA 仍显示"开" | 检查 `binary_sensor.*_deng_guang_zhuang_tai` / `*_feng_shan_zhuang_tai` 是否转为 `unknown`（60s 无广播失效） |
| 小米 Mesh 命令无反应 | 检查 HA `sensor.esphome_xiaomi_ble_mesh_active_gatt_proxy` 的 `adv_tx_proxies` / `cluster_primary`；确认 ble-3 在线且 Mesh SEQ 未到顶；必要时检查 `xiaomihub` 的 `mesh_seq.json` |
| OTA 后功能异常 | 确认刷的是对应板型固件；通过 `/update` 重刷上一版 OTA 备份回退 |
| 要查看节点原生日志 | `logger: level: INFO`（`homlux_ble_tx` 的 DEBUG 队列细节不输出）；可用 `aioesphomeapi` 直连 6053 订阅日志 |
| 编译失败 `ble_id` / `min(int, int32_t&)` | 确认 `components/ble_tx/__init__.py` 已声明 `CONF_BLE_ID`，并已包含 `28c8a7b` / `4eed5ed` 之后的修复 |

---

## 相关文档

- [固件优化记录与验证状态](OPTIMIZATION_LOG.md)
- [早期升级说明（历史参考）](README_UPGRADE.md)
