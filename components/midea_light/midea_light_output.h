#pragma once

#include "esphome/components/light/light_output.h"
#include "esphome/components/light/light_state.h"
#include <cstdint>

namespace esphome {
namespace midea_light {

class MideaLightOutput : public light::LightOutput {
 public:
  void set_room_index(uint8_t room) { this->room_index_ = room; }

  light::LightTraits get_traits() override {
    auto traits = light::LightTraits();
    traits.set_supported_color_modes({light::ColorMode::COLOR_TEMPERATURE});
    traits.set_min_mireds(1000000.0f / 6500.0f);
    traits.set_max_mireds(1000000.0f / 2700.0f);
    return traits;
  }

  void write_state(light::LightState *state) override;
  void sync_from_device(light::LightState *state, bool on, float brightness, float kelvin);

 private:
  uint8_t room_index_{0};
  bool first_write_{true};
  bool suppress_next_write_{false};
};

}  // namespace midea_light
}  // namespace esphome

// Update a mirrored native light from a real Midea BLE state report.
void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin);
