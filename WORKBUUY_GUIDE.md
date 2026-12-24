# workbuuy 分支固件说明与构建指南

> 仓库：xxcccccccdswvbna/esp32-wroom-32e-2
> 分支：workbuuy
> 本文按 workbuuy 当前源码审查编写，不将 main 的架构和功能描述套用到本分支。

## 1. 分支定位

workbuuy 是基于 ESP32-WROOM-32E、ESPHome + Arduino 框架的 BLE 网关固件，同时承担：

1. 小米 SIG Mesh：本地生成 Mesh 加密 PDU，通过 BLE 非连接广播（AD Type 0x2A）发送；兼容 HA 现有 esphome_xiaomi_mesh 集成的 send_mesh_pdu 服务。
2. 美的 HomLux：通过 BLE 广播控制餐厅、次卧、主卧、客厅四个房间的灯和风扇，并解析设备广播回填 HA 与巴法云状态。

两套协议共用 ESP32 BLE 控制器。Mesh 与 Midea 分别进入 components/ble_tx 的两个队列，由同一发送状态机串行执行。

**关键边界：workbuuy 当前是 Mesh ADV 广播发送方案，不是小米 Mesh GATT Proxy Client；也不是 main 分支的原生 HA Light/Fan 实体方案。**

## 2. 当前板型

devices.yaml 当前配置 board_count=2：

| 设备 | ESPHome 名称 | HA 前缀 | 变体 | 角色 |
|---|---|---|---|---|
| 第 1 块板 | ble-3 | cct | NO-BUTTON | 无按键网关 |
| 第 2 块板 | ble-4 | cct2 | WITH-BUTTON | 四按键 + 蓝白 LED |

board_rules 负责命名、显示名前缀、Mesh 源地址和输出文件名；board_overrides 将 ble-4 设置为有按键版。每块板生成独立 Mesh src_addr，避免两块板使用相同源地址。两块板共用四个美的房间配置。

不同板型固件不能混刷，应按 Release 文件名选择设备对应的固件。

## 3. 功能清单

### 3.1 小米 Mesh

xiaomi_mesh.h 实现本地 Mesh 加密和 PDU 组装，mesh_devices.h.j2 从 devices.yaml 生成设备地址表。

当前代码包含：
- SIG Mesh 网络层加密、混淆和 Access PDU 组装。
- Generic OnOff、Lightness、CTL 色温及小米 MIoT Set Property 命令生成。
- 本地 Mesh 设备地址表、每板独立源地址。
- mesh_set_sender 将 Mesh 发送入口接入共享 BLE 发送队列。
- HA send_mesh_pdu 服务：接收纯 Net PDU，补 0x2A 广播头后发送。
- mesh_onoff、mesh_brightness、mesh_color_temp 本地 API 服务。

**Mesh 能力边界：**
- 当前下行发送走非连接 ADV 广播。
- 没有实现连接小米 Mesh Proxy 节点、订阅 Proxy Data Out、向 Proxy Data In 写入数据的 GATT Client 链路。
- bluetooth_proxy.active: true 是 ESPHome 标准蓝牙代理配置，不能据此认定实现了小米 SIG Mesh GATT Proxy。
- 不应将本分支描述为“GATT Proxy 优先、ADV 备用”或“完整替代小米 Mesh 中枢”。

### 3.2 美的 HomLux 四房间

当前 devices.yaml 配置餐厅、次卧、主卧、客厅四个房间。每个房间配置 MAC、灯 Topic 和风扇 Topic。

源码支持：
- 灯开关、亮度、色温。
- 风扇开关、1～6 档风速。
- 风扇正反转、自然风、0～6 小时定时。
- 广播解析灯开关、亮度、色温、风扇开关和风速。
- 支持的广播布局中还会解析正反转、自然风和定时反馈。
- 首次收到有效广播时同步状态；超过 60 秒没有有效广播时标记离线。
- 控制命令不直接乐观改写广播状态缓存，HA 状态主要由真实 BLE 广播回填。

### 3.3 Home Assistant 实体结构

workbuuy 使用 templates/room.yaml 为每个房间生成多组独立实体：

| 类型 | 每房间实体 |
|---|---|
| binary_sensor | 灯状态、风扇状态、反转状态、自然风状态 |
| switch | 灯光开关、风扇开关 |
| number | 亮度、色温、风速、风扇定时 |
| sensor | 亮度反馈、色温反馈、风速反馈、定时剩余分钟 |
| button | 风扇正反转切换、自然风切换 |

另有 Build Time、ESPHome Ver、ESP IP、ESP SSID、Wi-Fi 信号、ESP32 温度、运行时间、重启按钮及 BLE 发送统计实体。

这不是单个原生 HA Light/Fan 聚合实体；不要将 main 分支的实体设计描述为 workbuuy 已有能力。

### 3.4 巴法云

- MQTT 连接 bemfa.com:9501。
- 四个房间分别使用 devices.yaml 中的灯 Topic 和风扇 Topic。
- 保留 Topic 与消息格式：灯为 on#亮度#色温 / off，风扇为 on#档位 / off。
- 发布节流 200ms，周期心跳 60 秒。
- 设备离线不等于设备被关闭。HA 在线状态与巴法云最后一次缓存状态是不同语义；离线时不伪造 off 或 unknown 覆盖原 Topic。

### 3.5 网页、API 与 OTA

模板包含 ESPHome 原生 API、自定义服务、Web Server（80 端口）、ESPHome OTA、Wi-Fi、Captive Portal，以及 Mesh、美的和原始广播发送服务。

## 4. BLE 发送调度：workbuuy 实际实现

主要文件：components/ble_tx/ble_tx.h、components/ble_tx/ble_tx.cpp。

- Mesh 与 Midea 使用独立队列，由同一 BLETx 状态机串行配置广播、启动和停止广播。
- 队列容量上限 24，容量计算包含当前正在执行的任务。
- 美的控制帧与 END 帧作为同一个 Job，避免 Mesh 命令插入两帧之间。
- Mesh 队列有等待任务时，最多连续执行两个 Midea Job，随后优先处理 Mesh。
- 统计发送数、丢弃数、队列高水位、最大排队等待和最大任务耗时。

当前使用定时状态机，不是 main 分支的 GAP 完成事件驱动方案：

| 环节 | 当前源码设定 |
|---|---|
| 广播数据配置后等待 | 约 80ms |
| 主控制帧广播 | 500ms |
| 美的 END 帧广播 | 300ms |
| 停止广播后的等待 | 约 80ms |
| 控制帧与 END 帧之间 | 约 150ms |
| 普通任务间隔 | 约 200ms |
| 失败重试 | 最多 2 次，带退避等待 |

广播类型为 ADV_TYPE_NONCONN_IND；扫描参数为 interval 160ms、window 60ms、active false。模板仍引入 NicoIIT/esphome-ble_adv_proxy，并启用 ble_adv_proxy 最大 TX 功率配置。

因此不能将 workbuuy 写成“已移除 ble_adv_proxy”或“完全由 GAP 事件回调驱动”。以上是源码配置，不代表实测空口延迟或长期压力测试结果。

## 5. 四按键版操作

只有 ble-4 / WITH-BUTTON 含四按键与蓝白 LED。按键仍分别服务于小米 Mesh 和美的房间选择，不是额外的美的 HA 实体。

| 按键 | 短按 | 双击 | 长按 |
|---|---|---|---|
| KEY1（GPIO34） | 当前小米灯开关 | 下一盏小米灯 | 小米灯全开 |
| KEY2（GPIO35） | 当前小米灯亮度增加 | 当前小米灯亮度减少 | 小米灯全关 |
| KEY3（GPIO32） | 切换当前美的房间 | 当前房间灯开关 | 当前房间风扇开关 |
| KEY4（GPIO33） | 当前房间风速循环 | 当前房间色温 2700K/6500K 切换 | 与 KEY1 配合执行恢复出厂流程 |

KEY1/KEY2 操作当前选中的小米 Mesh 灯；KEY3/KEY4 操作当前选中的美的房间。KEY2 五连击触发安全重启提示流程。蓝白 LED 用于按键反馈及 HA/API 离线提示。

## 6. 配置与生成

通常只修改 devices.yaml：
- board_count：生成板数。
- board_rules：设备名、显示名、Mesh 源地址起点、输出文件名。
- devices：四个美的房间名称、MAC 和巴法云 Topic。
- mesh：Mesh 网络配置和本地控制灯地址表。
- board_overrides：板型特例，例如 ble-4 启用按键。

generate.py 会检查关键模板和静态组件，使用 midea_ble_controller.h.j2 生成 midea_ble_controller.h，使用 mesh_devices.h.j2 生成带当前板唯一 src_addr 的 mesh_devices.h，再通过 ble_gateway.yaml.j2 和 templates/room.yaml 生成对应板型 YAML。

xiaomi_mesh.h 是生成器保留的内嵌静态实现。关键 Jinja2 模板缺失时应明确失败，不应静默用旧模板替代。

不要将 Mesh 网络密钥、App Key、Wi-Fi 或 MQTT 凭据写入公开说明、截图或提交记录；凭据应由本地 secrets.yaml 和受保护的仓库 Secrets 提供。

## 7. 构建与发布

工作流：.github/workflows/build.yml，名称 Build and Release。

- 推送 workbuuy 分支自动构建。
- Actions 手动运行时必须选择 workbuuy 分支。
- prepare：运行 generate.py --emit-matrix 和 --emit-release-body，并校验矩阵非空。
- build：每块板单独生成配置、注入北京时间和构建版本、运行中文实体身份补丁、执行 ESPHome 编译、校验固件非空并上传 Artifact。
- release：全部板型构建成功后，统一创建 Release 并上传固件。

Tag 格式：v<run_number>-<北京时间 YYYY.MMDD.HHMM>。Release 名称带 workbuuy 标识。

| 文件 | 用途 |
|---|---|
| <label>-r<N>.bin | OTA 在线升级 |
| <label>-r<N>.factory.bin | 首次 USB/串口烧录，仅当该次构建实际生成时提供 |

按设备名选择固件，不能混刷。OTA 前建议保留当前可用版本以便回滚。

## 8. 代码审查发现与限制

### 8.1 色温模板与生成文件不一致（优先修复）

当前仓库同时存在两种内容：
- midea_ble_controller.h：已包含 0xFF 色温占位值处理、6500K 不使用 0xFF、pending Kelvin 保护等较新的逻辑。
- midea_ble_controller.h.j2：仍是较早实现；其 midea_kelvin_to_val() 可能把 6500K 映射为 255（0xFF），也没有静态头文件中的 pending Kelvin 保护。

关键事实：CI 构建时 generate.py 会用 midea_ble_controller.h.j2 重新生成并覆盖 midea_ble_controller.h。因此不能仅凭静态 .h 已有修复，就认定 workbuuy 最终编译产物包含这些修复。应先统一模板与生成结果，再用新构建和实机测试确认。

### 8.2 BLE 时序验证边界

代码有队列、重试和统计，但定时等待并非对所有 GAP 异步完成事件的严格确认。500ms/300ms 是代码设定的广播阶段时长，不是设备收到命令的保证。仅凭源码或 CI 不能证明复杂 2.4GHz 环境下的接收率、端到端延迟或长期稳定性。

### 8.3 Mesh 能力边界

当前实现是本地 Mesh PDU 加密 + ADV 广播发送，尚未实现小米 Mesh GATT Proxy Client 的连接、订阅、写入及断线恢复流程。ESPHome 标准 Bluetooth Proxy 与 Xiaomi SIG Mesh GATT Proxy 是不同能力。

### 8.4 实体模型差异

workbuuy 使用每房间多实体控件组合，不具备 main 文档所述的单个原生 HA Light/Fan 聚合实体模型。设备离线时哪些实体能失效，受 ESPHome 实体类型限制；不能笼统宣称所有实体都会变为 unknown。

## 9. 与 main 分支的区别

| 对比项 | workbuuy | main |
|---|---|---|
| HA 美的实体 | 每房间多个 switch、number、button、sensor、binary_sensor | 原生 light、fan、select 等聚合实体 |
| BLE 发送 | 定时状态机，按固定等待推进 | main 文档记录为 GAP 事件驱动完成通知及超时兜底 |
| 广播管理 | 保留外部 ble_adv_proxy | main 文档记录已移除该外部组件 |
| 扫描参数 | 160ms / 60ms，被动扫描 | main 文档记录 120ms / 75ms，被动扫描 |
| Mesh | 本地加密 PDU + 0x2A ADV 发送 | 使用 main 自己的发送与调度实现；不应据此误认为 GATT Proxy |
| 美的状态 | 广播解析回填、巴法云缓存发布 | main 进一步调整原生实体、色温和广播状态闭环 |
| 构建发布 | workbuuy 分支独立工作流，Release 带 workbuuy 标识 | main 使用自己的正式分支工作流和发布说明 |

两条分支源码、实体模型和 BLE 调度实现不同。不要把 main 的 FIRMWARE_GUIDE.md 当作 workbuuy 的功能承诺，也不要将 workbuuy 的旧实体结构和定时参数套用到 main。

## 10. 维护原则

- 修改 workbuuy 时，以本分支自己的 .j2 模板、devices.yaml、components/ble_tx 和工作流为准。
- 涉及生成逻辑时，检查“模板 → 生成文件 → 最终编译配置”整条链，不能只改生成后的 .h。
- 保留 Xiaomi Mesh、Midea HomLux、HA API、网页、巴法云、OTA 和四按键原有用途；未经确认不删减功能。
- 不将 GATT Proxy、ESP-IDF 迁移或未经实机验证的优化写成已完成能力。
- 每次发布记录分支、Commit、构建编号、北京时间、板型和实际验证结果。

## 相关文件

- README.md：分支入口。
- OPTIMIZATION_LOG.md：已落地优化与验证记录。
- README_UPGRADE.md：早期升级说明，仅作历史参考。
- devices.yaml：板型、房间和 Mesh 设备配置。
- ble_gateway.yaml.j2：主 ESPHome 模板。
- templates/room.yaml：每房间 HA 实体模板。
- midea_ble_controller.h.j2：美的协议与状态控制模板。
- components/ble_tx/：BLE 发送队列与状态机。
- .github/workflows/build.yml：workbuuy 构建与发布工作流。
