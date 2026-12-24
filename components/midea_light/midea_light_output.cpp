#include "midea_light_output.h"
#include <algorithm>
#include <cmath>

void midea_light_set_state(int idx, bool on, int brightness, int kelvin, bool brightness_changed, bool color_temp_changed);

namespace esphome {
namespace midea_light {

void MideaLightOutput::sync_from_device(light::LightState *state, bool on, float brightness, float kelvin) {
  // A BLE report is authoritative. Update the ESPHome frontend state through
  // LightCall, but suppress the output write it schedules to avoid a BLE loop.
  // Refresh the comparison baseline from the actual device report. Keep the
  // guard scoped to perform(): a boolean "next write" can accidentally swallow
  // the next user slider movement if ESPHome emits no write for an unchanged call.
  this->last_command_on_ = on;
  this->last_command_brightness_ = std::max(1, std::min(100,
      static_cast<int>(std::lround(brightness * 100.0f))));
  this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;
  this->syncing_from_device_ = true;
  auto call = state->make_call();
  call.set_state(on);
  call.set_brightness(std::max(0.01f, std::min(1.0f, brightness)));
  call.set_color_temperature(1000000.0f / std::max(1.0f, kelvin));
  call.set_transition_length(0);
  call.perform();
  this->syncing_from_device_ = false;
}

void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin) {
  if (state == nullptr || state->get_output() == nullptr) return;
  auto *output = static_cast<MideaLightOutput *>(state->get_output());
  output->sync_from_device(state, on, brightness, kelvin);
}

void MideaLightOutput::sync_color_temp_from_device(light::LightState *state, float kelvin) {
  if (state == nullptr) return;
  this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;
  this->syncing_from_device_ = true;
  auto call = state->make_call();
  call.set_color_temperature(1000000.0f / std::max(1.0f, kelvin));
  call.set_transition_length(0);
  call.perform();
  this->syncing_from_device_ = false;
}

void midea_light_sync_color_temp(light::LightState *state, float kelvin) {
  if (state == nullptr || state->get_output() == nullptr) return;
  auto *output = static_cast<MideaLightOutput *>(state->get_output());
  output->sync_color_temp_from_device(state, kelvin);
}

void MideaLightOutput::write_state(light::LightState *state) {
  if (this->syncing_from_device_) return;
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

  // Compare HA's new target against the previous HA/device baseline, not the
  // coarse Kelvin value decoded from BLE. The latter is quantized and can hide
  // a real slider change.
  const bool brightness_changed = !this->have_last_command_state_ ||
      brightness_pct != this->last_command_brightness_;
  const bool color_temp_changed = !this->have_last_command_state_ ||
      kelvin != this->last_command_kelvin_;

  this->last_command_on_ = is_on;
  this->last_command_brightness_ = brightness_pct;
  this->last_command_kelvin_ = kelvin;
  this->have_last_command_state_ = true;

  // Native HA uses the HomLux combined 0x5B command so brightness and color
  // temperature are applied atomically in one BLE control transaction.
  ::midea_light_set_state(this->room_index_, is_on, brightness_pct, kelvin,
                          brightness_changed, color_temp_changed);
}

}  // namespace midea_light
}  // namespace esphome
