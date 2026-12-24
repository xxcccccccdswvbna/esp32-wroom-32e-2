#include "ble_tx.h"
#include "esphome/core/log.h"
#include <cctype>
#include <utility>

namespace esphome { namespace ble_tx {
static const char *TAG = "homlux_ble_tx";

void BLETx::setup() {
  data_.reserve(31);
  ESP_LOGI(TAG, "sender ready; GAP event-driven scheduler active; power mesh=%d midea=%d mesh_dur=%ums",
           mesh_power_level_, midea_power_level_, (unsigned) mesh_duration_ms_);
}

void BLETx::set_mesh_tx_power(int level) {
  if (level < kMinPowerLevel) level = kMinPowerLevel;
  if (level > kMaxPowerLevel) level = kMaxPowerLevel;
  mesh_power_level_ = level;
}
void BLETx::set_midea_tx_power(int level) {
  if (level < kMinPowerLevel) level = kMinPowerLevel;
  if (level > kMaxPowerLevel) level = kMaxPowerLevel;
  midea_power_level_ = level;
}
void BLETx::set_mesh_duration_ms(uint32_t ms) {
  if (ms < 100) ms = 100;
  if (ms > 500) ms = 500;
  mesh_duration_ms_ = ms;
}
uint32_t BLETx::current_duration_ms_() const {
  if (current_source_ == Source::MESH) return mesh_duration_ms_;
  return phase_ == 0 ? 500U : 300U;  // Midea timing unchanged
}
void BLETx::apply_tx_power_() {
#ifdef ESP_PWR_LVL_P9
  const int level = current_source_ == Source::MIDEA ? midea_power_level_ : mesh_power_level_;
  esp_ble_tx_power_set(ESP_BLE_PWR_TYPE_ADV, static_cast<esp_power_level_t>(level));
#endif
}

void BLETx::send_mesh_hex(const std::string &hex) { enqueue_(hex, Source::MESH); }
void BLETx::send_midea_hex(const std::string &hex) { enqueue_(hex, Source::MIDEA); }

void BLETx::enqueue_(const std::string &hex, Source source) {
  const size_t split = hex.find('|');
  Job job;
  job.command = split == std::string::npos ? hex : hex.substr(0, split);
  if (split != std::string::npos) job.end = hex.substr(split + 1);
  job.source = source;
  job.enqueued_ms = millis();
  if (job.command.empty()) {
    ESP_LOGW(TAG, "empty %s command rejected", source == Source::MIDEA ? "Midea" : "Mesh");
    if (source == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;
    return;
  }
  // Capacity includes the active transaction. A Midea control+END pair is one job.
  if (queued_total_() + (state_ != State::IDLE ? 1U : 0U) >= 24U) {
    ESP_LOGW(TAG, "queue full: %s job rejected", source == Source::MIDEA ? "Midea" : "Mesh");
    if (source == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;
    return;
  }
  if (source == Source::MIDEA) midea_queue_.push_back(std::move(job));
  else mesh_queue_.push_back(std::move(job));
  const uint32_t depth = (uint32_t) queued_total_() + (state_ != State::IDLE ? 1U : 0U);
  if (depth > queue_high_watermark_) queue_high_watermark_ = depth;
  ESP_LOGD(TAG, "queued %s (mesh=%u midea=%u)", source == Source::MIDEA ? "Midea" : "Mesh",
           (unsigned) mesh_queue_.size(), (unsigned) midea_queue_.size());
  pump_();
}

void BLETx::gap_event_handler(esp_gap_ble_cb_event_t event, esp_ble_gap_cb_param_t *param) {
  if (param == nullptr) return;
  switch (event) {
    case ESP_GAP_BLE_ADV_DATA_RAW_SET_COMPLETE_EVT:
      if (state_ == State::CONFIGURING) {
        if (param->adv_data_raw_cmpl.status == ESP_BT_STATUS_SUCCESS) start_();
        else fail_("adv raw data set failed");
      }
      break;
    case ESP_GAP_BLE_ADV_START_COMPLETE_EVT:
      if (state_ == State::STARTING) {
        if (param->adv_start_cmpl.status == ESP_BT_STATUS_SUCCESS) {
          state_ = State::ADVERTISING;
          deadline_ = millis() + current_duration_ms_();
          ESP_LOGD(TAG, "%s phase %u broadcast %u ms, packet=%u bytes, power=%d",
                   current_source_ == Source::MIDEA ? "Midea" : "Mesh",
                   phase_, (unsigned) current_duration_ms_(), (unsigned) data_.size(),
                   current_source_ == Source::MIDEA ? midea_power_level_ : mesh_power_level_);
        } else {
          fail_("adv start failed");
        }
      }
      break;
    case ESP_GAP_BLE_ADV_STOP_COMPLETE_EVT:
      if (state_ == State::STOPPING) {
        if (param->adv_stop_cmpl.status == ESP_BT_STATUS_SUCCESS) next_phase_();
        else fail_("adv stop failed");
      }
      break;
    default:
      break;
  }
}

void BLETx::loop() {
  const uint32_t now = millis();
  if (state_ == State::IDLE) {
    pump_();
    return;
  }
  if (state_ == State::ADVERTISING) {
    if ((int32_t)(now - deadline_) >= 0) stop_();
    return;
  }
  if (state_ == State::CONFIGURING || state_ == State::STARTING || state_ == State::STOPPING) {
    // Watchdog only: GAP completion normally advances immediately via gap_event_handler().
    if ((int32_t)(now - deadline_) >= 0) fail_("gap event timeout");
    return;
  }
  if (state_ == State::GAP && (int32_t)(now - deadline_) >= 0) {
    if (retries_ > 0) {
      state_ = State::IDLE;
      configure_();
    } else if (end_pending_) {
      state_ = State::IDLE;
      configure_();
    } else {
      if (current_valid_) {
        const uint32_t duration = now - job_started_ms_;
        last_job_duration_ms_ = duration;
        if (duration > max_job_duration_ms_) max_job_duration_ms_ = duration;
        if (current_source_ == Source::MIDEA) ++midea_sent_; else ++mesh_sent_;
      }
      current_valid_ = false;
      current_ = {};
      state_ = State::IDLE;
      pump_();
    }
  }
}

void BLETx::pump_() {
  if (state_ != State::IDLE || (mesh_queue_.empty() && midea_queue_.empty())) return;
  // At most two consecutive Midea jobs while Mesh is waiting.
  if (!mesh_queue_.empty() && (midea_queue_.empty() || consecutive_midea_ >= 2U)) {
    current_ = std::move(mesh_queue_.front());
    mesh_queue_.pop_front();
    current_source_ = Source::MESH;
    consecutive_midea_ = 0;
  } else {
    current_ = std::move(midea_queue_.front());
    midea_queue_.pop_front();
    current_source_ = Source::MIDEA;
    if (consecutive_midea_ < 2U) ++consecutive_midea_;
  }
  phase_ = 0;
  retries_ = 0;
  end_pending_ = false;
  current_valid_ = true;
  job_started_ms_ = millis();
  last_queue_wait_ms_ = job_started_ms_ - current_.enqueued_ms;
  if (last_queue_wait_ms_ > max_queue_wait_ms_) max_queue_wait_ms_ = last_queue_wait_ms_;
  configure_();
}

void BLETx::configure_() {
  const std::string &packet = phase_ == 0 ? current_.command : current_.end;
  if (packet.empty()) {
    if (phase_ == 0 && !current_.end.empty()) {
      phase_ = 1;
      end_pending_ = true;
      configure_();
    } else {
      end_pending_ = false;
      state_ = State::GAP;
      deadline_ = millis() + 200;
    }
    return;
  }
  decode_(packet, data_);
  if (data_.size() < 5 || data_.size() > 31) {
    fail_("raw packet length invalid (must be 5..31)");
    return;
  }
  apply_tx_power_();
  const esp_err_t err = esp_ble_gap_config_adv_data_raw(data_.data(), data_.size());
  if (err != ESP_OK) {
    fail_("config raw advertising data rejected");
    return;
  }
  state_ = State::CONFIGURING;
  deadline_ = millis() + kGapEventTimeoutMs;
}

void BLETx::start_() {
  esp_ble_adv_params_t p{};
  p.adv_int_min = 0x40;
  p.adv_int_max = 0x80;
  p.adv_type = ADV_TYPE_NONCONN_IND;
  p.own_addr_type = BLE_ADDR_TYPE_PUBLIC;
  p.channel_map = ADV_CHNL_ALL;
  p.adv_filter_policy = ADV_FILTER_ALLOW_SCAN_ANY_CON_ANY;
  const esp_err_t err = esp_ble_gap_start_advertising(&p);
  if (err != ESP_OK) {
    fail_("start advertising rejected");
    return;
  }
  state_ = State::STARTING;
  deadline_ = millis() + kGapEventTimeoutMs;
}

void BLETx::stop_() {
  const esp_err_t err = esp_ble_gap_stop_advertising();
  if (err != ESP_OK) {
    fail_("stop advertising rejected");
    return;
  }
  state_ = State::STOPPING;
  deadline_ = millis() + kGapEventTimeoutMs;
}

void BLETx::next_phase_() {
  state_ = State::IDLE;
  if (phase_ == 0 && !current_.end.empty()) {
    phase_ = 1;
    end_pending_ = true;
    deadline_ = millis() + 150;
    state_ = State::GAP;
    return;
  }
  end_pending_ = false;
  deadline_ = millis() + 200;
  state_ = State::GAP;
}

void BLETx::fail_(const char *why) {
  ESP_LOGW(TAG, "%s; source=%s phase=%u retry=%u", why,
           current_source_ == Source::MIDEA ? "Midea" : "Mesh", phase_, retries_);
  if (retries_ < 2) {
    ++retries_;
    state_ = State::GAP;
    deadline_ = millis() + (250U * retries_);
    return;
  }
  ++gap_timeout_count_;
  if (current_source_ == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;
  retries_ = 0;
  current_valid_ = false;
  current_ = {};  // Drop the entire transaction, including its END frame.
  end_pending_ = false;
  state_ = State::GAP;
  deadline_ = millis() + 200;
}

void BLETx::decode_(const std::string &hex, std::vector<uint8_t> &out) {
  out.clear();
  if (out.capacity() < 31) out.reserve(31);
  int high = -1;
  for (char c : hex) {
    if (!std::isxdigit(static_cast<unsigned char>(c))) continue;
    const int v = std::isdigit(static_cast<unsigned char>(c)) ? c - '0' : std::tolower(c) - 'a' + 10;
    if (high < 0) high = v;
    else {
      out.push_back((uint8_t) ((high << 4) | v));
      high = -1;
    }
  }
  if (high >= 0) ESP_LOGW(TAG, "odd hex nibble ignored");
}
} }
