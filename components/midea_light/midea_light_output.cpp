#include "midea_light_output.h"
#include <algorithm>
#include <cmath>

void midea_light_set_state(int idx, bool on, int brightness, int kelvin);

namespace esphome {
namespace midea_light {

void MideaLightOutput::sync_from_device(light::LightState *state, bool on, float brightness, float kelvin) {
  // A BLE report is authoritative. Update the ESPHome frontend state through
  // LightCall, but suppress the output write it schedules to avoid a BLE loop.
  this->suppress_next_write_ = true;
  auto call = state->make_call();
  call.set_state(on);
  call.set_brightness(std::max(0.01f, std::min(1.0f, brightness)));
  call.set_color_temperature(1000000.0f / std::max(1.0f, kelvin));
  call.set_transition_length(0);
  call.perform();
}

void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin) {
  if (state == nullptr || state->get_output() == nullptr) return;
  auto *output = static_cast<MideaLightOutput *>(state->get_output());
  output->sync_from_device(state, on, brightness, kelvin);
}

void MideaLightOutput::write_state(light::LightState *state) {
  if (this->suppress_next_write_) {
    this->suppress_next_write_ = false;
    return;
  }
  // ESPHome performs an initial write during setup. It must not be interpreted
  // as a user command or send an unexpected OFF packet after reboot.
  if (this->first_write_) {
    this->first_write_ = false;
    return;
  }

  bool is_on = false;
  float color_temperature_mireds = 1000000.0f / 4600.0f;
  float brightness = 0.5f;

  state->current_values_as_binary(&is_on);
  state->current_values_as_ct(&color_temperature_mireds, &brightness);

  int kelvin = 4600;
  if (color_temperature_mireds > 0.0f) {
    kelvin = static_cast<int>(std::lround(1000000.0f / color_temperature_mireds));
  }
  const int brightness_pct = std::max(1, std::min(100,
      static_cast<int>(std::lround(brightness * 100.0f))));

  // The controller maps brightness to 0x51 and color temperature to 0x55,
  // each with its own paired END frame, matching the HomLux slider behavior.
  ::midea_light_set_state(this->room_index_, is_on, brightness_pct, kelvin);
}

}  // namespace midea_light
}  // namespace esphome
