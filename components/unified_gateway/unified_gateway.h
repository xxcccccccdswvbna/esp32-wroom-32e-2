#pragma once
// Unified gateway core (refactor/unified-gateway, stage 2 skeleton).
// Device / model / protocol separation with fixed-capacity storage:
// no heap growth per device, no task per device, ESP32 4MB/no-PSRAM friendly.
// Header-only and framework-free so it can be host-tested and later wired
// into ESPHome components without dragging Arduino/ESP-IDF headers in.
#include <cstdint>
#include <cstring>

namespace unified_gateway {

enum class Protocol : uint8_t { kXiaomiMesh, kMideaBle };
enum class Source : uint8_t { kHomeAssistant, kLocalWeb, kBemfa, kPhysicalKey, kInternal };
enum class Availability : uint8_t { kUnknown, kOnline, kOffline };

// Capability bitmask: 2 bytes per model instead of 9 bools (RAM-tight ESP32).
enum Capability : uint16_t {
  kCapLight = 1 << 0, kCapBrightness = 1 << 1, kCapColorTemp = 1 << 2,
  kCapFan = 1 << 3, kCapFanReverse = 1 << 4, kCapNatureWind = 1 << 5,
  kCapEcoWind = 1 << 6, kCapTimer = 1 << 7, kCapScene = 1 << 8,
};
using Capabilities = uint16_t;

struct Model {
  const char *id;        // e.g. "fan_light_v1"
  Protocol protocol;
  Capabilities caps;
};

struct DeviceState {
  bool has_reported{false};  // false => reported is unknown, never fake it
  bool power{false};
  uint8_t brightness_pct{0};   // 0..100
  uint16_t kelvin{0};          // 2700..6500
  uint8_t fan_speed{0};        // 0..6
  bool fan_reverse{false};
  uint8_t wind_mode{0};        // 0 normal, 1 nature, 2 eco
  uint32_t reported_ms{0};
};

struct Device {
  const char *id;       // stable unique id, e.g. "midea_bedroom_01"
  const char *name;
  const char *room;
  const Model *model;
  uint64_t address;     // Midea MAC (48-bit) or Xiaomi unicast addr
  DeviceState desired;
  DeviceState reported;
  Availability availability{Availability::kUnknown};
};

enum class CommandKind : uint8_t {
  kPower, kBrightness, kColorTemp, kFanSpeed, kFanReverse, kWindMode, kTimer, kScene
};

struct Command {
  const char *device_id;
  CommandKind kind;
  int32_t value;
  Source source;
  uint8_t priority;  // 0 highest (power), larger = lower
};

inline uint8_t default_priority(CommandKind kind) {
  switch (kind) {
    case CommandKind::kPower: return 0;
    case CommandKind::kFanSpeed:
    case CommandKind::kWindMode:
    case CommandKind::kFanReverse: return 1;
    case CommandKind::kBrightness:
    case CommandKind::kColorTemp:
    case CommandKind::kScene: return 2;
    case CommandKind::kTimer: return 3;
  }
  return 3;
}

inline bool capability_allows(Capabilities c, CommandKind kind) {
  switch (kind) {
    case CommandKind::kPower: return c & (kCapLight | kCapFan);
    case CommandKind::kBrightness: return c & kCapBrightness;
    case CommandKind::kColorTemp: return c & kCapColorTemp;
    case CommandKind::kFanSpeed: return c & kCapFan;
    case CommandKind::kFanReverse: return c & kCapFanReverse;
    case CommandKind::kWindMode: return c & (kCapNatureWind | kCapEcoWind);
    case CommandKind::kTimer: return c & kCapTimer;
    case CommandKind::kScene: return c & kCapScene;
  }
  return false;
}

// Fixed-capacity registry: capacity is a compile-time budget, not a device
// count baked into logic. Raise it only with measured RAM/Flash headroom.
template <size_t kCapacity = 32>
class Registry {
 public:
  bool add(const Device &device) {
    if (device.id == nullptr || device.model == nullptr || count_ >= kCapacity) return false;
    if (find(device.id) != nullptr) return false;  // duplicate id
    devices_[count_++] = device;
    return true;
  }
  Device *find(const char *id) {
    if (id == nullptr) return nullptr;
    for (size_t i = 0; i < count_; i++)
      if (std::strcmp(devices_[i].id, id) == 0) return &devices_[i];
    return nullptr;
  }
  size_t count() const { return count_; }
  Device *at(size_t i) { return i < count_ ? &devices_[i] : nullptr; }

  // Record a command as desired state only. Reported state changes solely
  // via report() from real device feedback.
  bool apply_desired(const Command &cmd) {
    Device *d = find(cmd.device_id);
    if (d == nullptr || !capability_allows(d->model->caps, cmd.kind)) return false;
    switch (cmd.kind) {
      case CommandKind::kPower: d->desired.power = cmd.value != 0; break;
      case CommandKind::kBrightness:
        if (cmd.value < 0 || cmd.value > 100) return false;
        d->desired.brightness_pct = static_cast<uint8_t>(cmd.value); break;
      case CommandKind::kColorTemp:
        if (cmd.value < 2700 || cmd.value > 6500) return false;
        d->desired.kelvin = static_cast<uint16_t>(cmd.value); break;
      case CommandKind::kFanSpeed:
        if (cmd.value < 0 || cmd.value > 6) return false;
        d->desired.fan_speed = static_cast<uint8_t>(cmd.value); break;
      case CommandKind::kFanReverse: d->desired.fan_reverse = cmd.value != 0; break;
      case CommandKind::kWindMode:
        if (cmd.value < 0 || cmd.value > 2) return false;
        if (cmd.value == 1 && !(d->model->caps & kCapNatureWind)) return false;
        if (cmd.value == 2 && !(d->model->caps & kCapEcoWind)) return false;
        d->desired.wind_mode = static_cast<uint8_t>(cmd.value); break;
      case CommandKind::kTimer:
      case CommandKind::kScene: break;  // transient, no persistent desired field
    }
    return true;
  }

  bool report(const char *id, const DeviceState &state, uint32_t now_ms) {
    Device *d = find(id);
    if (d == nullptr) return false;
    d->reported = state;
    d->reported.has_reported = true;
    d->reported.reported_ms = now_ms;
    d->availability = Availability::kOnline;
    return true;
  }

  // 60s without real feedback => offline/unknown, matching current firmware.
  void tick_availability(uint32_t now_ms, uint32_t timeout_ms = 60000) {
    for (size_t i = 0; i < count_; i++) {
      Device &d = devices_[i];
      if (!d.reported.has_reported) {
        d.availability = Availability::kUnknown;
      } else if (now_ms - d.reported.reported_ms > timeout_ms) {
        d.availability = Availability::kOffline;
      }
    }
  }

 private:
  Device devices_[kCapacity]{};
  size_t count_{0};
};

// Single command channel for HA / local Web / Bemfa / physical keys.
// Fixed-size ring queue, priority-aware dequeue, no heap, no extra task:
// the ESPHome main loop drains it. Full queue drops lowest priority first.
template <size_t kQueueCapacity = 16>
class Dispatcher {
 public:
  using Handler = bool (*)(const Command &, void *);
  void set_handler(Handler h, void *ctx) { handler_ = h; ctx_ = ctx; }
  bool submit(const Command &cmd) {
    if (count_ >= kQueueCapacity) {
      // Evict the lowest-priority queued command if the new one outranks it.
      size_t worst = 0;
      for (size_t i = 1; i < count_; i++)
        if (queue_[i].priority > queue_[worst].priority) worst = i;
      if (cmd.priority >= queue_[worst].priority) return false;
      queue_[worst] = cmd;
      return true;
    }
    queue_[count_++] = cmd;
    return true;
  }
  // Drain one highest-priority command per call (bounded loop time).
  bool dispatch_one() {
    if (count_ == 0 || handler_ == nullptr) return false;
    size_t best = 0;
    for (size_t i = 1; i < count_; i++)
      if (queue_[i].priority < queue_[best].priority) best = i;
    Command cmd = queue_[best];
    queue_[best] = queue_[--count_];
    return handler_(cmd, ctx_);
  }
  size_t pending() const { return count_; }

 private:
  Command queue_[kQueueCapacity]{};
  size_t count_{0};
  Handler handler_{nullptr};
  void *ctx_{nullptr};
};

// Validate against model capabilities, record desired state, then queue.
// Execution stays with the protocol driver via Dispatcher handler.
template <size_t kRegCapacity, size_t kQueueCapacity>
inline bool submit_validated(Registry<kRegCapacity> &reg,
                             Dispatcher<kQueueCapacity> &disp,
                             const Command &cmd) {
  return reg.apply_desired(cmd) && disp.submit(cmd);
}

}  // namespace unified_gateway
