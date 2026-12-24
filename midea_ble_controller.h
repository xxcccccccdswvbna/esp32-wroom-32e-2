#pragma once
#include <Arduino.h>  // millis()
#include <algorithm>
#include <climits>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <string>
#include <vector>

// ================================================================
//                    实体同步回调
// ================================================================
struct MideaDevice;
using EntitySyncCallback = std::function<void(int idx, const MideaDevice& dev)>;
static EntitySyncCallback g_sync_callback = nullptr;

static void register_entity_sync(EntitySyncCallback cb) { g_sync_callback = cb; }

// ================================================================
//                    1. HomLux / Midea BLE 协议命令生成
// ================================================================
inline std::vector<uint8_t> midea_encode_table(const std::string &mac) {
    uint8_t hx[6];
    for (int i = 0; i < 6; ++i) hx[i] = (uint8_t) std::stoi(mac.substr(i * 2, 2), nullptr, 16);
    std::vector<uint8_t> tb(16);
    int l = 0, r = 1;
    for (int i = 0; i < 15; ++i) {
        tb[i] = (uint8_t) ((hx[l] + hx[r]) & 0xFF);
        r++;
        if (r == 6) { l++; r = l + 1; }
    }
    tb[15] = 0;
    for (int i = 0; i < 6; ++i) tb[15] = (uint8_t) ((tb[15] + hx[i]) & 0xFF);
    return tb;
}

inline std::string midea_make_packet(const std::string &mac, const std::vector<uint8_t> &values, int flag) {
    auto tb = midea_encode_table(mac);
    uint8_t ch = 0x01, ver = 0x01;
    uint8_t cmd_type = (values.size() > 1) ? 0x01 : 0x00;
    uint8_t chk = (uint8_t) (ch + ver + cmd_type);
    for (auto v : values) chk = (uint8_t) ((chk + v) & 0xFF);
    std::vector<uint8_t> p = {ch, ver, cmd_type};
    for (auto v : values) p.push_back(v);
    while (p.size() < 15) p.push_back(0x00);
    p.push_back(chk);
    const char* H = "0123456789ABCDEF";
    auto th = [&](uint8_t b) -> std::string { return std::string(1, H[b >> 4]) + std::string(1, H[b & 0xF]); };
    std::string s = "0201021BFF114D19" + th((uint8_t) (0x10 | (flag & 0x0F))) + mac + "01";
    int idx = flag & 0x0F;
    for (size_t i = 1; i < 16; ++i) { s += th((uint8_t) (p[i] ^ tb[idx % 16])); idx++; }
    return s;
}

inline std::string midea_end_packet(const std::string &mac, int flag) { return midea_make_packet(mac, {0x00}, flag); }
inline std::string midea_build_cmd(const std::string &mac, const std::vector<uint8_t> &values, int ctrl_f, int end_f) {
    return midea_make_packet(mac, values, ctrl_f) + "|" + midea_end_packet(mac, end_f);
}

inline uint8_t midea_kelvin_to_val(int kelvin) {
    const int k = std::max(2700, std::min(6500, kelvin));
    // Cap at 0xFE (≈6485K): 0xFF is reserved by the lamp as a placeholder /
    // "no valid CCT" marker, so requesting 6500K with 0xFF would be ignored.
    return (uint8_t) std::max(0, std::min(254, (int) std::round((k - 2700.0) * 255.0 / 3800.0)));
}
inline uint8_t midea_pct_to_val(int pct) {
    return (uint8_t) std::round(std::max(1, std::min(100, pct)) * 255.0 / 100.0);
}

inline std::string midea_light_on(const std::string &mac, int pct, int kelvin) { (void) pct; (void) kelvin; return midea_build_cmd(mac, {0x06}, 2, 4); }
inline std::string midea_light_off(const std::string &mac) { return midea_build_cmd(mac, {0x06}, 2, 4); }
// 0x5B is the hardware-proven brightness command on this lamp family. Its third
// byte must carry a valid ("current") CCT value; 0xFF makes the lamp ignore it
// or fall back to 6500K. Color temperature changes always go through 0x55.
inline std::string midea_light_brightness(const std::string &mac, int pct, int current_ct) {
    return midea_build_cmd(mac, {0x5B, midea_pct_to_val(pct), midea_kelvin_to_val(current_ct)}, 2, 4);
}
// Official HomLux standalone brightness command (0x51), kept for reference.
inline std::string midea_light_brightness_only(const std::string &mac, int pct) {
    return midea_build_cmd(mac, {0x51, midea_pct_to_val(pct)}, 2, 4);
}
inline std::string midea_light_color_temp(const std::string &mac, int kelvin) {
    return midea_build_cmd(mac, {0x55, midea_kelvin_to_val(kelvin)}, 7, 12);
}
// HomLux 0x5B preset brightness commands (from idpo/homlux_mini LIGHT_SCENE_MIX).
// Only these two presets are supported by the 1302 fan-light model; 0x19..0x1D
// are ceiling-light-only (on a fan light they control fan speed / nature /
// direction / timer instead). The 3rd byte carries the current valid CCT so
// it never sends 0xFF (lamp placeholder) or a stale color temperature.
inline std::string midea_light_scene(const std::string &mac, const std::string &scene, int current_ct) {
    const uint8_t ct = midea_kelvin_to_val(current_ct);
    if (scene == "明亮") return midea_build_cmd(mac, {0x5B, 0xFF, ct}, 2, 4);
    if (scene == "柔和") return midea_build_cmd(mac, {0x5B, 0x7F, ct}, 2, 4);
    return "";
}

inline std::string midea_fan_on(const std::string &mac, int speed) {
    uint8_t cmd; int cf, ef;
    switch (speed) {
        case 1: cmd = 0x19; cf = 10; ef = 7;  break;
        case 2: cmd = 0x1A; cf = 0;  ef = 5;  break;
        case 3: cmd = 0x81; cf = 13; ef = 5;  break;
        case 4: cmd = 0x88; cf = 8;  ef = 12; break;
        case 5: cmd = 0x85; cf = 10; ef = 12; break;
        case 6: cmd = 0x86; cf = 5;  ef = 1;  break;
        default: return "";
    }
    return midea_build_cmd(mac, {cmd}, cf, ef);
}
inline std::string midea_fan_off(const std::string &mac) { return midea_build_cmd(mac, {0x09}, 8, 15); }
inline std::string midea_fan_nature(const std::string &mac) { return midea_build_cmd(mac, {0x1B}, 3, 9); }
inline std::string midea_fan_reverse(const std::string &mac) { return midea_build_cmd(mac, {0x1C}, 6, 10); }
inline std::string midea_fan_delay(const std::string &mac, int hours) {
    uint8_t cmd = 0;
    switch (hours) {
        case 0: cmd = 0x50; break;
        case 1: cmd = 0x52; break;
        case 2: cmd = 0x53; break;
        case 3: cmd = 0x54; break;
        case 4: cmd = 0x55; break;
        case 5: cmd = 0x57; break;
        case 6: cmd = 0x58; break;
        default: return "";
    }
    return midea_build_cmd(mac, {cmd}, 4, 8);
}

// ================================================================
//                    2. 辅助函数 & 设备模型
// ================================================================
static std::string mac_bytes_to_str(const uint8_t* mac) {
    char buf[13];
    snprintf(buf, sizeof(buf), "%02X%02X%02X%02X%02X%02X", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    return std::string(buf);
}
static int raw_to_percent(uint8_t raw) { return std::max(0, std::min(100, (int) (raw / 255.0f * 100.0f))); }
static int raw_to_kelvin(uint8_t raw) { return 2700 + (3800 * (int) raw) / 255; }

#define DEVICE_COUNT 4

struct MideaDevice {
    const char* name;
    uint8_t mac[6];
    const char* light_topic;
    const char* fan_topic;
    bool light_on = false;
    int brightness = 50;
    int color_temp = 4600;
    // 0xFF in the BLE CCT byte is a placeholder / "no valid CCT" marker, not 6500K.
    bool color_temp_valid = false;
    // Last HA-requested CCT awaiting BLE confirmation. Used only by a subsequent
    // 0x5B brightness command so it cannot revert the lamp to a stale CCT.
    int pending_kelvin = 0;
    uint32_t pending_kelvin_ms = 0;
    bool fan_on = false;
    int fan_speed = 1;
    bool fan_reverse = false;
    bool fan_nature = false;
    bool fan_extra_valid = false;
    int fan_timer_minutes = 0;
    bool fan_timer_valid = false;
    // Last light scene reported by the lamp ("自定义" when none is active).
    std::string scene = "自定义";
    bool online = false;
    bool ever_seen = false;
    uint32_t last_seen_ms = 0;
    // First valid broadcast also syncs HA once, even if it equals the default.
    bool state_initialized = false;
    // Set only while the synchronous HA callback handles a CCT-only BLE update.
    bool native_sync_ct_only = false;
    uint32_t last_publish_ms = 0;
    bool bemfa_pending = false;
    std::string light_up_topic, fan_up_topic, reverse_up_topic, nature_up_topic, timer_up_topic;

    std::string mac_str() const { return mac_bytes_to_str(mac); }

    int effective_color_temp() const {
        if (pending_kelvin > 0 && (uint32_t) (millis() - pending_kelvin_ms) < 15000U)
            return pending_kelvin;
        return color_temp_valid ? color_temp : 4600;
    }

    void set_pending_kelvin(int kelvin) {
        pending_kelvin = std::max(2700, std::min(6500, kelvin));
        pending_kelvin_ms = millis();
    }

    void confirm_color_temp(int kelvin) {
        color_temp = kelvin;
        color_temp_valid = true;
        pending_kelvin = 0;
    }

    std::string cmd_light_on() const { return midea_light_on(mac_str(), brightness, color_temp); }
    std::string cmd_light_off() const { return midea_light_off(mac_str()); }
    std::string cmd_fan_on() const { return midea_fan_on(mac_str(), fan_speed); }
    std::string cmd_fan_off() const { return midea_fan_off(mac_str()); }
    std::string cmd_brightness(int brt) const { return midea_light_brightness(mac_str(), brt, effective_color_temp()); }
    std::string cmd_color_temp(int ct) const { return midea_light_color_temp(mac_str(), ct); }
    bool update_light(bool on, int brt, int ct) {
        bool c = (light_on != on) || (brightness != brt) || (color_temp != ct);
        if (c) { light_on = on; brightness = brt; color_temp = ct; }
        return c;
    }
    bool update_fan(bool on, int spd) {
        bool c = (fan_on != on) || (fan_speed != spd);
        if (c) { fan_on = on; fan_speed = spd; }
        return c;
    }
};

static MideaDevice g_devices[DEVICE_COUNT] = {
    
    {"餐厅", {0}, "ctlight002", "ctfan003"},
    
    {"次卧", {0}, "cwlight002", "cwfan003"},
    
    {"主卧", {0}, "zzwlight002", "zzwfan003"},
    
    {"客厅", {0}, "kktlight002", "kktfan003"}
    
};

static void set_device_mac(int idx, const std::string& mac_str) {
    if (idx < 0 || idx >= DEVICE_COUNT || mac_str.length() != 12) return;
    MideaDevice& dev = g_devices[idx];
    for (int i = 0; i < 6; ++i) {
        auto hexval = [](char c) -> uint8_t {
            if (c >= '0' && c <= '9') return (uint8_t) (c - '0');
            if (c >= 'A' && c <= 'F') return (uint8_t) (c - 'A' + 10);
            if (c >= 'a' && c <= 'f') return (uint8_t) (c - 'a' + 10);
            return 0;
        };
        dev.mac[i] = (uint8_t) ((hexval(mac_str[i * 2]) << 4) | hexval(mac_str[i * 2 + 1]));
    }
    // Cache immutable Bemfa topics once during setup.
    dev.light_up_topic = std::string(dev.light_topic) + "/up";
    dev.fan_up_topic = std::string(dev.fan_topic) + "/up";
    dev.reverse_up_topic = std::string(dev.fan_topic) + "_reverse/up";
    dev.nature_up_topic = std::string(dev.fan_topic) + "_nature/up";
    dev.timer_up_topic = std::string(dev.fan_topic) + "_timer/up";
}

// ================================================================
//                    3. 队列 & MQTT & BLE 解析
// ================================================================
static std::function<void(const std::string&)> g_ble_send_fn = nullptr;
static std::function<void(const char*, const char*)> g_mqtt_pub_fn = nullptr;

static void ble_set_send_function(std::function<void(const std::string&)> fn) { g_ble_send_fn = fn; }
static void mqtt_set_publish_function(std::function<void(const char*, const char*)> fn) { g_mqtt_pub_fn = fn; }

// Commands enter the shared BLETx FIFO together with Xiaomi Mesh frames.
// BLETx keeps a control/END pair inside a single BLE job.
static void ble_queue_add(const std::string& hex) {
    if (hex.empty()) return;
    if (g_ble_send_fn) g_ble_send_fn(hex);
}

// Native HA light command dispatcher. State is never optimistically mutated:
// HA entities follow real BLE broadcasts; pending_kelvin only protects 0x5B
// brightness commands from carrying a cancelled CCT before the next broadcast.
void midea_light_set_state(int idx, bool on, int brightness, int kelvin,
                           bool brightness_changed, bool color_temp_changed) {
    if (idx < 0 || idx >= DEVICE_COUNT) return;
    MideaDevice& dev = g_devices[idx];
    brightness = std::max(1, std::min(100, brightness));
    kelvin = std::max(2700, std::min(6500, kelvin));

    const bool have_live_state = dev.online && dev.ever_seen;
    if (!on) {
        dev.pending_kelvin = 0;
        if (!have_live_state || dev.light_on)
            ble_queue_add(dev.cmd_light_off());
        return;
    }

    if (!have_live_state || !dev.light_on)
        ble_queue_add(dev.cmd_light_on());

    // Capture the CCT to embed in 0x5B BEFORE recording a new pending target:
    // 0x5B must carry the last known-good CCT, while 0x55 applies the new one.
    const int ct_for_brightness = dev.effective_color_temp();
    if (brightness_changed)
        ble_queue_add(midea_light_brightness(dev.mac_str(), brightness, ct_for_brightness));

    if (color_temp_changed) {
        dev.set_pending_kelvin(kelvin);
        ble_queue_add(midea_light_color_temp(dev.mac_str(), kelvin));
    }
}

// Native HA fan command dispatcher. Same one-way state rule as the light:
// never mutate dev.fan_* here; BLE broadcasts are the only state source.
// Direction and natural-wind commands are toggles, so only emit them when the
// last valid broadcast disagrees with the requested target.
void midea_fan_set_state(int idx, bool on, int speed,
                         bool direction_changed, bool reverse,
                         bool nature_changed, bool nature) {
    if (idx < 0 || idx >= DEVICE_COUNT) return;
    MideaDevice& dev = g_devices[idx];
    int spd = std::max(1, std::min(6, speed));
    if (on) {
        ble_queue_add(midea_fan_on(dev.mac_str(), spd));
    } else {
        ble_queue_add(midea_fan_off(dev.mac_str()));
    }
    if (direction_changed && dev.fan_extra_valid && (dev.fan_reverse != reverse))
        ble_queue_add(midea_fan_reverse(dev.mac_str()));
    if (nature_changed && dev.fan_extra_valid && (dev.fan_nature != nature))
        ble_queue_add(midea_fan_nature(dev.mac_str()));
}

// Native HA light-scene select dispatcher.
static void midea_light_scene_send(int idx, const std::string &scene) {
    if (idx < 0 || idx >= DEVICE_COUNT || scene == "自定义") return;
    MideaDevice &dev = g_devices[idx];
    std::string cmd = midea_light_scene(dev.mac_str(), scene, dev.effective_color_temp());
    if (!cmd.empty()) ble_queue_add(cmd);
}

static void device_publish_bemfa(MideaDevice& dev) {
    if (!g_mqtt_pub_fn) return;
    const uint32_t now = millis();
    if (dev.last_publish_ms != 0 && (uint32_t) (now - dev.last_publish_ms) < 200U) {
        dev.bemfa_pending = true;
        return;
    }
    dev.last_publish_ms = now;
    dev.bemfa_pending = false;
    char payload[32];
    if (dev.light_on) {
        snprintf(payload, sizeof(payload), "on#%d#%d", dev.brightness, dev.color_temp);
        g_mqtt_pub_fn(dev.light_up_topic.c_str(), payload);
    } else g_mqtt_pub_fn(dev.light_up_topic.c_str(), "off");
    if (dev.fan_on) {
        snprintf(payload, sizeof(payload), "on#%d", dev.fan_speed);
        g_mqtt_pub_fn(dev.fan_up_topic.c_str(), payload);
    } else g_mqtt_pub_fn(dev.fan_up_topic.c_str(), "off");
    if (dev.fan_extra_valid) {
        g_mqtt_pub_fn(dev.reverse_up_topic.c_str(), dev.fan_reverse ? "on" : "off");
        g_mqtt_pub_fn(dev.nature_up_topic.c_str(), dev.fan_nature ? "on" : "off");
    }
    if (dev.fan_timer_valid) {
        snprintf(payload, sizeof(payload), "%d", dev.fan_timer_minutes);
        g_mqtt_pub_fn(dev.timer_up_topic.c_str(), payload);
    }
}

static void publish_all_devices() {
    for (int i = 0; i < DEVICE_COUNT; ++i) {
        g_devices[i].last_publish_ms = 0;
        g_devices[i].bemfa_pending = false;
        device_publish_bemfa(g_devices[i]);
    }
}

static void tick_bemfa_publish() {
    for (int i = 0; i < DEVICE_COUNT; ++i)
        if (g_devices[i].bemfa_pending) device_publish_bemfa(g_devices[i]);
}

static void tick_device_presence() {
    const uint32_t now = millis();
    for (int i = 0; i < DEVICE_COUNT; ++i) {
        MideaDevice& dev = g_devices[i];
        if (dev.online && (uint32_t) (now - dev.last_seen_ms) >= 60000U) {
            dev.online = false;
            dev.pending_kelvin = 0;
            // Offline affects HA availability only; Bemfa keeps publishing the
            // last cached state through the throttled queue.
            if (g_sync_callback) g_sync_callback(i, dev);
        }
    }
}

static int parse_ble_advertisement(const std::vector<uint8_t>& raw) {
    // ESPHome get_manufacturer_datas() may provide either the full manufacturer
    // value (A8 06 81 53...) or only its vendor payload (81 53...). Anchor at
    // the 0x81 0x53 0x01 header so offsets are independent of the representation.
    size_t payload_pos = raw.size();
    for (size_t pos = 0; pos + 20 <= raw.size(); ++pos) {
        if (raw[pos] == 0x81 && raw[pos + 1] == 0x53 && raw[pos + 2] == 0x01) {
            payload_pos = pos;
            break;
        }
    }
    if (payload_pos == raw.size()) return -1;

    const uint8_t* payload = raw.data() + payload_pos;
    // 20-byte 0x8153 state payload:
    // [0..2] header/version, [3..8] reversed MAC, [11] mode,
    // [12] fan mode, [14] brightness, [15] color temperature,
    // [16..17] delay-off minutes, [18] fan speed.
    for (int idx = 0; idx < DEVICE_COUNT; ++idx) {
        MideaDevice& dev = g_devices[idx];
        if (memcmp(payload + 3, dev.mac, 6) != 0) continue;

        const uint8_t mode = payload[11];
        const uint32_t now = millis();
        const bool came_online = !dev.online;
        dev.last_seen_ms = now;
        dev.ever_seen = true;
        dev.online = true;

        const bool light_on = (mode & 0x01) != 0;
        // Empirical HomLux rule: mode 0x10 / 0x11 means fan off.
        const bool fan_on = (mode != 0x10 && mode != 0x11);
        // 0x5B preset brightness levels reported by the lamp:
        // 0xFF = 明亮, 0x70..0x8F = 柔和, everything else = 自定义.
        const uint8_t brightness_raw = payload[14];
        const std::string scene_now = (brightness_raw >= 0xF0) ? "明亮"
                                    : (brightness_raw >= 0x70 && brightness_raw <= 0x8F) ? "柔和"
                                    : "自定义";
        const bool scene_changed = dev.scene != scene_now;
        dev.scene = scene_now;
        const int brightness = raw_to_percent(brightness_raw);

        // 0xFF is a placeholder / "no valid CCT" marker. Never decode it as
        // 6500K and never let it overwrite the last valid color temperature.
        const bool cct_report_valid = payload[15] != 0xFF;
        const bool had_valid_ct = dev.color_temp_valid;
        const int color_temp = cct_report_valid ? raw_to_kelvin(payload[15]) : dev.color_temp;
        const int fan_speed = (int) payload[18] + 1;

        const bool reverse_now = (mode & 0x20) != 0;
        const bool nature_now = payload[12] == 0x02;
        const int timer_now = ((int) payload[16] << 8) | (int) payload[17];
        const bool extra_changed = !dev.fan_extra_valid ||
            dev.fan_reverse != reverse_now || dev.fan_nature != nature_now ||
            !dev.fan_timer_valid || dev.fan_timer_minutes != timer_now;
        dev.fan_reverse = reverse_now;
        dev.fan_nature = nature_now;
        dev.fan_extra_valid = true;
        dev.fan_timer_minutes = timer_now;
        dev.fan_timer_valid = true;

        const bool on_changed = dev.light_on != light_on;
        const bool brightness_changed = dev.brightness != brightness;
        const bool color_temp_changed = cct_report_valid && (!had_valid_ct || dev.color_temp != color_temp);
        if (cct_report_valid) dev.confirm_color_temp(color_temp);
        const bool light_changed = dev.update_light(light_on, brightness, dev.color_temp);
        const bool fan_changed = dev.update_fan(fan_on, fan_speed);
        const bool first_report = !dev.state_initialized;
        if (first_report) dev.state_initialized = true;

        if (light_changed || fan_changed || color_temp_changed || extra_changed ||
            scene_changed || first_report || came_online) {
            device_publish_bemfa(dev);
            // If only CCT changed, update only the HA color-temperature field.
            dev.native_sync_ct_only = cct_report_valid && color_temp_changed &&
                                      !on_changed && !brightness_changed && !first_report;
            if (g_sync_callback) g_sync_callback(idx, dev);
            dev.native_sync_ct_only = false;
            return idx;
        }
        return -1;
    }
    return -1;
}

static bool parse_mqtt_int(const char* text, int& value) {
    if (text == nullptr || *text == '\0') return false;
    char* end = nullptr;
    const long parsed = strtol(text, &end, 10);
    if (end == text || *end != '\0' || parsed < INT_MIN || parsed > INT_MAX) return false;
    value = (int) parsed;
    return true;
}

static void handle_light_mqtt(int idx, const std::string& p) {
    if (idx < 0 || idx >= DEVICE_COUNT) return;
    MideaDevice& dev = g_devices[idx];
    if (p == "on") {
        dev.light_on = true;
        if (dev.brightness < 1) dev.brightness = 50;
        ble_queue_add(dev.cmd_light_on());
    } else if (p == "off") {
        dev.light_on = false;
        dev.pending_kelvin = 0;
        ble_queue_add(dev.cmd_light_off());
    } else if (p.rfind("on#", 0) == 0) {
        const char* value = p.c_str() + 3;
        char* end = nullptr;
        const long brightness = strtol(value, &end, 10);
        if (end == value || brightness < 1 || brightness > 100) return;
        int color_temp = dev.color_temp;
        if (*end == '#') {
            int parsed_ct = 0;
            if (!parse_mqtt_int(end + 1, parsed_ct) || parsed_ct < 2700 || parsed_ct > 6500) return;
            color_temp = parsed_ct;
        } else if (*end != '\0') return;
        const int previous_ct = dev.effective_color_temp();
        const bool had_valid_ct = dev.color_temp_valid;
        const bool cct_changed = color_temp != (had_valid_ct ? dev.color_temp : 4600);
        dev.brightness = (int) brightness;
        dev.color_temp = color_temp;
        if (cct_changed) dev.set_pending_kelvin(color_temp);
        dev.color_temp_valid = cct_changed || had_valid_ct;
        dev.light_on = true;
        ble_queue_add(midea_light_brightness(dev.mac_str(), dev.brightness, previous_ct));
        if (cct_changed)
            ble_queue_add(midea_light_color_temp(dev.mac_str(), color_temp));
    }
    device_publish_bemfa(dev);
    if (g_sync_callback) g_sync_callback(idx, dev);
}

static void handle_fan_mqtt(int idx, const std::string& p) {
    if (idx < 0 || idx >= DEVICE_COUNT) return;
    MideaDevice& dev = g_devices[idx];
    int value = 0;
    if (p == "on") {
        dev.fan_on = true;
        if (dev.fan_speed < 1) dev.fan_speed = 1;
        ble_queue_add(dev.cmd_fan_on());
    } else if (p == "off") {
        dev.fan_on = false;
        ble_queue_add(dev.cmd_fan_off());
    } else if (p == "reverse") {
        dev.fan_reverse = !dev.fan_reverse;
        dev.fan_extra_valid = true;
        ble_queue_add(midea_fan_reverse(dev.mac_str()));
    } else if (p == "nature") {
        dev.fan_nature = !dev.fan_nature;
        dev.fan_extra_valid = true;
        ble_queue_add(midea_fan_nature(dev.mac_str()));
    } else if (p.rfind("speed#", 0) == 0 && parse_mqtt_int(p.c_str() + 6, value)) {
        if (value >= 1 && value <= 6) {
            dev.fan_on = true;
            dev.fan_speed = value;
            ble_queue_add(midea_fan_on(dev.mac_str(), value));
        }
    } else if (p.rfind("timer#", 0) == 0 && parse_mqtt_int(p.c_str() + 6, value)) {
        if (value >= 0 && value <= 6) {
            dev.fan_timer_minutes = value * 60;
            dev.fan_timer_valid = true;
            ble_queue_add(midea_fan_delay(dev.mac_str(), value));
        }
    } else if (p.rfind("on#", 0) == 0 && parse_mqtt_int(p.c_str() + 3, value)) {
        if (value < 1) value = 1;
        if (value > 6) value = 6;
        dev.fan_on = true;
        dev.fan_speed = value;
        ble_queue_add(midea_fan_on(dev.mac_str(), value));
    }
    device_publish_bemfa(dev);
    if (g_sync_callback) g_sync_callback(idx, dev);
}

static void tick_heartbeat() {
    static uint32_t last_hb = 0;
    const uint32_t now = millis();
    if ((uint32_t) (now - last_hb) < 60000U) return;
    last_hb = now;
    publish_all_devices();
}