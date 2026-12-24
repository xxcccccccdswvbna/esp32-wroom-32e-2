# ESP32 BLE 网关优化记录

更新时间：2026-12-23  
维护分支：`main`（正式发布分支，完整使用与构建说明见 `FIRMWARE_GUIDE.md`）  
基线提交：`a1887c6117ead63c8d02ca9a6074eb648ae819fc`  
本次代码版本：`b980018a7934ecf8d2ceeb20e1210e622d82bf1a`  
CI 构建：[#338](https://github.com/xxcccccccdswvbna/esp32-wroom-32e-2/actions/runs/51262010805)

> 本文只记录当前分支中能从代码和构建记录确认的内容。代码审查、CI 编译与实机压力测试是不同层级，不把计划中的工作写成已完成。

## 1. 已落地的优化

### 1.1 Xiaomi Mesh / Midea HomLux BLE 发送调度

- 将 Mesh 与 Midea 发送入口分开，使用独立待发送队列。
- 使用统一 BLE 发送状态机串行执行广播发送，避免两个来源各自直接争用发送流程。
- 当 Mesh 队列有等待任务时，限制连续执行的 Midea 任务数，避免 Mesh 长时间得不到发送机会。
- Midea 控制帧与 END 帧保存在同一个 Job 中连续发送，避免被 Mesh 任务插入中间。
- 队列容量上限为 24，容量计算包含当前正在执行的任务；空命令和队列满时会拒绝任务并累计来源对应的丢弃计数。
- 增加发送数量、丢弃数量、队列深度、高水位、排队等待时间和任务耗时统计字段，便于后续观测。
- 将高频入队日志降为 Debug 级别，避免正常高频发送时产生过多常规日志。

涉及文件：`components/ble_tx/ble_tx.cpp`、`components/ble_tx/ble_tx.h`、`ble_gateway.yaml.j2`。

### 1.2 BLE 发送缓冲区与解析开销

- 发送数据缓冲区预留 31 字节容量。
- 十六进制解码改为写入复用的输出缓冲区，减少每次发送创建、返回临时 vector 的开销。
- 广播 manufacturer data 遍历使用引用，避免不必要的容器复制。

涉及文件：`components/ble_tx/ble_tx.cpp`、`components/ble_tx/ble_tx.h`、`ble_gateway.yaml.j2`。

### 1.3 美的设备状态初始化与离线状态

- 首次收到有效 BLE 广播时，即使解析值与默认值相同，也执行一次状态同步，避免 HA 初始状态漏报。
- 使用最近一次有效 BLE 广播时间判断设备在线情况；超过 60 秒未收到广播时转为离线。
- 离线时只让支持状态失效的 HA 二进制传感器进入未知状态，不再对不支持 `invalidate_state()` 的 TemplateSwitch、TemplateSensor、TemplateNumber 调用该接口。
- 设备重新广播后，重新标记在线，并使用 BLE 解析出的真实状态同步，而不是用旧缓存冒充实时状态。

涉及文件：`midea_ble_controller.h.j2`、`ble_gateway.yaml.j2`。

### 1.4 巴法云状态发布保护

- 保留原有状态缓存、Topic 和消息格式。
- 保留 200ms 发布节流与待发布任务处理。
- 保留每 60 秒的全设备缓存状态心跳重发。
- 设备离线只影响 HA 可用性，不应清空尚未完成的巴法云待发布任务。
- 离线期间巴法云仍按原机制发布最后一次缓存状态；这不代表设备断电后的实时状态，也不向原 Topic 伪造 `off` 或 `unknown`。

涉及文件：`midea_ble_controller.h.j2`、`ble_gateway.yaml.j2`。

### 1.5 美的 HomLux 已核实功能与协议行为

- 保留并接入已核实的风扇正反转、自然风、定时功能。
- 保持原有亮度与色温命令的发送顺序，避免一次调节时后续命令读取到已被提前覆盖的色温值。
- MAC 地址初始化采用逐字节十六进制转换。
- 未将未经验证的屏显等功能写入已支持功能清单。

涉及文件：`midea_ble_controller.h.j2`、`templates/room.yaml`、`generate.py`。

### 1.6 多板构建与发布流程

- 根据 `devices.yaml` 动态生成构建矩阵。
- 各设备独立生成配置、编译固件，避免不同板子的 Mesh `src_addr` 在同一构建目录互相覆盖。
- 构建前校验矩阵非空，编译后校验 `firmware.bin` 存在且非空。
- 每个板型独立上传固件产物，所有构建成功后统一创建 Release。
- Release 附带 OTA `.bin` 和首次烧录 `.factory.bin`（以实际产物为准）。

涉及文件：`.github/workflows/build.yml`、`generate.py`。

## 2. 本次修复的关键状态逻辑

设备离线时，两个系统采用不同语义：

| 系统 | 设备离线后的行为 |
|---|---|
| Home Assistant | 对支持失效的二进制状态实体置为未知/不可用 |
| 巴法云 | 保留并按原心跳机制重发最后一次有效缓存状态 |
| BLE 恢复 | 收到真实广播后重新上线，并以广播数据校正状态 |

本次最后修复：`b980018`（`fix: preserve Bemfa pending publish when device goes offline`）。该修改移除了离线时清空 `bemfa_pending` 的操作，不改巴法云 Topic、payload、200ms 节流或 60 秒心跳。

## 3. CI 构建结果

构建 #338：成功。

- Prepare / 动态矩阵生成：成功。
- BLE-3 无按键网关：编译、固件非空检查、产物上传均成功。
- BLE-4 四按键网关：编译、固件非空检查、产物上传均成功。
- Release 创建与四个固件文件上传：成功。

[查看构建 #338](https://github.com/xxcccccccdswvbna/esp32-wroom-32e-2/actions/runs/51262010805)  
[构建 #338 Release](https://github.com/xxcccccccdswvbna/esp32-wroom-32e-2/releases/tag/v338-2026.1223.0608)

## 4. 明确未宣称完成的项目

以下项目曾作为审查方向或后续计划，但当前记录不足以证明已完成实机验证：

- BLE 扫描与广播在真实射频环境中的时序协调效果。
- Mesh 与 HomLux 同时高负载时的端到端延迟基准。
- 长时间连续运行、丢包率和重试成功率压力测试。
- 不同房间、不同距离和复杂 2.4GHz 干扰环境下的稳定性测试。
- CPU、堆内存和峰值内存的前后对比数据。

上述项目不得仅凭编译成功就标记为已验证。

## 5. 保持不变的项目约束

- 保留 Xiaomi Mesh 与 Midea HomLux 原有控制路径。
- 保留原有 K1/K2 四按键独立输入用途，不把它们改作美的灯或风扇控制键。
- 不擅自增加未经设备验证的 HomLux 功能。
- 不改变巴法云原有 Topic 和消息格式。
- 不以离线状态伪造设备的开关状态。
- 保留 HA、巴法云、OTA、Wi-Fi 与网页升级等既有能力。
