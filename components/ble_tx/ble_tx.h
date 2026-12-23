#pragma once
#include "esphome/core/component.h"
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
  void send_hex(const std::string &hex) { send_mesh_hex(hex); }
  void send_mesh_hex(const std::string &hex);
  void send_midea_hex(const std::string &hex);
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
 private:
  enum class State : uint8_t { IDLE, CONFIGURING, ADVERTISING, STOPPING, GAP };
  enum class Source : uint8_t { MESH, MIDEA };
  struct Job {
    std::string command;
    std::string end;
    uint32_t enqueued_ms{0};
    Source source{Source::MESH};
  };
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
  uint8_t phase_{0};
  uint8_t retries_{0};
  uint8_t consecutive_midea_{0};
  bool end_pending_{false};
  bool current_valid_{false};
  void enqueue_(const std::string &hex, Source source);
  size_t queued_total_() const { return mesh_queue_.size() + midea_queue_.size(); }
  void pump_();
  void configure_();
  void start_();
  void stop_();
  void next_phase_();
  void fail_(const char *why);
  static void decode_(const std::string &hex, std::vector<uint8_t> &out);
};
} }
