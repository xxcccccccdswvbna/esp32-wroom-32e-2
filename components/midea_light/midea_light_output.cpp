#include "midea_light_output.h"
#include <algorithm>
#include <cmath>

void midea_light_set_state(int idx, bool on, int brightness, int kelvin);

namespace esphome {
namespace midea_light {

void MideaLightOutput::write_state(light::LightState *state) {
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

  // 0x5B carries brightness and color temperature together. The controller
  // sends one combined parameter command (plus its paired END frame).
  ::midea_light_set_state(this->room_index_, is_on, brightness_pct, kelvin);
}

}  // namespace midea_light
}  // namespace esphome
