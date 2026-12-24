#pragma once

#include "esphome/components/light/light_output.h"
#include "esphome/components/light/light_state.h"
#include <cstdint>

namespace esphome {
namespace midea_light {

// Mirrors a real HomLux/Midea BLE lamp state into a native HA light entity.
// sync_from_device() / sync_color_temp_from_device() write snapshots directly
// and publish without scheduling an output write, so BLE reports can never echo
// a command back to the lamp.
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
  void sync_from_device(light::LightState *state, bool on, float brightness, float kelvin, bool sync_ct);
  void sync_color_temp_from_device(light::LightState *state, float kelvin);

 private:
  uint8_t room_index_{0};
  bool first_write_{true};
  bool have_last_command_state_{false};
  bool last_command_on_{false};
  int last_command_brightness_{50};
  int last_command_kelvin_{4600};
};

// Update a mirrored native light from a real Midea BLE state report.
void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin, bool sync_ct);
void midea_light_sync_color_temp(light::LightState *state, float kelvin);

}  // namespace midea_light
}  // namespace esphome
