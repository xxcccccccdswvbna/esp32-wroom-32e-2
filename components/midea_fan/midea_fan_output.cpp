#include "midea_fan_output.h"

// Implemented in the generated midea_ble_controller.h (included by main.cpp).
void midea_fan_set_state(int idx, bool on, int speed,
                         bool direction_changed, bool reverse,
                         bool nature_changed, bool nature);

namespace esphome {
namespace midea_fan {

static int clamp_speed(int speed) {
  if (speed < 1) return 1;
  if (speed > 6) return 6;
  return speed;
}

void MideaFan::control(const fan::FanCall &call) {
  this->apply_preset_mode_(call);
  const auto state = call.get_state();
  const auto speed = call.get_speed();
  const auto direction = call.get_direction();
  const auto oscillating = call.get_oscillating();
  const char *preset = call.has_preset_mode() ? call.get_preset_mode() : nullptr;

  // Selecting a speed on an idle fan also powers it on, matching the previous
  // "speed setting" number entity behavior.
  bool on = state.value_or(speed.has_value() ? true : this->state);
  int spd = clamp_speed(speed.value_or(this->speed > 0 ? this->speed : 1));
  bool direction_changed = direction.has_value();
  bool reverse = direction.value_or(fan::FanDirection::FORWARD) == fan::FanDirection::REVERSE;
  bool nature_changed = oscillating.has_value() || preset != nullptr;
  bool nature = preset != nullptr ? (std::string(preset) == "自然风")
                                  : oscillating.value_or(false);

  midea_fan_set_state(this->room_index_, on, spd,
                      direction_changed, reverse, nature_changed, nature);
}

void MideaFan::sync_state(bool on, int speed, bool reverse, bool nature, bool extra_valid) {
  this->state = on;
  this->speed = clamp_speed(speed);
  if (extra_valid) {
    this->direction = reverse ? fan::FanDirection::REVERSE : fan::FanDirection::FORWARD;
    this->oscillating = nature;
    this->set_preset_mode_(nature ? "自然风" : "手动");
  }
  this->publish_state();
}

void midea_fan_sync_state(MideaFan *fan_entity, bool on, int speed,
                          bool reverse, bool nature, bool extra_valid) {
  if (fan_entity != nullptr)
    fan_entity->sync_state(on, speed, reverse, nature, extra_valid);
}

}  // namespace midea_fan
}  // namespace esphome
