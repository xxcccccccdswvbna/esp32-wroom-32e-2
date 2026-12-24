#pragma once
#include "esphome/core/component.h"
#include "esphome/components/esp32_ble/ble.h"
#include <esp_bt.h>
#include <esp_gap_ble_api.h>
#include <cstddef>
#include <deque>
#include <string>
#include <vector>
#include <cstdint>

namespace esphome { namespace ble_tx {
class BLETx : public Component {
 public:
  void setup() override;
  void loop() override;
  // Subscribed via esp32_ble.register_gap_event_handler(): ESPHome dispatches
  // queued GAP events on the main loop, so ESPHome's own GAP handler stays intact.
  void gap_event_handler(esp_gap_ble_cb_event_t event, esp_ble_gap_cb_param_t *param);

  void send_hex(const std::string &hex) { send_mesh_hex(hex); }
  void send_mesh_hex(const std::string &hex);
  void send_midea_hex(const std::string &hex);

  // Power level 0..7 maps to ESP_PWR_LVL_N12..ESP_PWR_LVL_P9 (classic ESP32).
  // Both sources default to 7 (max), matching the old ble_adv_proxy use_max_tx_power.
  void set_mesh_tx_power(int level);
  void set_midea_tx_power(int level);
  void set_mesh_duration_ms(uint32_t ms);
  int mesh_tx_power() const { return mesh_power_level_; }
  int midea_tx_power() const { return midea_power_level_; }
  uint32_t mesh_duration_ms() const { return mesh_duration_ms_; }

  uint32_t mesh_queue_depth() const { return (uint32_t) mesh_queue_.size(); }
  uint32_t midea_queue_depth() const { return (uint32_t) midea_queue_.size(); }
  uint32_t mesh_dropped() const { return mesh_dropped_; }
  uint32_t midea_dropped() const { return midea_dropped_; }
  uint32_t mesh_sent() const { return mesh_sent_; }
  uint32_t midea_sent() const { return midea_sent_; }
  uint32_t last_queue_wait_ms() const { return last_queue_wait_ms_; }
  uint32_t max_queue_wait_ms() const { return max_queue_wait_ms_; }
  uint32_t last_job_duration_ms() const { return last_job_duration_ms_; }
  uint32_t max_job_duration_ms() const { return max_job_duration_ms_; }
  uint32_t queue_high_watermark() const { return queue_high_watermark_; }
  uint32_t gap_timeout_count() const { return gap_timeout_count_; }
 private:
  enum class State : uint8_t { IDLE, CONFIGURING, STARTING, ADVERTISING, STOPPING, GAP };
  enum class Source : uint8_t { MESH, MIDEA };
  struct Job {
    std::string command;
    std::string end;
    uint32_t enqueued_ms{0};
    Source source{Source::MESH};
  };
  static constexpr int kMinPowerLevel = 0;
  static constexpr int kMaxPowerLevel = 7;  // ESP_PWR_LVL_P9 on esp32dev
  static constexpr uint32_t kGapEventTimeoutMs = 400;
  State state_{State::IDLE};
  std::deque<Job> mesh_queue_;
  std::deque<Job> midea_queue_;
  Job current_{};
  Source current_source_{Source::MESH};
  std::vector<uint8_t> data_;
  uint32_t deadline_{0};
  uint32_t job_started_ms_{0};
  uint32_t last_queue_wait_ms_{0};
  uint32_t max_queue_wait_ms_{0};
  uint32_t last_job_duration_ms_{0};
  uint32_t max_job_duration_ms_{0};
  uint32_t mesh_dropped_{0};
  uint32_t midea_dropped_{0};
  uint32_t mesh_sent_{0};
  uint32_t midea_sent_{0};
  uint32_t queue_high_watermark_{0};
  uint32_t gap_timeout_count_{0};
  uint32_t mesh_duration_ms_{300};
  int mesh_power_level_{kMaxPowerLevel};
  int midea_power_level_{kMaxPowerLevel};
  uint8_t phase_{0};
  uint8_t retries_{0};
  uint8_t consecutive_midea_{0};
  bool end_pending_{false};
  bool current_valid_{false};
  void enqueue_(const std::string &hex, Source source);
  size_t queued_total_() const { return mesh_queue_.size() + midea_queue_.size(); }
  uint32_t current_duration_ms_() const;
  void apply_tx_power_();
  void pump_();
  void configure_();
  void start_();
  void stop_();
  void next_phase_();
  void fail_(const char *why);
  static void decode_(const std::string &hex, std::vector<uint8_t> &out);
};
} }
