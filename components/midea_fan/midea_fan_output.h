#pragma once

#include "esphome/components/fan/fan.h"
#include "esphome/core/component.h"

namespace esphome {
namespace midea_fan {

// Mirrors a real HomLux/Midea BLE fan into a native Home Assistant fan entity.
// control() only enqueues BLE commands; sync_state() publishes state received
// from BLE advertisements, so HA state never drifts ahead of the physical fan.
class MideaFan : public Component, public fan::Fan {
 public:
  void set_room_index(int idx) { this->room_index_ = idx; }

  void setup() override {
    // oscillation = natural wind, speed = 6 levels, direction = forward/reverse.
    // Preset modes expose "手动"/"自然风" directly on the HA fan card.
    this->set_supported_preset_modes({"手动", "自然风"});
    this->traits_ = fan::FanTraits(true, true, true, 6);
    this->wire_preset_modes_(this->traits_);
  }

  fan::FanTraits get_traits() override { return this->traits_; }

  void sync_state(bool on, int speed, bool reverse, bool nature, bool extra_valid);

 protected:
  void control(const fan::FanCall &call) override;

  int room_index_{0};
  fan::FanTraits traits_;
};

void midea_fan_sync_state(MideaFan *fan_entity, bool on, int speed,
                          bool reverse, bool nature, bool extra_valid);

}  // namespace midea_fan
}  // namespace esphome
