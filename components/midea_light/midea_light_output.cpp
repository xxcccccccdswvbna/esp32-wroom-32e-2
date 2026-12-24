#include "midea_light_output.h"
#include <algorithm>
#include <cmath>

void midea_light_set_state(int idx, bool on, int brightness, int kelvin, bool brightness_changed, bool color_temp_changed);

namespace esphome {
namespace midea_light {

void MideaLightOutput::sync_from_device(light::LightState *state, bool on, float brightness, float kelvin) {
  if (state == nullptr) return;

  // BLE is an external state report, never a light-control request.
  // set_external_state() updates and publishes HA state without scheduling
  // LightOutput::write_state(), so it cannot echo a BLE command back to the lamp.
  this->last_command_on_ = on;
  this->last_command_brightness_ = std::max(1, std::min(100,
      static_cast<int>(std::lround(brightness * 100.0f))));
  this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;

  light::LightColorValues values = state->remote_values;
  values.set_color_mode(light::ColorMode::COLOR_TEMPERATURE);
  values.set_state(on);
  values.set_brightness(std::max(0.01f, std::min(1.0f, brightness)));
  values.set_color_temperature_kelvin(std::max(2700.0f, std::min(6500.0f, kelvin)));
  // Update both frontend snapshots and publish without scheduling an output write.
  state->remote_values = values;
  state->current_values = values;
  state->publish_state();
}

void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin) {
  if (state == nullptr || state->get_output() == nullptr) return;
  auto *output = static_cast<MideaLightOutput *>(state->get_output());
  output->sync_from_device(state, on, brightness, kelvin);
}

void MideaLightOutput::sync_color_temp_from_device(light::LightState *state, float kelvin) {
  if (state == nullptr) return;

  // Preserve current ON/OFF and brightness; only replace the reported CCT.
  this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;
  light::LightColorValues values = state->remote_values;
  values.set_color_mode(light::ColorMode::COLOR_TEMPERATURE);
  values.set_color_temperature_kelvin(std::max(2700.0f, std::min(6500.0f, kelvin)));
  // Update both frontend snapshots and publish without scheduling an output write.
  state->remote_values = values;
  state->current_values = values;
  state->publish_state();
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
  // ESPHome current_values_as_ct() returns a normalized 0..1 position
  // between the light's min/max mired limits, NOT a mired value.
  float color_temperature_ratio = 0.5f;
  float brightness = 0.5f;

  state->current_values_as_binary(&is_on);
  state->current_values_as_ct(&color_temperature_ratio, &brightness);

  const auto traits = state->get_traits();
  const float min_mireds = traits.get_min_mireds();
  const float max_mireds = traits.get_max_mireds();
  const float color_temperature_mireds =
      min_mireds + color_temperature_ratio * (max_mireds - min_mireds);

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
