#pragma once
// Midea model layer (item 2): each model owns its capability set and its
// command/state entry points. Existing proven command bytes stay in
// midea_ble_controller.h.j2 unchanged; models only gate which commands and
// wind modes may run. Eco/constant-temp wind are NOT enabled for any model
// until real command + feedback frames are confirmed on hardware.
#include "unified_gateway.h"

namespace unified_gateway {
namespace midea_models {

struct ModelDriver {
  const Model *model;
  bool nature_wind;   // confirmed on current HomLux fan lights
  bool eco_wind;      // unconfirmed: keep false, do not invent frames
  bool const_temp_wind;  // unconfirmed: keep false
};

inline constexpr Model kFanLightV1{
    "fan_light_v1", Protocol::kMideaBle,
    kCapLight | kCapBrightness | kCapColorTemp | kCapFan | kCapFanReverse |
        kCapNatureWind | kCapTimer | kCapScene};
inline constexpr Model kFanLightV3{
    "fan_light_v3", Protocol::kMideaBle,
    kCapLight | kCapBrightness | kCapColorTemp | kCapFan | kCapFanReverse |
        kCapNatureWind | kCapTimer | kCapScene};  // eco added only after capture

inline constexpr ModelDriver kDrivers[] = {
    {&kFanLightV1, true, false, false},
    {&kFanLightV3, true, false, false},
};

inline const ModelDriver *driver_for(const Model *model) {
  for (const auto &d : kDrivers)
    if (d.model == model) return &d;
  return nullptr;
}

// Per-model command gate used before encoding: wind mode 1=nature (confirmed),
// 2=eco (rejected until confirmed), everything else via capability table.
inline bool model_allows(const Model *model, CommandKind kind, int32_t value) {
  if (!capability_allows(model->caps, kind)) return false;
  if (kind == CommandKind::kWindMode) {
    const ModelDriver *d = driver_for(model);
    if (d == nullptr) return false;
    if (value == 1) return d->nature_wind;
    if (value == 2) return d->eco_wind;
    return value == 0;
  }
  return true;
}

}  // namespace midea_models
}  // namespace unified_gateway
