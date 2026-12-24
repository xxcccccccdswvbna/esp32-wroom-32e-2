#include "midea_light_output.h"
#include <algorithm>
#include <cmath>

void midea_light_set_state(int idx, bool on, int brightness, int kelvin,
                           bool brightness_changed, bool color_temp_changed);

namespace esphome {
namespace midea_light {

static constexpr float MIN_KELVIN = 2700.0f;
static constexpr float MAX_KELVIN = 6500.0f;
// BLE CCT reports are quantized to ~15K steps; ignore <=2K baseline jitter
// while keeping 100K HA slider steps always effective.
static constexpr int CCT_TOLERANCE_K = 2;

static light::LightColorValues make_snapshot(const light::LightColorValues &base,
                                             bool on, float brightness, float kelvin) {
  light::LightColorValues values = base;
  values.set_color_mode(light::ColorMode::COLOR_TEMPERATURE);
  values.set_state(on);
  values.set_brightness(std::max(0.01f, std::min(1.0f, brightness)));
  values.set_color_temperature_kelvin(std::max(MIN_KELVIN, std::min(MAX_KELVIN, kelvin)));
  return values;
}

void MideaLightOutput::sync_from_device(light::LightState *state, bool on, float brightness, float kelvin, bool sync_ct) {
  if (state == nullptr) return;

  this->last_command_on_ = on;
  this->last_command_brightness_ = std::max(1, std::min(100,
      static_cast<int>(std::lround(brightness * 100.0f))));
  if (sync_ct) this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;

  // Update both snapshots and publish without scheduling write_state().
  light::LightColorValues values = make_snapshot(state->remote_values, on, brightness, kelvin);
  state->remote_values = values;
  state->current_values = values;
  state->publish_state();
}

void midea_light_sync_state(light::LightState *state, bool on, float brightness, float kelvin, bool sync_ct) {
  if (state == nullptr || state->get_output() == nullptr) return;
  auto *output = static_cast<MideaLightOutput *>(state->get_output());
  output->sync_from_device(state, on, brightness, kelvin, sync_ct);
}

void MideaLightOutput::sync_color_temp_from_device(light::LightState *state, float kelvin) {
  if (state == nullptr) return;

  // Preserve current ON/OFF and brightness; only replace the reported CCT.
  this->last_command_kelvin_ = static_cast<int>(std::lround(kelvin));
  this->have_last_command_state_ = true;
  light::LightColorValues values = make_snapshot(state->remote_values,
      state->remote_values.is_on(), state->remote_values.get_brightness(), kelvin);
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
  // ESPHome performs an initial write during setup. It must not be interpreted
  // as a user command or send an unexpected OFF packet after reboot.
  if (this->first_write_) {
    this->first_write_ = false;
    return;
  }

  const auto traits = state->get_traits();
  const float min_mireds = traits.get_min_mireds();
  const float max_mireds = traits.get_max_mireds();

  // Read the HA target (remote_values), not the interpolating current_values:
  // a single target change must map to one clean BLE command set.
  bool is_on = false;
  float color_temperature_ratio = 0.5f;
  float brightness = 0.5f;
  state->remote_values.as_binary(&is_on);
  state->remote_values.as_ct(min_mireds, max_mireds, &color_temperature_ratio, &brightness);

  // as_ct() returns a normalized 0..1 position between min/max mireds.
  const float mireds = min_mireds + color_temperature_ratio * (max_mireds - min_mireds);
  const int kelvin = mireds > 0.0f
      ? static_cast<int>(std::lround(1000000.0f / mireds))
      : static_cast<int>(MAX_KELVIN);
  const int brightness_pct = std::max(1, std::min(100,
      static_cast<int>(std::lround(brightness * 100.0f))));

  const bool brightness_changed = !this->have_last_command_state_ ||
      brightness_pct != this->last_command_brightness_;
  const bool color_temp_changed = !this->have_last_command_state_ ||
      std::abs(kelvin - this->last_command_kelvin_) > CCT_TOLERANCE_K;

  this->last_command_on_ = is_on;
  this->last_command_brightness_ = brightness_pct;
  this->last_command_kelvin_ = kelvin;
  this->have_last_command_state_ = true;

  ::midea_light_set_state(this->room_index_, is_on, brightness_pct, kelvin,
                          brightness_changed, color_temp_changed);
}

}  // namespace midea_light
}  // namespace esphome
