# 小米 Mesh 与 BLE 共存机制（阶段 0 审计）

## 现状机制

- 单一 Bluedroid 栈，ESPHome `esp32_ble` 统一初始化；`ble_tx` 通过 `register_gap_event_handler` 订阅 GAP 事件，不覆盖 ESPHome 自身回调。
- 双队列：Mesh 队列与美的队列公平调度，状态机 IDLE→CONFIGURING→STARTING→ADVERTISING→STOPPING→GAP；
  美的控制帧+END 帧原子发送；队列深度/等待/高水位诊断已具备。
- 小米：本地加密生成 Mesh ADV（不依赖 HA/GATT Proxy），`bluetooth_proxy` 被动扫描回传；
  多板同发、HA 侧去重，src_addr 每板唯一防 seq 重放冲突。
- ESP-IDF 下 Bluedroid 专项补丁（gattc 队列/乱序/连接失败）仅非 Arduino 生效，已实机验证并发控制无 gap timeout / queue full。

## 风险与重构要求

- 队列为 `std::deque` 动态增长：重构须设固定容量上限与丢弃/合并策略，命令分优先级（开关 > 亮度/色温连续调节 > 心跳）。
- 扫描、广播、连接三者时分复用同一射频：美的长连接任务不得阻塞 Mesh ADV 接收；发送失败与断线恢复要可观测。
- 不换 NimBLE、不重复初始化 Controller、不按设备建 FreeRTOS 任务；BLE Manager 只做调度协调，不吞协议逻辑。
- 验收：双协议并发压测（Mesh + 美的多房间同时控制）无明显争用，记录队列高水位与 Heap 变化。
