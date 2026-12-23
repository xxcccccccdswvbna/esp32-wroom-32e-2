#!/usr/bin/env python3
"""
从 devices.yaml 生成两套固件配置 + 头文件，并补齐所有编译必需的静态文件。
用法: python generate.py

生成:
  ble_gateway.yaml / ble_gateway_button.yaml   两套固件配置
  midea_ble_controller.h / mesh_devices.h       按 devices.yaml 展开的头文件

自动补齐(仅当仓库里缺失时, 用内置副本创建, 不覆盖已有文件):
  xiaomi_mesh.h / templates/room.yaml / components/ble_tx/*

模板查找: 优先仓库里的 .j2, 缺失时用 EMBEDDED_TEMPLATES 内置副本。
=> 完整编译只需仓库里有: generate.py, devices.yaml, secrets.yaml, .github/workflows/build.yml
"""
import os
import yaml
from jinja2 import Environment, FileSystemLoader, DictLoader, ChoiceLoader

# ============ EMBEDDED_TEMPLATES ============
EMBEDDED_TEMPLATES = {
    'midea_ble_controller.h.j2': (
        "#pragma once\n"
        "#include <vector>\n"
        "#include <string>\n"
        "#include <cmath>\n"
        "#include <cstring>\n"
        "#include <cstdint>\n"
        "#include <cstdio>\n"
        "#include <algorithm>\n"
        "#include <functional>\n"
        "#include <Arduino.h> // 确保 Arduino 框架下 millis() 可用\n"
        "\n"
        "// ================================================================\n"
        "//                    实体同步回调\n"
        "// ================================================================\n"
        "struct MideaDevice;\n"
        "using EntitySyncCallback = std::function<void(int idx, const MideaDevice& dev)>;\n"
        "static EntitySyncCallback g_sync_callback = nullptr;\n"
        "\n"
        "static void register_entity_sync(EntitySyncCallback cb) {\n"
        "    g_sync_callback = cb;\n"
        "}\n"
        "\n"
        "// ================================================================\n"
        "//                    1. 美的 BLE 协议 - 指令生成\n"
        "// ================================================================\n"
        "inline std::vector<uint8_t> midea_encode_table(const std::string &mac) {\n"
        "    uint8_t hx[6];\n"
        "    for(int i=0; i<6; i++) hx[i] = std::stoi(mac.substr(i*2, 2), nullptr, 16);\n"
        "    std::vector<uint8_t> tb(16);\n"
        "    int l=0, r=1;\n"
        "    for(int i=0; i<15; i++) {\n"
        "        tb[i] = (hx[l] + hx[r]) & 0xFF;\n"
        "        r++;\n"
        "        if(r==6) { l++; r=l+1; }\n"
        "    }\n"
        "    tb[15] = 0;\n"
        "    for(int i=0; i<6; i++) tb[15] = (tb[15] + hx[i]) & 0xFF;\n"
        "    return tb;\n"
        "}\n"
        "\n"
        "inline std::string midea_make_packet(const std::string &mac, const std::vector<uint8_t> &values, int flag) {\n"
        "    auto tb = midea_encode_table(mac);\n"
        "    uint8_t ch=0x01, ver=0x01;\n"
        "    uint8_t cmd_type = (values.size() > 1) ? 0x01 : 0x00;\n"
        "    uint8_t chk = (ch + ver + cmd_type);\n"
        "    for(auto v : values) chk = (chk + v) & 0xFF;\n"
        "    std::vector<uint8_t> p = {ch, ver, cmd_type};\n"
        "    for(auto v : values) p.push_back(v);\n"
        "    while(p.size() < 15) p.push_back(0x00);\n"
        "    p.push_back(chk);\n"
        "    const char* H = \"0123456789ABCDEF\";\n"
        "    auto th = [&](uint8_t b) -> std::string { return std::string(1, H[b>>4]) + std::string(1, H[b&0xF]); };\n"
        "    std::string s = \"0201021BFF114D19\" + th(0x10 | (flag & 0x0F)) + mac + \"01\";\n"
        "    int idx = flag & 0x0F;\n"
        "    for(size_t i=1; i<16; i++) { s += th(p[i] ^ tb[idx % 16]); idx++; }\n"
        "    return s;\n"
        "}\n"
        "\n"
        "inline std::string midea_end_packet(const std::string &mac, int flag) { return midea_make_packet(mac, {0x00}, flag); }\n"
        "inline std::string midea_build_cmd(const std::string &mac, const std::vector<uint8_t> &values, int ctrl_f, int end_f) {\n"
        "    return midea_make_packet(mac, values, ctrl_f) + \"|\" + midea_end_packet(mac, end_f);\n"
        "}\n"
        "\n"
        "inline uint8_t midea_kelvin_to_val(int kelvin) { return std::max(0, std::min(255, (int)std::round((kelvin - 2700.0) * 255.0 / 3800.0))); }\n"
        "inline uint8_t midea_pct_to_val(int pct) { return std::round(pct * 255.0 / 100.0); }\n"
        "\n"
        "inline std::string midea_light_on(const std::string &mac, int pct, int kelvin) { return midea_build_cmd(mac, {0x5B, midea_pct_to_val(pct), midea_kelvin_to_val(kelvin)}, 2, 4); }\n"
        "inline std::string midea_light_off(const std::string &mac) { return midea_build_cmd(mac, {0x06}, 2, 4); }\n"
        "inline std::string midea_light_brightness(const std::string &mac, int pct, int current_ct) { return midea_build_cmd(mac, {0x5B, midea_pct_to_val(pct), midea_kelvin_to_val(current_ct)}, 2, 4); }\n"
        "inline std::string midea_light_color_temp(const std::string &mac, int kelvin) { return midea_build_cmd(mac, {0x55, midea_kelvin_to_val(kelvin)}, 7, 12); }\n"
        "\n"
        "inline std::string midea_fan_on(const std::string &mac, int speed) {\n"
        "    uint8_t cmd; int cf, ef;\n"
        "    switch(speed) {\n"
        "        case 1: cmd=0x19; cf=10; ef=7;  break; case 2: cmd=0x1A; cf=0;  ef=5;  break;\n"
        "        case 3: cmd=0x81; cf=13; ef=5;  break; case 4: cmd=0x88; cf=8;  ef=12; break;\n"
        "        case 5: cmd=0x85; cf=10; ef=12; break; case 6: cmd=0x86; cf=5;  ef=1;  break;\n"
        "        default: return \"\";\n"
        "    }\n"
        "    return midea_build_cmd(mac, {cmd}, cf, ef);\n"
        "}\n"
        "inline std::string midea_fan_off(const std::string &mac) { return midea_build_cmd(mac, {0x09}, 8, 15); }\n"
        "\n"
        "// ================================================================\n"
        "//                    2. 辅助函数 & 设备模型\n"
        "// ================================================================\n"
        "static std::string mac_bytes_to_str(const uint8_t* mac) {\n"
        "    char buf[13]; snprintf(buf, sizeof(buf), \"%02X%02X%02X%02X%02X%02X\", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]); return std::string(buf);\n"
        "}\n"
        "static int raw_to_percent(uint8_t raw) { int p = (int)(raw / 255.0f * 100.0f); return (p < 0) ? 0 : ((p > 100) ? 100 : p); }\n"
        "static int raw_to_kelvin(uint8_t raw) { int p = (int)(raw / 255.0f * 100.0f); if(p<0)p=0; if(p>100)p=100; return 2700 + (6500 - 2700) * p / 100; }\n"
        "\n"
        "#define DEVICE_COUNT {{ devices | length }}\n"
        "\n"
        "struct MideaDevice {\n"
        "    const char* name;\n"
        "    uint8_t mac[6];\n"
        "    const char* light_topic;\n"
        "    const char* fan_topic;\n"
        "    bool light_on = false;\n"
        "    int brightness = 50;\n"
        "    int color_temp = 4600;\n"
        "    bool fan_on = false;\n"
        "    int fan_speed = 1;\n"
        "    bool online = false;\n"
        "    bool ever_seen = false;\n"
        "    uint32_t last_seen_ms = 0;\n"
        "    // 首次收到有效广播时也同步一次，避免默认值与广播值相同而漏发 HA 初始状态。\n"
        "    bool state_initialized = false;\n"
        "    uint32_t last_publish_ms = 0;\n"
        "    std::string mac_str() const { return mac_bytes_to_str(mac); }\n"
        "    std::string cmd_light_on() const { return midea_light_on(mac_str(), brightness, color_temp); }\n"
        "    std::string cmd_light_off() const { return midea_light_off(mac_str()); }\n"
        "    std::string cmd_fan_on() const { return midea_fan_on(mac_str(), fan_speed); }\n"
        "    std::string cmd_fan_off() const { return midea_fan_off(mac_str()); }\n"
        "    std::string cmd_brightness(int brt) const { return midea_light_brightness(mac_str(), brt, color_temp); }\n"
        "    std::string cmd_color_temp(int ct) const { return midea_light_color_temp(mac_str(), ct); }\n"
        "    bool update_light(bool on, int brt, int ct) { bool c=(light_on!=on)||(brightness!=brt)||(color_temp!=ct); if(c){light_on=on;brightness=brt;color_temp=ct;} return c; }\n"
        "    bool update_fan(bool on, int spd) { bool c=(fan_on!=on)||(fan_speed!=spd); if(c){fan_on=on;fan_speed=spd;} return c; }\n"
        "};\n"
        "\n"
        "static MideaDevice g_devices[DEVICE_COUNT] = {\n"
        "    {% for dev in devices %}\n"
        "    {\"{{ dev.name }}\", {0}, \"{{ dev.light_topic }}\", \"{{ dev.fan_topic }}\"}{% if not loop.last %},{% endif %}\n"
        "    {% endfor %}\n"
        "};\n"
        "\n"
        "static void set_device_mac(int idx, const std::string& mac_str) {\n"
        "    if (idx < 0 || idx >= DEVICE_COUNT || mac_str.length() != 12) return;\n"
        "    for(int i=0; i<6; i++) g_devices[idx].mac[i] = (uint8_t)std::stoi(mac_str.substr(i*2, 2), nullptr, 16);\n"
        "}\n"
        "\n"
        "// ================================================================\n"
        "//                    3. 队列 & MQTT & BLE 解析\n"
        "// ================================================================\n"
        "static std::function<void(const std::string&)> g_ble_send_fn = nullptr;\n"
        "static std::function<void(const char*, const char*)> g_mqtt_pub_fn = nullptr;\n"
        "\n"
        "static void ble_set_send_function(std::function<void(const std::string&)> fn) { g_ble_send_fn = fn; }\n"
        "static void mqtt_set_publish_function(std::function<void(const char*, const char*)> fn) { g_mqtt_pub_fn = fn; }\n"
        "\n"
        "// 美的命令直接进入 BLETx 共享 FIFO，与小米 Mesh 使用同一个发送调度器。\n"
        "// BLETx 会把 control/end 两帧作为同一个 Job 连续发送，避免被 Mesh 帧插入。\n"
        "static void ble_queue_add(const std::string& hex) {\n"
        "    if (hex.empty()) return;\n"
        "    if (g_ble_send_fn) g_ble_send_fn(hex);\n"
        "}\n"
        "\n"
        "// 👇 修复：使用 millis()\n"
        "static void device_publish_bemfa(MideaDevice& dev) {\n"
        "    // 离线时不再把最后一次状态当作实时反馈重复发布。\n"
        "    if (!dev.online || !g_mqtt_pub_fn || millis() - dev.last_publish_ms < 200) return;\n"
        "    dev.last_publish_ms = millis();\n"
        "    std::string lt = std::string(dev.light_topic) + \"/up\";\n"
        "    g_mqtt_pub_fn(lt.c_str(), dev.light_on ? (\"on#\" + std::to_string(dev.brightness) + \"#\" + std::to_string(dev.color_temp)).c_str() : \"off\");\n"
        "    std::string ft = std::string(dev.fan_topic) + \"/up\";\n"
        "    g_mqtt_pub_fn(ft.c_str(), dev.fan_on ? (\"on#\" + std::to_string(dev.fan_speed)).c_str() : \"off\");\n"
        "}\n"
        "\n"
        "static void publish_all_devices() { for (int i = 0; i < DEVICE_COUNT; i++) { g_devices[i].last_publish_ms = 0; device_publish_bemfa(g_devices[i]); } }\n"
        "\n"
        "static void tick_device_presence() {\n"
        "    const uint32_t now = millis();\n"
        "    for (int i = 0; i < DEVICE_COUNT; ++i) {\n"
        "        MideaDevice& dev = g_devices[i];\n"
        "        if (dev.online && (uint32_t)(now - dev.last_seen_ms) >= 60000U) {\n"
        "            dev.online = false;\n"
        "            if (g_sync_callback) g_sync_callback(i, dev);\n"
        "        }\n"
        "    }\n"
        "}\n"
        "\n"
        "static bool midea_device_offline(const MideaDevice& dev) {\n"
        "    return dev.ever_seen && !dev.online;\n"
        "}\n"
        "\n"
        "static int parse_ble_device(const uint8_t* raw, size_t sz, int idx) {\n"
        "    MideaDevice& dev = g_devices[idx];\n"
        "    for (int i = 2; i <= (int)sz - 6; i++) {\n"
        "        if (memcmp(&raw[i], dev.mac, 6) != 0) continue;\n"
        "        int rem = (int)sz - i; if (rem < 16) return -1;\n"
        "        const uint32_t now = millis();\n"
        "        const bool came_online = !dev.online;\n"
        "        dev.last_seen_ms = now;\n"
        "        dev.ever_seen = true;\n"
        "        dev.online = true;\n"
        "        bool l=false; int b=0, c=2700; bool f=false; int s=0;\n"
        "        uint8_t mode = raw[i+8];\n"
        "        bool alt = (mode==0x10||mode==0x11||mode==0x12||mode==0x13||mode==0x20||mode==0x21||mode==0x32||mode==0x33);\n"
        "        if (alt) { l=(mode==0x11||mode==0x13||mode==0x21||mode==0x33); f=(mode==0x12||mode==0x13||mode==0x20||mode==0x21||mode==0x32||mode==0x33); b=raw_to_percent(raw[i+11]); c=raw_to_kelvin(raw[i+12]); s=f?(raw[i+15]+1):0; }\n"
        "        else { if(rem>=8)l=(raw[i+7]==0x01); if(rem>=13)b=raw_to_percent(raw[i+12]); if(rem>=14)c=raw_to_kelvin(raw[i+13]); if(rem>=17)f=(raw[i+16]&0x01)!=0; if(rem>=18&&f)s=raw[i+17]+1; }\n"
        "        if(f&&(s<1||s>6)){int fs=0;if(rem>=16){int t=raw[i+15]+1;if(t>=1&&t<=6)fs=t;}if(fs==0&&rem>=18){int t=raw[i+17]+1;if(t>=1&&t<=6)fs=t;}s=(fs>=1&&fs<=6)?fs:1;}else if(!f)s=0;\n"
        "        bool lc = dev.update_light(l, b, c); bool fc = dev.update_fan(f, s);\n"
        "        const bool first_report = !dev.state_initialized;\n"
        "        if (first_report) dev.state_initialized = true;\n"
        "        if (lc || fc || first_report || came_online) {\n"
        "            device_publish_bemfa(dev);\n"
        "            if (g_sync_callback) g_sync_callback(idx, dev);\n"
        "            return idx;\n"
        "        }\n"
        "        return -1;\n"
        "    }\n"
        "    return -1;\n"
        "}\n"
        "\n"
        "static int parse_ble_advertisement(const std::vector<uint8_t>& raw) { if (raw.size() < 20) return -1; for (int i = 0; i < DEVICE_COUNT; i++) { int idx = parse_ble_device(raw.data(), raw.size(), i); if (idx >= 0) return idx; } return -1; }\n"
        "\n"
        "static void handle_light_mqtt(int idx, const std::string& p) {\n"
        "    if (idx < 0 || idx >= DEVICE_COUNT) return; MideaDevice& dev = g_devices[idx];\n"
        "    if (midea_device_offline(dev)) return;\n"
        "    if (p == \"on\") { dev.light_on = true; if(dev.brightness<1)dev.brightness=50; ble_queue_add(dev.cmd_light_on()); }\n"
        "    else if (p == \"off\") { dev.light_on = false; ble_queue_add(dev.cmd_light_off()); }\n"
        "    else if (p.find(\"on#\") == 0) { std::string r = p.substr(3); size_t pos = r.find('#'); dev.brightness = std::stoi(r.substr(0, pos)); if(pos!=std::string::npos){int v=std::stoi(r.substr(pos+1));if(v>=2700&&v<=6500)dev.color_temp=v;} dev.light_on = true; ble_queue_add(dev.cmd_light_on()); }\n"
        "    device_publish_bemfa(dev); if (g_sync_callback) g_sync_callback(idx, dev);\n"
        "}\n"
        "\n"
        "static void handle_fan_mqtt(int idx, const std::string& p) {\n"
        "    if (idx < 0 || idx >= DEVICE_COUNT) return; MideaDevice& dev = g_devices[idx];\n"
        "    if (midea_device_offline(dev)) return;\n"
        "    if (p == \"on\") { dev.fan_on = true; if(dev.fan_speed<1)dev.fan_speed=1; ble_queue_add(dev.cmd_fan_on()); }\n"
        "    else if (p == \"off\") { dev.fan_on = false; ble_queue_add(dev.cmd_fan_off()); }\n"
        "    else if (p.find(\"on#\") == 0) { int s=std::stoi(p.substr(3)); if(s<1)s=1; if(s>6)s=6; dev.fan_on=true; dev.fan_speed=s; ble_queue_add(dev.cmd_fan_on()); }\n"
        "    device_publish_bemfa(dev); if (g_sync_callback) g_sync_callback(idx, dev);\n"
        "}\n"
        "\n"
        "\n"
        "// 👇 修复：使用 millis()\n"
        "static void tick_heartbeat() { \n"
        "    static uint32_t last_hb = 0; \n"
        "    if (millis() - last_hb < 60000) return; \n"
        "    last_hb = millis(); \n"
        "    publish_all_devices(); \n"
        "}\n"
        "\n"
    ),
    'mesh_devices.h.j2': (
        '#pragma once\n'
        '// =============================================================================\n'
        '//  小米 Mesh 设备表 — 由 generate.py 从 devices.yaml 的 mesh 段生成，勿手改\n'
        '//  改设备/密钥请编辑 devices.yaml 后重跑 python generate.py\n'
        '// =============================================================================\n'
        '#include "xiaomi_mesh.h"\n'
        '\n'
        'struct MeshLight {\n'
        '  const char *name;\n'
        '  uint16_t addr;      // 单播地址 pri_address\n'
        '  uint8_t  ele;       // 元素数\n'
        '  uint8_t  proto;     // 0=SIG 通用控制, 1=MIoT vendor\n'
        '};\n'
        '\n'
        'static MeshLight g_mesh_lights[] = {\n'
        '{% for l in mesh.lights %}  { "{{ l.name }}", {{ l.addr }}, {{ l.ele }}, {{ l.proto }} },{% if not loop.last %}\n'
        '{% endif %}{% endfor %}\n'
        '};\n'
        'static constexpr int MESH_LIGHT_COUNT = sizeof(g_mesh_lights) / sizeof(g_mesh_lights[0]);\n'
        '\n'
        '// 密钥与身份 (来自 HA 集成 .storage，与设备在同一 Mesh 网络)\n'
        '#define MESH_NET_KEY  "{{ mesh.net_key }}"\n'
        '#define MESH_APP_KEY  "{{ mesh.app_key }}"\n'
        '#define MESH_SRC_ADDR {{ src_addr }}   // 本板控制器单播地址 (每板唯一, 独立于 HA 的 0x0001，避免重放冲突)\n'
        '#define MESH_IV_INDEX {{ mesh.iv_index }}\n'
        '#define MESH_SEQ_START {{ mesh.seq_start }}\n'
        '\n'
        '// 发送入口: 由 YAML on_boot lambda 注入 ble_tx.send_hex\n'
        'static void (*g_mesh_send)(const std::string &) = nullptr;\n'
        'inline void mesh_set_sender(void (*fn)(const std::string &)) { g_mesh_send = fn; }\n'
        'inline void mesh_send(const std::string &hex) { if (g_mesh_send && !hex.empty()) g_mesh_send(hex); }\n'
        '\n'
        'inline xiaomi_mesh::MeshTX g_mesh;\n'
        '\n'
        '// 高层操作: 对指定灯发命令 (idx 从 0 开始)\n'
        'inline void mesh_onoff(int idx, bool on) {\n'
        '  if (idx < 0 || idx >= MESH_LIGHT_COUNT) return;\n'
        '  mesh_send(on ? g_mesh.onoff(g_mesh_lights[idx].addr, true)\n'
        '               : g_mesh.onoff(g_mesh_lights[idx].addr, false));\n'
        '}\n'
        'inline void mesh_brightness(int idx, uint8_t pct) {\n'
        '  if (idx < 0 || idx >= MESH_LIGHT_COUNT) return;\n'
        '  mesh_send(g_mesh.lightness(g_mesh_lights[idx].addr, pct));\n'
        '}\n'
        'inline void mesh_color_temp(int idx, uint16_t k) {\n'
        '  if (idx < 0 || idx >= MESH_LIGHT_COUNT) return;\n'
        '  mesh_send(g_mesh.color_temp(g_mesh_lights[idx].addr, k));\n'
        '}\n'
    ),
    'ble_gateway.yaml.j2': (
        "# ===================== 项目配置 & MAC 地址管理 =====================\n"
        "# 由 generate.py 渲染，勿手改；改配置请编辑 devices.yaml\n"
        "substitutions:\n"
        "  device_name: \"{{ device.name }}\"\n"
        "  friendly_name: \"{{ device.friendly_name }}\"\n"
        "  project_name: \"{{ device.friendly_name }}\"\n"
        "  variant_name: \"{{ variant_cfg.variant }}\"\n"
        "  build_time: \"Unknown\"\n"
        "  {% for dev in devices %}\n"
        "  mac_{{ dev.id }}: \"{{ dev.mac }}\"\n"
        "  {% endfor %}\n"
        "\n"
        "esphome:\n"
        "  name: ${device_name}\n"
        "  friendly_name: \"${friendly_name}\"\n"
        "  comment: \"${project_name} - ${variant_name} - Build: ${build_time}\"\n"
        "  includes:\n"
        "    - midea_ble_controller.h\n"
        "    - xiaomi_mesh.h\n"
        "    - mesh_devices.h\n"
        "  on_boot:\n"
        "    priority: 600\n"
        "    then:\n"
        "      - lambda: |-\n"
        "          {% for dev in devices %}\n"
        "          set_device_mac({{ loop.index0 }}, \"${mac_{{ dev.id }}}\");\n"
        "          {% endfor %}\n"
        "          ble_set_send_function([](const std::string& hex) { id(tx).send_midea_hex(hex); });\n"
        "          mqtt_set_publish_function([](const char* topic, const char* payload) { id(bemfa).publish(topic, payload); });\n"
        "          register_entity_sync([](int idx, const MideaDevice& dev) {\n"
        "              {% for dev in devices %}\n"
        "              if (idx == {{ loop.index0 }}) {\n"
        "                  if (dev.online) {\n"
        "                      id({{ dev.id }}_light_on).publish_state(dev.light_on); id({{ dev.id }}_fan_on).publish_state(dev.fan_on);\n"
        "                  } else if (dev.ever_seen) {\n"
        "                      id({{ dev.id }}_light_on).invalidate_state(); id({{ dev.id }}_fan_on).invalidate_state();\n"
        "                  }\n"
        "                  id({{ dev.id }}_brt).publish_state(dev.brightness); id({{ dev.id }}_ct).publish_state(dev.color_temp); id({{ dev.id }}_spd).publish_state(dev.fan_speed);\n"
        "                  id({{ dev.id }}_brt_n).publish_state(dev.brightness); id({{ dev.id }}_ct_n).publish_state(dev.color_temp); id({{ dev.id }}_spd_n).publish_state(dev.fan_speed);\n"
        "                  id({{ dev.id }}_light_sw).publish_state(dev.light_on); id({{ dev.id }}_fan_sw).publish_state(dev.fan_on);\n"
        "                  id({{ dev.id }}_online).publish_state(dev.online);\n"
        "                  id({{ dev.id }}_presence).publish_state(dev.online ? (dev.light_on ? \"在线 · 有光\" : \"在线 · 无光\") : (dev.ever_seen ? \"离线 · 灯光状态未知\" : \"等待首次广播\"));\n"
        "              } {% if not loop.last %}else {% endif %}\n"
        "              {% endfor %}\n"
        "          });\n"
        "          {% for dev in devices %}\n"
        "          id({{ dev.id }}_online).publish_state(false);\n"
        "          id({{ dev.id }}_presence).publish_state(\"等待首次广播\");\n"
        "          {% endfor %}\n"
        "          // 小米 Mesh 本地引擎: 注入发送函数 + 配置密钥/身份\n"
        "          mesh_set_sender([](const std::string &hex) { id(tx).send_mesh_hex(hex); });\n"
        "          g_mesh.configure(MESH_NET_KEY, MESH_APP_KEY, MESH_SRC_ADDR, MESH_IV_INDEX, MESH_SEQ_START);\n"
        "          ESP_LOGI(\"mesh\", \"local engine ready: midea=%d rooms, xiaomi=%d lights\", DEVICE_COUNT, MESH_LIGHT_COUNT);\n"
        "\n"
        "# ===================== ESP32 =====================\n"
        "esp32:\n"
        "  board: esp32dev\n"
        "  flash_size: 4MB\n"
        "  framework:\n"
        "    type: arduino\n"
        "    sdkconfig_options:\n"
        "      # 强制单核模式，防止双核初始化导致崩溃\n"
        "      CONFIG_FREERTOS_UNICORE: y\n"
        "    advanced:\n"
        "      ignore_efuse_mac_crc: true\n"
        "      ignore_efuse_custom_mac: true\n"
        "\n"
        "logger:\n"
        "  baud_rate: 0\n"
        "  level: INFO\n"
        "\n"
        "wifi:\n"
        "  ssid: !secret wifi_ssid\n"
        "  password: !secret wifi_password\n"
        "  fast_connect: true\n"
        "  power_save_mode: none\n"
        "  ap:\n"
        "    ssid: \"${device_name} Fallback\"\n"
        "    password: \"12345678\"\n"
        "\n"
        "captive_portal:\n"
        "web_server:\n"
        "  port: 80\n"
        "ota:\n"
        "  - platform: esphome\n"
        "api:\n"
        "  reboot_timeout: 0s\n"
        "  custom_services: true\n"
        "  homeassistant_services: true\n"
        "  services:\n"
        "    # ---- 小米 Mesh 本地控制 (无需 HA 参与) ----\n"
        "    - service: mesh_onoff\n"
        "      variables: { light_index: int, is_on: bool }\n"
        "      then:\n"
        "        - lambda: 'mesh_onoff(light_index, is_on);'\n"
        "    - service: mesh_brightness\n"
        "      variables: { light_index: int, pct: int }\n"
        "      then:\n"
        "        - lambda: 'mesh_brightness(light_index, (uint8_t) pct);'\n"
        "    - service: mesh_color_temp\n"
        "      variables: { light_index: int, kelvin: int }\n"
        "      then:\n"
        "        - lambda: 'mesh_color_temp(light_index, (uint16_t) kelvin);'\n"
        "    # ---- 美的控制 (无需 MQTT，直接经 API 调用) ----\n"
        "    - service: midea_onoff\n"
        "      variables: { room: int, is_on: bool }\n"
        "      then:\n"
        "        - lambda: |-\n"
        "            if (room < 0 || room >= DEVICE_COUNT) return;\n"
        "            if (midea_device_offline(g_devices[room])) return;\n"
        "            g_devices[room].light_on = is_on;\n"
        "            ble_queue_add(is_on ? g_devices[room].cmd_light_on() : g_devices[room].cmd_light_off());\n"
        "    - service: midea_brightness\n"
        "      variables: { room: int, pct: int }\n"
        "      then:\n"
        "        - lambda: |-\n"
        "            if (room < 0 || room >= DEVICE_COUNT) return;\n"
        "            if (midea_device_offline(g_devices[room])) return;\n"
        "            g_devices[room].brightness = (uint8_t) pct; g_devices[room].light_on = true;\n"
        "            ble_queue_add(g_devices[room].cmd_brightness((uint8_t) pct));\n"
        "    - service: midea_color_temp\n"
        "      variables: { room: int, kelvin: int }\n"
        "      then:\n"
        "        - lambda: |-\n"
        "            if (room < 0 || room >= DEVICE_COUNT) return;\n"
        "            if (midea_device_offline(g_devices[room])) return;\n"
        "            g_devices[room].color_temp = (uint16_t) kelvin;\n"
        "            ble_queue_add(g_devices[room].cmd_color_temp((uint16_t) kelvin));\n"
        "    - service: midea_fan\n"
        "      variables: { room: int, is_on: bool, speed: int }\n"
        "      then:\n"
        "        - lambda: |-\n"
        "            if (room < 0 || room >= DEVICE_COUNT) return;\n"
        "            if (midea_device_offline(g_devices[room])) return;\n"
        "            g_devices[room].fan_on = is_on;\n"
        "            if (speed >= 1 && speed <= 6) g_devices[room].fan_speed = (uint8_t) speed;\n"
        "            ble_queue_add(is_on ? g_devices[room].cmd_fan_on() : g_devices[room].cmd_fan_off());\n"
        "    # ---- 原始 PDU 透传 (兼容旧 HA 集成 esphome_xiaomi_mesh) ----\n"
        "    # 集成传入纯 net_pdu，这里补 0x2A AD 头再交给 ble_tx\n"
        "    - service: send_mesh_pdu\n"
        "      variables:\n"
        "        pdu_hex: string\n"
        "      then:\n"
        "        - lambda: |-\n"
        "            const size_t n = pdu_hex.size() / 2;\n"
        "            const char *H = \"0123456789abcdef\";\n"
        "            const unsigned L = (unsigned)(n + 1);\n"
        "            char head[2] = { H[(L >> 4) & 0x0f], H[L & 0x0f] };\n"
        "            id(tx).send_mesh_hex(std::string(head, 2) + \"2a\" + pdu_hex);\n"
        "    - service: send_raw_hex\n"
        "      variables:\n"
        "        hex_data: string\n"
        "      then:\n"
        "        - lambda: 'id(tx).send_mesh_hex(hex_data);'\n"
        "\n"
        "external_components:\n"
        "  - source:\n"
        "      type: local\n"
        "      path: components\n"
        "  - source: github://NicoIIT/esphome-ble_adv_proxy\n"
        "\n"
        "ble_tx:\n"
        "  id: tx\n"
        "esp32_ble:\n"
        "  io_capability: none\n"
        "  enable_on_boot: true\n"
        "bluetooth_proxy:\n"
        "  active: true\n"
        "  cache_services: true\n"
        "ble_adv_proxy:\n"
        "  use_max_tx_power: true\n"
        "\n"
        "# ===================== 全局变量 =====================\n"
        "globals:\n"
        "  {% for dev in devices %}\n"
        "  - id: {{ dev.id }}_current_ct_kelvin\n"
        "    type: int\n"
        "    restore_value: no\n"
        "    initial_value: '4600'\n"
        "  {% endfor %}\n"
        "  {% if variant_cfg.with_button %}\n"
        "  # 有按键版: 当前选中的小米灯索引 + 美的房间索引\n"
        "  - id: cur_mesh_light\n"
        "    type: int\n"
        "    restore_value: no\n"
        "    initial_value: '0'\n"
        "  - id: cur_room\n"
        "    type: int\n"
        "    restore_value: no\n"
        "    initial_value: '0'\n"
        "  # LED 状态机: 反馈颜色 0=灭/1=蓝/2=白/3=蓝白, 反馈截止毫秒, HA在线标志\n"
        "  - id: led_fb_color\n"
        "    type: int\n"
        "    restore_value: no\n"
        "    initial_value: '0'\n"
        "  - id: led_fb_until\n"
        "    type: uint32_t\n"
        "    restore_value: no\n"
        "    initial_value: '0'\n"
        "  - id: led_ha_online\n"
        "    type: bool\n"
        "    restore_value: no\n"
        "    initial_value: 'false'\n"
        "  {% endif %}\n"
        "\n"
        "# ===================== 巴法云 MQTT =====================\n"
        "mqtt:\n"
        "  id: bemfa\n"
        "  broker: bemfa.com\n"
        "  port: 9501\n"
        "  username: !secret mqtt_username\n"
        "  password: !secret mqtt_password\n"
        "  client_id: !secret mqtt_client_id\n"
        "  keepalive: 30s\n"
        "  discovery: false\n"
        "  birth_message:\n"
        "  will_message:\n"
        "  on_connect:\n"
        "    - delay: 2s\n"
        "    - lambda: 'publish_all_devices();'\n"
        "  on_message:\n"
        "    {% for dev in devices %}\n"
        "    - topic: \"{{ dev.light_topic }}\"\n"
        "      then:\n"
        "        - lambda: 'handle_light_mqtt({{ loop.index0 }}, x);'\n"
        "    - topic: \"{{ dev.fan_topic }}\"\n"
        "      then:\n"
        "        - lambda: 'handle_fan_mqtt({{ loop.index0 }}, x);'\n"
        "    {% endfor %}\n"
        "\n"
        "# ===================== BLE 扫描 =====================\n"
        "esp32_ble_tracker:\n"
        "  scan_parameters:\n"
        "    interval: 160ms\n"
        "    window: 60ms\n"
        "    active: false\n"
        "  on_ble_advertise:\n"
        "    - then:\n"
        "        - lambda: |-\n"
        "            auto datas = x.get_manufacturer_datas();\n"
        "            for (auto &data : datas) parse_ble_advertisement(data.data);\n"
        "\n"
        "# ===================== 定时任务 =====================\n"
        "interval:\n"
        "  - interval: 1s\n"
        "    then:\n"
        "      - lambda: 'tick_device_presence();'\n"
        "  - interval: 60s\n"
        "    then:\n"
        "      - lambda: 'tick_heartbeat();'\n"
        "  {% if variant_cfg.with_button %}\n"
        "  # 有按键版 LED 状态机 (100ms tick):\n"
        "  #   优先级: 按键反馈闪(800ms) > HA离线白灯慢闪 > 在线常灭\n"
        "  #   单击=蓝闪 / 双击=白闪 / 长按=蓝白双闪\n"
        "  #   只在灯状态变化时写硬件, 避免高频 API 刷屏\n"
        "  - interval: 100ms\n"
        "    then:\n"
        "      - lambda: |-\n"
        "          static uint32_t last_tick = 0;\n"
        "          static bool phase = false, last_b = false, last_w = false;\n"
        "          const uint32_t now = millis();\n"
        "          const bool fb = (now < id(led_fb_until)) && (id(led_fb_color) > 0);\n"
        "          const bool online = id(ha_status).state;\n"
        "          id(led_ha_online) = online;\n"
        "          bool want_b = false, want_w = false;\n"
        "          if (fb) {\n"
        "            phase = (now / 200) % 2 == 0;          // 反馈: 200ms 翻转, 800ms 内闪 4 次\n"
        "            const int c = id(led_fb_color);\n"
        "            if (c == 1) want_b = phase;            // 单击 -> 蓝\n"
        "            else if (c == 2) want_w = phase;       // 双击 -> 白\n"
        "            else if (c == 3) { want_b = phase; want_w = phase; }  // 长按 -> 蓝白双闪\n"
        "          } else if (!online) {\n"
        "            if (now - last_tick >= 800) { phase = !phase; last_tick = now; }\n"
        "            want_w = phase;                        // 离线 -> 白灯 0.8s 慢闪\n"
        "          }\n"
        "          // 在线且无反馈 -> 双灭 (want_b/want_w 保持 false)\n"
        "          if (want_b != last_b) {\n"
        "            if (want_b) id(blue_led).turn_on().perform(); else id(blue_led).turn_off().perform();\n"
        "            last_b = want_b;\n"
        "          }\n"
        "          if (want_w != last_w) {\n"
        "            if (want_w) id(white_led).turn_on().perform(); else id(white_led).turn_off().perform();\n"
        "            last_w = want_w;\n"
        "          }\n"
        "  {% endif %}\n"
        "\n"
        "# ===================== 每个房间的实体 =====================\n"
        "packages:\n"
        "  {% for dev in devices %}\n"
        "  room_{{ dev.id }}: !include { file: templates/room.yaml, vars: { room_id: {{ dev.id }}, room_name: \"{{ dev.name }}\", device_index: {{ loop.index0 }} } }\n"
        "  {% endfor %}\n"
        "\n"
        "# ===================== 有按键版: 4 键 + 蓝白 LED =====================\n"
        "{% if variant_cfg.with_button %}\n"
        "output:\n"
        "  - platform: gpio\n"
        "    id: blue_led_out\n"
        "    pin: {number: GPIO27, inverted: true}\n"
        "  - platform: gpio\n"
        "    id: white_led_out\n"
        "    pin: {number: GPIO26, inverted: true}\n"
        "\n"
        "light:\n"
        "  - platform: binary\n"
        "    name: \"Blue LED\"\n"
        "    id: blue_led\n"
        "    output: blue_led_out\n"
        "    restore_mode: RESTORE_DEFAULT_OFF\n"
        "  - platform: binary\n"
        "    name: \"White LED\"\n"
        "    id: white_led\n"
        "    output: white_led_out\n"
        "    restore_mode: RESTORE_DEFAULT_OFF\n"
        "\n"
        "# LED 逻辑全部由下方 interval 状态机驱动, 不再用阻塞式 while 脚本,\n"
        "# 避免\"离线慢闪\"和\"按键反馈闪\"争抢同一个灯。\n"
        "# 反馈颜色由按键 lambda 写入 led_fb_color (1=蓝/2=白/3=蓝白) + led_fb_until。\n"
        "\n"
        "binary_sensor:\n"
        "  # HA 在线检测: 有 API 客户端(HA)连接时为 ON, 否则 OFF。\n"
        "  # WiFi 断开时 API 必然断开, HA 关闭时 API 也断开 —— 一个传感器覆盖两种情况。\n"
        "  - platform: status\n"
        "    id: ha_status\n"
        "    name: \"HA Link\"\n"
        "\n"
        "  # KEY1 GPIO34: 短按=当前小米灯开关 / 双击=下一盏小米灯 / 长按=小米灯全开\n"
        "  - platform: gpio\n"
        "    id: key1\n"
        "    name: \"KEY1\"\n"
        "    pin: {number: GPIO34, inverted: true}\n"
        "    filters:\n"
        "      - delayed_on: 20ms\n"
        "      - delayed_off: 20ms\n"
        "    on_multi_click:\n"
        "      - timing:\n"
        "          - ON for at least 8s\n"
        "        then:  # 超长按 + KEY4 = 恢复出厂\n"
        "          - if:\n"
        "              condition:\n"
        "                binary_sensor.is_on: key4\n"
        "              then:\n"
        "                - lambda: |-\n"
        "                    for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, false);\n"
        "                    App.reboot();\n"
        "      - timing:\n"
        "          - ON for at least 1.5s\n"
        "        then:  # 长按: 所有小米灯全开 (反馈: 蓝白双闪)\n"
        "          - lambda: |-\n"
        "              for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, true);\n"
        "              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at most 0.3s\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 双击: 切到下一盏小米灯 (反馈: 白闪)\n"
        "          - lambda: |-\n"
        "              id(cur_mesh_light) = (id(cur_mesh_light) + 1) % MESH_LIGHT_COUNT;\n"
        "              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 短按: 当前小米灯开关 (反馈: 蓝闪)\n"
        "          - lambda: |-\n"
        "              static bool st = false; st = !st;\n"
        "              mesh_onoff(id(cur_mesh_light), st);\n"
        "              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n"
        "\n"
        "  # KEY2 GPIO35: 短按=当前小米灯亮度+ / 双击=亮度- / 长按=小米灯全关 / 5连击=安全重启\n"
        "  - platform: gpio\n"
        "    id: key2\n"
        "    name: \"KEY2\"\n"
        "    pin: {number: GPIO35, inverted: true}\n"
        "    filters:\n"
        "      - delayed_on: 20ms\n"
        "      - delayed_off: 20ms\n"
        "    on_multi_click:\n"
        "      - timing:\n"
        "          - ON for at least 1.5s\n"
        "        then:  # 长按: 所有小米灯全关 (反馈: 蓝白双闪)\n"
        "          - lambda: |-\n"
        "              for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, false);\n"
        "              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at most 0.3s\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 双击: 亮度减 (反馈: 白闪)\n"
        "          - lambda: |-\n"
        "              static uint8_t br = 80; br = br > 10 ? br - 10 : 10;\n"
        "              mesh_brightness(id(cur_mesh_light), br);\n"
        "              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 短按: 亮度加 + 5连击安全重启 (反馈: 蓝闪)\n"
        "          - lambda: |-\n"
        "              static int tap = 0; static uint8_t br = 50;\n"
        "              br = br < 100 ? br + 10 : 100; mesh_brightness(id(cur_mesh_light), br);\n"
        "              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n"
        "              tap++;\n"
        "              if (tap >= 5) { tap = 0; for (int j = 0; j < 8; j++) { id(blue_led).toggle(); delay(150); } App.safe_reboot(); }\n"
        "              else { delay(5000); tap = 0; }\n"
        "\n"
        "  # KEY3 GPIO32: 短按=切下一个美的房间 / 双击=当前房间灯开关 / 长按=当前房间风扇开关\n"
        "  - platform: gpio\n"
        "    id: key3\n"
        "    name: \"KEY3\"\n"
        "    pin: {number: GPIO32, inverted: true}\n"
        "    filters:\n"
        "      - delayed_on: 20ms\n"
        "      - delayed_off: 20ms\n"
        "    on_multi_click:\n"
        "      - timing:\n"
        "          - ON for at least 1.5s\n"
        "        then:  # 长按: 当前美的房间风扇开关 (反馈: 蓝白双闪)\n"
        "          - lambda: |-\n"
        "              auto &d = g_devices[id(cur_room)]; d.fan_on = !d.fan_on;\n"
        "              if (d.fan_speed < 1) d.fan_speed = 1;\n"
        "              ble_queue_add(d.fan_on ? d.cmd_fan_on() : d.cmd_fan_off());\n"
        "              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at most 0.3s\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 双击: 当前美的房间灯开关 (反馈: 白闪)\n"
        "          - lambda: |-\n"
        "              auto &d = g_devices[id(cur_room)]; d.light_on = !d.light_on;\n"
        "              if (d.brightness < 1) d.brightness = 50;\n"
        "              ble_queue_add(d.light_on ? d.cmd_light_on() : d.cmd_light_off());\n"
        "              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 短按: 切下一个美的房间 (反馈: 蓝闪)\n"
        "          - lambda: |-\n"
        "              id(cur_room) = (id(cur_room) + 1) % DEVICE_COUNT;\n"
        "              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n"
        "\n"
        "  # KEY4 GPIO33: 短按=风扇风速循环 / 双击=色温切换 / 长按=(配合KEY1恢复出厂)\n"
        "  - platform: gpio\n"
        "    id: key4\n"
        "    name: \"KEY4\"\n"
        "    pin: {number: GPIO33, inverted: true}\n"
        "    filters:\n"
        "      - delayed_on: 20ms\n"
        "      - delayed_off: 20ms\n"
        "    on_multi_click:\n"
        "      - timing:\n"
        "          - ON for at least 1.5s\n"
        "        then:  # 长按: 空 (配合 KEY1 超长按触发恢复出厂) (反馈: 蓝白双闪)\n"
        "          - lambda: |-\n"
        "              ESP_LOGI(\"key4\", \"hold (with KEY1 = factory reset)\");\n"
        "              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at most 0.3s\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 双击: 当前美的房间色温 2700 <-> 6500 (反馈: 白闪)\n"
        "          - lambda: |-\n"
        "              auto &d = g_devices[id(cur_room)];\n"
        "              d.color_temp = (d.color_temp >= 5000) ? 2700 : 6500;\n"
        "              ble_queue_add(d.cmd_color_temp(d.color_temp));\n"
        "              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n"
        "      - timing:\n"
        "          - ON for at most 0.5s\n"
        "          - OFF for at least 0.3s\n"
        "        then:  # 短按: 当前美的房间风速循环 (反馈: 蓝闪)\n"
        "          - lambda: |-\n"
        "              auto &d = g_devices[id(cur_room)];\n"
        "              d.fan_speed = d.fan_speed >= 6 ? 1 : d.fan_speed + 1;\n"
        "              d.fan_on = true;\n"
        "              ble_queue_add(d.cmd_fan_on());\n"
        "              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n"
        "{% endif %}\n"
        "\n"
        "# ===================== 全局传感器 =====================\n"
        "sensor:\n"
        "  - platform: uptime\n"
        "    name: \"Uptime\"\n"
        "    update_interval: 60s\n"
        "  - platform: internal_temperature\n"
        "    name: \"ESP32 Temp\"\n"
        "    unit_of_measurement: \"°C\"\n"
        "    accuracy_decimals: 1\n"
        "    update_interval: 60s\n"
        "  - platform: wifi_signal\n"
        "    name: \"WiFi dBm\"\n"
        "    id: wifi_signal_db\n"
        "    update_interval: 60s\n"
        "  - platform: copy\n"
        "    source_id: wifi_signal_db\n"
        "    name: \"WiFi Pct\"\n"
        "    filters:\n"
        "      - lambda: return min(max(2*(x+100.0),0.0),100.0);\n"
        "    unit_of_measurement: \"%\"\n"
        "    accuracy_decimals: 0\n"
        "\n"
        "text_sensor:\n"
        "  - platform: template\n"
        "    name: \"Build Time\"\n"
        "    lambda: 'return {\"${build_time}\"};'\n"
        "    update_interval: 3600s\n"
        "  - platform: version\n"
        "    name: \"ESPHome Ver\"\n"
        "    hide_timestamp: true\n"
        "  - platform: wifi_info\n"
        "    ip_address:\n"
        "      name: \"ESP IP\"\n"
        "    ssid:\n"
        "      name: \"ESP SSID\"\n"
        "\n"
        "button:\n"
        "  - platform: restart\n"
        "    name: \"Restart GW\"\n"
        "    icon: mdi:restart\n"
        "    entity_category: diagnostic\n"
        "\n"
    ),
}

# ============ EMBEDDED_STATIC ============
EMBEDDED_STATIC = {
    'xiaomi_mesh.h': (
        '#pragma once\n'
        '// =============================================================================\n'
        '//  Xiaomi SIG BLE Mesh 1.0 / 2.0 — 纯本地 PDU 生成器 (ESP32 / mbedTLS)\n'
        '//  移植自 HA 集成 esphome_xiaomi_mesh/mesh/_mesh_crypto.py\n'
        '//  生成 0x2A AD Structure: [len][0x2A][net_pdu...]，直接交给 ble_tx 广播\n'
        '//  无需 Home Assistant、无需 GATT Proxy\n'
        '// =============================================================================\n'
        '#include <cstdint>\n'
        '#include <cstring>\n'
        '#include <string>\n'
        '#include <vector>\n'
        '#include "esphome/core/hal.h"\n'
        'extern "C" {\n'
        '#include "mbedtls/aes.h"\n'
        '#include "mbedtls/ccm.h"\n'
        '}\n'
        '\n'
        'namespace xiaomi_mesh {\n'
        '\n'
        '// ---------- 基础 AES 原语 ----------\n'
        'inline void aes_ecb(const uint8_t key[16], const uint8_t in[16], uint8_t out[16]) {\n'
        '  mbedtls_aes_context ctx;\n'
        '  mbedtls_aes_init(&ctx);\n'
        '  mbedtls_aes_setkey_enc(&ctx, key, 128);\n'
        '  mbedtls_aes_crypt_ecb(&ctx, MBEDTLS_AES_ENCRYPT, in, out);\n'
        '  mbedtls_aes_free(&ctx);\n'
        '}\n'
        '\n'
        '// AES-128-CMAC (NIST SP 800-38B) — 自实现，避免 mbedTLS 版本 API 差异\n'
        'inline void aes_cmac(const uint8_t key[16], const uint8_t *msg, size_t len, uint8_t out[16]) {\n'
        '  uint8_t L[16] = {0}, K1[16], K2[16], X[16] = {0}, Y[16], last[16] = {0};\n'
        '  aes_ecb(key, L, L);\n'
        '  auto dbl = [](const uint8_t in[16], uint8_t o[16]) {\n'
        '    uint8_t carry = in[0] >> 7;\n'
        '    for (int i = 0; i < 15; i++) o[i] = (in[i] << 1) | (in[i + 1] >> 7);\n'
        '    o[15] = in[15] << 1;\n'
        '    if (carry) o[15] ^= 0x87;\n'
        '  };\n'
        '  dbl(L, K1); dbl(K1, K2);\n'
        '\n'
        '  size_t n = (len + 15) / 16;\n'
        '  if (n == 0) n = 1;\n'
        '  bool complete = (len > 0) && (len % 16 == 0);\n'
        '  const uint8_t *tail_key = complete ? K1 : K2;\n'
        '  const uint8_t *tail = msg + (n - 1) * 16;\n'
        '  size_t tail_len = len - (n - 1) * 16;\n'
        '\n'
        '  for (size_t i = 0; i < n - 1; i++) {\n'
        '    for (int j = 0; j < 16; j++) Y[j] = X[j] ^ msg[i * 16 + j];\n'
        '    aes_ecb(key, Y, X);\n'
        '  }\n'
        '  if (len == 0) {\n'
        '    memcpy(last, tail_key, 16);\n'
        '  } else {\n'
        '    memcpy(last, tail, tail_len);\n'
        '    last[tail_len] = 0x80;\n'
        '    for (int j = 0; j < 16; j++) last[j] ^= tail_key[j];\n'
        '  }\n'
        '  for (int j = 0; j < 16; j++) Y[j] = X[j] ^ last[j];\n'
        '  aes_ecb(key, Y, out);\n'
        '}\n'
        '\n'
        '// ---------- SIG Mesh K1/K2/K3/K4 密钥派生 ----------\n'
        'inline void s1(const char *m, uint8_t out[16]) {\n'
        '  const uint8_t zero[16] = {0};\n'
        '  aes_cmac(zero, (const uint8_t *)m, strlen(m), out);\n'
        '}\n'
        'inline void k1(const uint8_t n[16], const uint8_t salt[16], const char *p, uint8_t out[16]) {\n'
        '  uint8_t t[16];\n'
        '  aes_cmac(salt, n, 16, t);\n'
        '  aes_cmac(t, (const uint8_t *)p, strlen(p), out);\n'
        '}\n'
        'inline void k2(const uint8_t n[16], uint8_t &nid, uint8_t enc[16], uint8_t priv[16]) {\n'
        '  uint8_t salt[16], t[16], t1[16], in[18];\n'
        '  s1("smk2", salt);\n'
        '  aes_cmac(salt, n, 16, t);\n'
        '  in[0] = 0; in[1] = 1;\n'
        '  aes_cmac(t, in, 2, t1);\n'
        '  nid = t1[15] & 0x7F;\n'
        '  memcpy(in, t1, 16); in[16] = 0; in[17] = 2;\n'
        '  aes_cmac(t, in, 18, enc);\n'
        '  memcpy(in, enc, 16); in[16] = 0; in[17] = 3;\n'
        '  aes_cmac(t, in, 18, priv);\n'
        '}\n'
        'inline uint8_t k4(const uint8_t n[16]) {\n'
        '  uint8_t salt[16], t[16], out[16];\n'
        '  s1("smk4", salt);\n'
        '  aes_cmac(salt, n, 16, t);\n'
        '  aes_cmac(t, (const uint8_t *)"id6\\x01", 4, out);\n'
        '  return out[15] & 0x3F;\n'
        '}\n'
        '\n'
        '// ---------- AES-CCM (tag 4/8, nonce 13, AAD 空) ----------\n'
        'inline void aes_ccm_enc(const uint8_t key[16], const uint8_t nonce[13],\n'
        '                        const uint8_t *plain, size_t len, int tag_len,\n'
        '                        uint8_t *out) {\n'
        '  mbedtls_ccm_context ctx;\n'
        '  mbedtls_ccm_init(&ctx);\n'
        '  mbedtls_ccm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 128);\n'
        '  mbedtls_ccm_encrypt_and_tag(&ctx, len, nonce, 13, NULL, 0,\n'
        '                              plain, out, out + len, tag_len);\n'
        '  mbedtls_ccm_free(&ctx);\n'
        '}\n'
        '\n'
        '// ---------- Access PDU (上层传输) 加密 ----------\n'
        '// nonce = [0x01/0x02][seq(4B BE, 最高位 ASZMIC)][src 2B BE][dst 2B BE][iv 4B BE]\n'
        'inline void encrypt_access(const uint8_t key[16], uint32_t seq, uint16_t src,\n'
        '                           uint16_t dst, uint32_t iv,\n'
        '                           const uint8_t *access, size_t len,\n'
        '                           uint8_t *out, int tag_len = 4) {\n'
        '  uint8_t nonce[13];\n'
        '  uint32_t seqf = (seq & 0xFFFFFF) | (uint32_t)(tag_len == 8 ? 1 : 0) << 31;\n'
        '  nonce[0] = 0x01;\n'
        '  nonce[1] = (seqf >> 24) & 0xFF; nonce[2] = (seqf >> 16) & 0xFF; nonce[3] = (seqf >> 8) & 0xFF;\n'
        '  nonce[4] = seqf & 0xFF;\n'
        '  // SIG Mesh 规范: Nonce 中 SRC/DST 为大端 (>BIHHI)\n'
        '  nonce[5] = src >> 8; nonce[6] = src & 0xFF;\n'
        '  nonce[7] = dst >> 8; nonce[8] = dst & 0xFF;\n'
        '  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;\n'
        '  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;\n'
        '  aes_ccm_enc(key, nonce, access, len, tag_len, out);\n'
        '}\n'
        '\n'
        '// ---------- Network PDU 加密 + 混淆 ----------\n'
        '// transport_pdu = [AKF/AID(1B)] + enc_access\n'
        'inline std::vector<uint8_t> encrypt_network(\n'
        '    uint8_t nid, const uint8_t enc_key[16], const uint8_t priv_key[16],\n'
        '    uint32_t iv, uint8_t ttl, uint32_t seq, uint16_t src, uint16_t dst,\n'
        '    const uint8_t *transport, size_t tlen) {\n'
        '  uint8_t nonce[13];\n'
        '  uint32_t ctl_ttl = ttl & 0x7F;  // ctl=0\n'
        '  uint32_t seq_ttl = ((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF);\n'
        '  nonce[0] = 0x00;\n'
        '  nonce[1] = (seq_ttl >> 24) & 0xFF; nonce[2] = (seq_ttl >> 16) & 0xFF;\n'
        '  nonce[3] = (seq_ttl >> 8) & 0xFF; nonce[4] = seq_ttl & 0xFF;\n'
        '  // SIG Mesh Network Nonce = >BIH2xI : 0x00 | CTL_TTL+SEQ(4B) | SRC(2B BE) | 2B填充 | IV(4B)\n'
        '  // 注意: Network Nonce 不含 DST (DST 在加密载荷里)\n'
        '  nonce[5] = src >> 8; nonce[6] = src & 0xFF;\n'
        '  nonce[7] = 0; nonce[8] = 0;  // 2 字节保留填充\n'
        '  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;\n'
        '  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;\n'
        '\n'
        '  uint8_t plain[32];\n'
        '  plain[0] = (dst >> 8) & 0xFF; plain[1] = dst & 0xFF;\n'
        '  memcpy(plain + 2, transport, tlen);\n'
        '  uint8_t enc[40];\n'
        '  aes_ccm_enc(enc_key, nonce, plain, tlen + 2, 4, enc);  // 4B MIC\n'
        '\n'
        '  // 混淆: P = AES_ECB(priv_key, 00*5 | IV(4B BE) | enc[0..6])\n'
        '  uint8_t in[16] = {0}, p[16];\n'
        '  in[5] = (iv >> 24) & 0xFF; in[6] = (iv >> 16) & 0xFF;\n'
        '  in[7] = (iv >> 8) & 0xFF; in[8] = iv & 0xFF;\n'
        '  memcpy(in + 9, enc, 7);  // enc 至少 11 字节(dst2 + transport>=1 + mic4)\n'
        '  aes_ecb(priv_key, in, p);\n'
        '\n'
        '  uint32_t p_hi = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];\n'
        '  uint16_t p_lo = ((uint16_t)p[4] << 8) | p[5];\n'
        '  uint32_t hdr = (((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF)) ^ p_hi;\n'
        '\n'
        '  std::vector<uint8_t> out;\n'
        '  out.push_back(((iv & 1) << 7) | (nid & 0x7F));\n'
        '  out.push_back((hdr >> 24) & 0xFF);\n'
        '  out.push_back((hdr >> 16) & 0xFF);\n'
        '  out.push_back((hdr >> 8) & 0xFF);\n'
        '  out.push_back(hdr & 0xFF);\n'
        '  out.push_back((src ^ p_lo) >> 8);\n'
        '  out.push_back((src ^ p_lo) & 0xFF);\n'
        '  size_t enc_len = tlen + 2 + 4;\n'
        '  out.insert(out.end(), enc, enc + enc_len);\n'
        '  return out;\n'
        '}\n'
        '\n'
        '// ---------- 引擎 ----------\n'
        'class MeshTX {\n'
        ' public:\n'
        '  uint8_t net_key[16], app_key[16], nid, aid, enc_key[16], priv_key[16];\n'
        '  uint32_t iv = 0;\n'
        '  uint32_t seq = 1;\n'
        '  uint16_t src = 0x0001;\n'
        '  uint8_t ttl = 7;\n'
        '  uint8_t tid = 1;\n'
        '  bool ready = false;\n'
        '\n'
        '  bool configure(const char *net_hex, const char *app_hex, uint16_t unicast = 1,\n'
        '                 uint32_t iv_index = 0, uint32_t start_seq = 1) {\n'
        '    auto hx = [](const char *s, uint8_t *o) -> bool {\n'
        '      if (strlen(s) != 32) return false;\n'
        '      for (int i = 0; i < 16; i++) {\n'
        '        auto nib = [](char c) -> int {\n'
        "          if (c >= '0' && c <= '9') return c - '0';\n"
        "          if (c >= 'a' && c <= 'f') return c - 'a' + 10;\n"
        "          if (c >= 'A' && c <= 'F') return c - 'A' + 10;\n"
        '          return -1;\n'
        '        };\n'
        '        int a = nib(s[i * 2]), b = nib(s[i * 2 + 1]);\n'
        '        if (a < 0 || b < 0) return false;\n'
        '        o[i] = (a << 4) | b;\n'
        '      }\n'
        '      return true;\n'
        '    };\n'
        '    if (!hx(net_hex, net_key) || !hx(app_hex, app_key)) return false;\n'
        '    k2(net_key, nid, enc_key, priv_key);\n'
        '    aid = k4(app_key);\n'
        '    iv = iv_index;\n'
        '    src = unicast;\n'
        '    seq = start_seq ? start_seq : 1;\n'
        '    ready = true;\n'
        '    return true;\n'
        '  }\n'
        '\n'
        '  uint32_t next_seq() { return seq & 0xFFFFFF; }\n'
        '  uint8_t next_tid() { uint8_t v = tid++; return v ? v : (tid = 1); }\n'
        '\n'
        '  // 构建 AD structure: [len=1+N][0x2A][...]，返回 hex 字符串\n'
        '  std::string ad(uint16_t dst, const uint8_t *access, size_t alen) {\n'
        '    if (!ready || alen == 0) return "";\n'
        '    uint32_t s = next_seq();\n'
        '    uint8_t enc[64];\n'
        '    encrypt_access(app_key, s, src, dst, iv, access, alen, enc, 4);\n'
        '    uint8_t transport[64];\n'
        '    transport[0] = 0x40 | (aid & 0x3F);  // AKF=1, AID\n'
        '    memcpy(transport + 1, enc, alen + 4);\n'
        '    seq++;\n'
        '    auto pdu = encrypt_network(nid, enc_key, priv_key, iv, ttl, s, src, dst,\n'
        '                               transport, alen + 5);\n'
        '    static const char *H = "0123456789abcdef";\n'
        '    char head[3];\n'
        '    snprintf(head, sizeof(head), "%02x", (unsigned)(pdu.size() + 1));\n'
        '    std::string out(head);\n'
        '    out += "2a";\n'
        '    for (auto b : pdu) { out += H[b >> 4]; out += H[b & 0x0F]; }\n'
        '    return out;\n'
        '  }\n'
        '\n'
        '  // ---- 高层命令 ----\n'
        '  // SIG Generic OnOff Set Unack: 82 03 [onoff] [tid]\n'
        '  std::string onoff(uint16_t dst, bool on) {\n'
        '    uint8_t a[4] = {0x82, 0x03, (uint8_t)(on ? 1 : 0), next_tid()};\n'
        '    return ad(dst, a, 4);\n'
        '  }\n'
        '  // SIG Light Lightness Set Unack: 82 4D [lightness LE] [tid]\n'
        '  std::string lightness(uint16_t dst, uint8_t pct) {\n'
        '    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);\n'
        '    uint8_t a[5] = {0x82, 0x4D, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8), next_tid()};\n'
        '    return ad(dst, a, 5);\n'
        '  }\n'
        '  // SIG Light CTL Temperature Set Unack: 82 65 [temp LE] [delta LE] [tid]\n'
        '  std::string color_temp(uint16_t dst, uint16_t kelvin) {\n'
        '    uint8_t a[7] = {0x82, 0x65, (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, 0, next_tid()};\n'
        '    return ad(dst, a, 7);\n'
        '  }\n'
        '  // SIG Light CTL Set Unack: 82 5F [lightness LE][temp LE][delta][tid]\n'
        '  std::string ctl(uint16_t dst, uint8_t pct, uint16_t kelvin) {\n'
        '    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);\n'
        '    uint8_t a[8] = {0x82, 0x5F, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8),\n'
        '                    (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, next_tid()};\n'
        '    return ad(dst, a, 8);\n'
        '  }\n'
        '  // Xiaomi MIoT set_property unack: C4 8F 03 [siid][piid][value4][tid][type]\n'
        '  std::string miot_set(uint16_t dst, uint8_t siid, uint8_t piid,\n'
        '                       uint32_t value, uint8_t type = 0) {\n'
        '    uint8_t a[12] = {0xC4, 0x8F, 0x03, siid, piid,\n'
        '                     (uint8_t)(value & 0xFF), (uint8_t)((value >> 8) & 0xFF),\n'
        '                     (uint8_t)((value >> 16) & 0xFF), (uint8_t)((value >> 24) & 0xFF),\n'
        '                     next_tid(), type, 0};\n'
        '    return ad(dst, a, 11);\n'
        '  }\n'
        '};\n'
        '\n'
        '}  // namespace xiaomi_mesh\n'
    ),
    'templates/room.yaml': (
        "# templates/room.yaml\n"
        "binary_sensor:\n"
        "  - platform: template\n"
        "    name: \"${room_name}灯光状态 ${room_id}_LightOn\"\n"
        "    id: ${room_id}_light_on\n"
        "    device_class: light\n"
        "  - platform: template\n"
        "    name: \"${room_name}风扇状态 ${room_id}_FanOn\"\n"
        "    id: ${room_id}_fan_on\n"
        "    device_class: running\n"
        "  - platform: template\n"
        "    name: \"${room_name}设备在线 ${room_id}_Online\"\n"
        "    id: ${room_id}_online\n"
        "    device_class: connectivity\n"
        "\n"
        "switch:\n"
        "  - platform: template\n"
        "    name: \"${room_name}灯光开关 ${room_id}_LightSw\"\n"
        "    id: ${room_id}_light_sw\n"
        "    icon: mdi:ceiling-light\n"
        "    optimistic: false\n"
        "    restore_mode: RESTORE_DEFAULT_OFF\n"
        "    turn_on_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].light_on = true;\n"
        "          if (g_devices[${device_index}].brightness < 1) g_devices[${device_index}].brightness = 50;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_light_on());\n"
        "    turn_off_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].light_on = false;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_light_off());\n"
        "    lambda: 'return g_devices[${device_index}].light_on;'\n"
        "\n"
        "  - platform: template\n"
        "    name: \"${room_name}风扇开关 ${room_id}_FanSw\"\n"
        "    id: ${room_id}_fan_sw\n"
        "    icon: mdi:fan\n"
        "    optimistic: false\n"
        "    restore_mode: RESTORE_DEFAULT_OFF\n"
        "    turn_on_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].fan_on = true;\n"
        "          if (g_devices[${device_index}].fan_speed < 1) g_devices[${device_index}].fan_speed = 1;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_fan_on());\n"
        "    turn_off_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].fan_on = false;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_fan_off());\n"
        "    lambda: 'return g_devices[${device_index}].fan_on;'\n"
        "\n"
        "number:\n"
        "  - platform: template\n"
        "    name: \"${room_name}亮度设置 ${room_id}_Brightness\"\n"
        "    id: ${room_id}_brt_n\n"
        "    min_value: 1\n"
        "    max_value: 100\n"
        "    step: 1\n"
        "    unit_of_measurement: \"%\"\n"
        "    icon: mdi:brightness-percent\n"
        "    set_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].brightness = (int)x;\n"
        "          g_devices[${device_index}].light_on = true;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_brightness((int)x));\n"
        "\n"
        "  - platform: template\n"
        "    name: \"${room_name}色温设置 ${room_id}_ColorTemp\"\n"
        "    id: ${room_id}_ct_n\n"
        "    min_value: 2700\n"
        "    max_value: 6500\n"
        "    step: 100\n"
        "    unit_of_measurement: \"K\"\n"
        "    icon: mdi:thermometer\n"
        "    set_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].color_temp = (int)x;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_color_temp((int)x));\n"
        "\n"
        "  - platform: template\n"
        "    name: \"${room_name}风速设置 ${room_id}_FanSpeed\"\n"
        "    id: ${room_id}_spd_n\n"
        "    min_value: 1\n"
        "    max_value: 6\n"
        "    step: 1\n"
        "    icon: mdi:fan-speed-1\n"
        "    set_action:\n"
        "      - lambda: |-\n"
        "          if (midea_device_offline(g_devices[${device_index}])) return;\n"
        "          g_devices[${device_index}].fan_speed = (int)x;\n"
        "          g_devices[${device_index}].fan_on = true;\n"
        "          ble_queue_add(g_devices[${device_index}].cmd_fan_on());\n"
        "\n"
        "sensor:\n"
        "  - platform: template\n"
        "    name: \"${room_name}亮度反馈 ${room_id}_Brt\"\n"
        "    id: ${room_id}_brt\n"
        "    unit_of_measurement: \"%\"\n"
        "    accuracy_decimals: 0\n"
        "  - platform: template\n"
        "    name: \"${room_name}色温反馈 ${room_id}_CT\"\n"
        "    id: ${room_id}_ct\n"
        "    unit_of_measurement: \"K\"\n"
        "  - platform: template\n"
        "    name: \"${room_name}风速反馈 ${room_id}_Spd\"\n"
        "    id: ${room_id}_spd\n"
        "\n"
        "text_sensor:\n"
        "  - platform: template\n"
        "    name: \"${room_name}设备反馈 ${room_id}_Presence\"\n"
        "    id: ${room_id}_presence\n"
        "    update_interval: never\n"
        "\n"
    ),
    'components/ble_tx/__init__.py': (
        'import esphome.codegen as cg\n'
        'import esphome.config_validation as cv\n'
        'from esphome.const import CONF_ID\n'
        '\n'
        'DEPENDENCIES = ["esp32"]\n'
        '\n'
        'ble_tx_ns = cg.esphome_ns.namespace("ble_tx")\n'
        'BLETx = ble_tx_ns.class_("BLETx", cg.Component)\n'
        '\n'
        'CONFIG_SCHEMA = cv.Schema({\n'
        '    cv.GenerateID(): cv.declare_id(BLETx),\n'
        '}).extend(cv.COMPONENT_SCHEMA)\n'
        '\n'
        'async def to_code(config):\n'
        '    var = cg.new_Pvariable(config[CONF_ID])\n'
        '    await cg.register_component(var, config)\n'
    ),
    'components/ble_tx/ble_tx.cpp': (
        "#include \"ble_tx.h\"\n"
        "#include \"esphome/core/log.h\"\n"
        "#include \"esp_gap_ble_api.h\"\n"
        "#include <cctype>\n"
        "#include <utility>\n"
        "\n"
        "namespace esphome { namespace ble_tx {\n"
        "static const char *TAG = \"homlux_ble_tx\";\n"
        "\n"
        "void BLETx::setup() {\n"
        "  ESP_LOGI(TAG, \"sender ready; dual-source fair scheduler active; GAP callback preserved\");\n"
        "}\n"
        "void BLETx::send_mesh_hex(const std::string &hex) { enqueue_(hex, Source::MESH); }\n"
        "void BLETx::send_midea_hex(const std::string &hex) { enqueue_(hex, Source::MIDEA); }\n"
        "\n"
        "void BLETx::enqueue_(const std::string &hex, Source source) {\n"
        "  const size_t split = hex.find('|');\n"
        "  Job job;\n"
        "  job.command = split == std::string::npos ? hex : hex.substr(0, split);\n"
        "  if (split != std::string::npos) job.end = hex.substr(split + 1);\n"
        "  job.source = source;\n"
        "  job.enqueued_ms = millis();\n"
        "  if (job.command.empty()) {\n"
        "    ESP_LOGW(TAG, \"empty %s command rejected\", source == Source::MIDEA ? \"Midea\" : \"Mesh\");\n"
        "    if (source == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;\n"
        "    return;\n"
        "  }\n"
        "  // Capacity includes the active transaction. A Midea control+END pair is one job.\n"
        "  if (queued_total_() + (state_ != State::IDLE ? 1U : 0U) >= 24U) {\n"
        "    ESP_LOGW(TAG, \"queue full: %s job rejected\", source == Source::MIDEA ? \"Midea\" : \"Mesh\");\n"
        "    if (source == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;\n"
        "    return;\n"
        "  }\n"
        "  if (source == Source::MIDEA) midea_queue_.push_back(std::move(job));\n"
        "  else mesh_queue_.push_back(std::move(job));\n"
        "  const uint32_t depth = (uint32_t) queued_total_() + (state_ != State::IDLE ? 1U : 0U);\n"
        "  if (depth > queue_high_watermark_) queue_high_watermark_ = depth;\n"
        "  ESP_LOGD(TAG, \"queued %s (mesh=%u midea=%u)\", source == Source::MIDEA ? \"Midea\" : \"Mesh\",\n"
        "           (unsigned) mesh_queue_.size(), (unsigned) midea_queue_.size());\n"
        "  pump_();\n"
        "}\n"
        "\n"
        "void BLETx::loop() {\n"
        "  const uint32_t now = millis();\n"
        "  if ((state_ == State::CONFIGURING || state_ == State::STOPPING ||\n"
        "       state_ == State::ADVERTISING || state_ == State::GAP) &&\n"
        "      (int32_t)(now - deadline_) >= 0) {\n"
        "    if (state_ == State::CONFIGURING) start_();\n"
        "    else if (state_ == State::ADVERTISING) stop_();\n"
        "    else if (state_ == State::STOPPING) next_phase_();\n"
        "    else if (state_ == State::GAP) {\n"
        "      if (retries_ > 0) {\n"
        "        state_ = State::IDLE;\n"
        "        configure_();\n"
        "      } else if (end_pending_) {\n"
        "        state_ = State::IDLE;\n"
        "        configure_();\n"
        "      } else {\n"
        "        if (current_valid_) {\n"
        "          const uint32_t duration = now - job_started_ms_;\n"
        "          last_job_duration_ms_ = duration;\n"
        "          if (duration > max_job_duration_ms_) max_job_duration_ms_ = duration;\n"
        "          if (current_source_ == Source::MIDEA) ++midea_sent_; else ++mesh_sent_;\n"
        "        }\n"
        "        current_valid_ = false;\n"
        "        current_ = {};\n"
        "        state_ = State::IDLE;\n"
        "        pump_();\n"
        "      }\n"
        "    }\n"
        "  } else if (state_ == State::IDLE) {\n"
        "    pump_();\n"
        "  }\n"
        "}\n"
        "\n"
        "void BLETx::pump_() {\n"
        "  if (state_ != State::IDLE || (mesh_queue_.empty() && midea_queue_.empty())) return;\n"
        "  // At most two consecutive Midea jobs while Mesh is waiting.\n"
        "  if (!mesh_queue_.empty() && (midea_queue_.empty() || consecutive_midea_ >= 2U)) {\n"
        "    current_ = std::move(mesh_queue_.front());\n"
        "    mesh_queue_.pop_front();\n"
        "    current_source_ = Source::MESH;\n"
        "    consecutive_midea_ = 0;\n"
        "  } else {\n"
        "    current_ = std::move(midea_queue_.front());\n"
        "    midea_queue_.pop_front();\n"
        "    current_source_ = Source::MIDEA;\n"
        "    if (consecutive_midea_ < 2U) ++consecutive_midea_;\n"
        "  }\n"
        "  phase_ = 0;\n"
        "  retries_ = 0;\n"
        "  end_pending_ = false;\n"
        "  current_valid_ = true;\n"
        "  job_started_ms_ = millis();\n"
        "  last_queue_wait_ms_ = job_started_ms_ - current_.enqueued_ms;\n"
        "  if (last_queue_wait_ms_ > max_queue_wait_ms_) max_queue_wait_ms_ = last_queue_wait_ms_;\n"
        "  configure_();\n"
        "}\n"
        "\n"
        "void BLETx::configure_() {\n"
        "  const std::string &packet = phase_ == 0 ? current_.command : current_.end;\n"
        "  if (packet.empty()) {\n"
        "    if (phase_ == 0 && !current_.end.empty()) {\n"
        "      phase_ = 1;\n"
        "      end_pending_ = true;\n"
        "      configure_();\n"
        "    } else {\n"
        "      end_pending_ = false;\n"
        "      state_ = State::GAP;\n"
        "      deadline_ = millis() + 200;\n"
        "    }\n"
        "    return;\n"
        "  }\n"
        "  data_ = decode_(packet);\n"
        "  if (data_.size() < 5 || data_.size() > 31) {\n"
        "    fail_(\"raw packet length invalid (must be 5..31)\");\n"
        "    return;\n"
        "  }\n"
        "  const esp_err_t err = esp_ble_gap_config_adv_data_raw(data_.data(), data_.size());\n"
        "  if (err != ESP_OK) {\n"
        "    fail_(\"config raw advertising data rejected\");\n"
        "    return;\n"
        "  }\n"
        "  // Keep ESPHome's GAP callback untouched; wait for asynchronous raw-data configuration.\n"
        "  state_ = State::CONFIGURING;\n"
        "  deadline_ = millis() + 80;\n"
        "}\n"
        "\n"
        "void BLETx::start_() {\n"
        "  esp_ble_adv_params_t p{};\n"
        "  p.adv_int_min = 0x40;\n"
        "  p.adv_int_max = 0x80;\n"
        "  p.adv_type = ADV_TYPE_NONCONN_IND;\n"
        "  p.own_addr_type = BLE_ADDR_TYPE_PUBLIC;\n"
        "  p.channel_map = ADV_CHNL_ALL;\n"
        "  p.adv_filter_policy = ADV_FILTER_ALLOW_SCAN_ANY_CON_ANY;\n"
        "  const esp_err_t err = esp_ble_gap_start_advertising(&p);\n"
        "  if (err != ESP_OK) {\n"
        "    fail_(\"start advertising rejected\");\n"
        "    return;\n"
        "  }\n"
        "  state_ = State::ADVERTISING;\n"
        "  deadline_ = millis() + (phase_ == 0 ? 500U : 300U);\n"
        "  retries_ = 0;\n"
        "  ESP_LOGI(TAG, \"%s phase %u broadcast %u ms, packet=%u bytes\",\n"
        "           current_source_ == Source::MIDEA ? \"Midea\" : \"Mesh\",\n"
        "           phase_, phase_ == 0 ? 500 : 300, (unsigned) data_.size());\n"
        "}\n"
        "\n"
        "void BLETx::stop_() {\n"
        "  const esp_err_t err = esp_ble_gap_stop_advertising();\n"
        "  if (err != ESP_OK) {\n"
        "    fail_(\"stop advertising rejected\");\n"
        "    return;\n"
        "  }\n"
        "  state_ = State::STOPPING;\n"
        "  deadline_ = millis() + 80;\n"
        "}\n"
        "\n"
        "void BLETx::next_phase_() {\n"
        "  state_ = State::IDLE;\n"
        "  if (phase_ == 0 && !current_.end.empty()) {\n"
        "    phase_ = 1;\n"
        "    end_pending_ = true;\n"
        "    deadline_ = millis() + 150;\n"
        "    state_ = State::GAP;\n"
        "    return;\n"
        "  }\n"
        "  end_pending_ = false;\n"
        "  deadline_ = millis() + 200;\n"
        "  state_ = State::GAP;\n"
        "}\n"
        "\n"
        "void BLETx::fail_(const char *why) {\n"
        "  ESP_LOGW(TAG, \"%s; source=%s phase=%u retry=%u\", why,\n"
        "           current_source_ == Source::MIDEA ? \"Midea\" : \"Mesh\", phase_, retries_);\n"
        "  if (retries_ < 2) {\n"
        "    ++retries_;\n"
        "    state_ = State::GAP;\n"
        "    deadline_ = millis() + (250U * retries_);\n"
        "    return;\n"
        "  }\n"
        "  if (current_source_ == Source::MIDEA) ++midea_dropped_; else ++mesh_dropped_;\n"
        "  retries_ = 0;\n"
        "  current_valid_ = false;\n"
        "  current_ = {};  // Drop the entire transaction, including its END frame.\n"
        "  end_pending_ = false;\n"
        "  state_ = State::GAP;\n"
        "  deadline_ = millis() + 200;\n"
        "}\n"
        "\n"
        "std::vector<uint8_t> BLETx::decode_(const std::string &hex) {\n"
        "  std::vector<uint8_t> out;\n"
        "  int high = -1;\n"
        "  for (char c : hex) {\n"
        "    if (!std::isxdigit(static_cast<unsigned char>(c))) continue;\n"
        "    const int v = std::isdigit(static_cast<unsigned char>(c)) ? c - '0' : std::tolower(c) - 'a' + 10;\n"
        "    if (high < 0) high = v;\n"
        "    else {\n"
        "      out.push_back((uint8_t) ((high << 4) | v));\n"
        "      high = -1;\n"
        "    }\n"
        "  }\n"
        "  if (high >= 0) ESP_LOGW(TAG, \"odd hex nibble ignored\");\n"
        "  return out;\n"
        "}\n"
        "} }\n"
        "\n"
    ),
    'components/ble_tx/ble_tx.h': (
        "#pragma once\n"
        "#include \"esphome/core/component.h\"\n"
        "#include <cstddef>\n"
        "#include <deque>\n"
        "#include <string>\n"
        "#include <vector>\n"
        "#include <cstdint>\n"
        "\n"
        "namespace esphome { namespace ble_tx {\n"
        "class BLETx : public Component {\n"
        " public:\n"
        "  void setup() override;\n"
        "  void loop() override;\n"
        "  void send_hex(const std::string &hex) { send_mesh_hex(hex); }\n"
        "  void send_mesh_hex(const std::string &hex);\n"
        "  void send_midea_hex(const std::string &hex);\n"
        "  uint32_t mesh_queue_depth() const { return (uint32_t) mesh_queue_.size(); }\n"
        "  uint32_t midea_queue_depth() const { return (uint32_t) midea_queue_.size(); }\n"
        "  uint32_t mesh_dropped() const { return mesh_dropped_; }\n"
        "  uint32_t midea_dropped() const { return midea_dropped_; }\n"
        "  uint32_t mesh_sent() const { return mesh_sent_; }\n"
        "  uint32_t midea_sent() const { return midea_sent_; }\n"
        "  uint32_t last_queue_wait_ms() const { return last_queue_wait_ms_; }\n"
        "  uint32_t max_queue_wait_ms() const { return max_queue_wait_ms_; }\n"
        "  uint32_t last_job_duration_ms() const { return last_job_duration_ms_; }\n"
        "  uint32_t max_job_duration_ms() const { return max_job_duration_ms_; }\n"
        "  uint32_t queue_high_watermark() const { return queue_high_watermark_; }\n"
        " private:\n"
        "  enum class State : uint8_t { IDLE, CONFIGURING, ADVERTISING, STOPPING, GAP };\n"
        "  enum class Source : uint8_t { MESH, MIDEA };\n"
        "  struct Job {\n"
        "    std::string command;\n"
        "    std::string end;\n"
        "    uint32_t enqueued_ms{0};\n"
        "    Source source{Source::MESH};\n"
        "  };\n"
        "  State state_{State::IDLE};\n"
        "  std::deque<Job> mesh_queue_;\n"
        "  std::deque<Job> midea_queue_;\n"
        "  Job current_{};\n"
        "  Source current_source_{Source::MESH};\n"
        "  std::vector<uint8_t> data_;\n"
        "  uint32_t deadline_{0};\n"
        "  uint32_t job_started_ms_{0};\n"
        "  uint32_t last_queue_wait_ms_{0};\n"
        "  uint32_t max_queue_wait_ms_{0};\n"
        "  uint32_t last_job_duration_ms_{0};\n"
        "  uint32_t max_job_duration_ms_{0};\n"
        "  uint32_t mesh_dropped_{0};\n"
        "  uint32_t midea_dropped_{0};\n"
        "  uint32_t mesh_sent_{0};\n"
        "  uint32_t midea_sent_{0};\n"
        "  uint32_t queue_high_watermark_{0};\n"
        "  uint8_t phase_{0};\n"
        "  uint8_t retries_{0};\n"
        "  uint8_t consecutive_midea_{0};\n"
        "  bool end_pending_{false};\n"
        "  bool current_valid_{false};\n"
        "  void enqueue_(const std::string &hex, Source source);\n"
        "  size_t queued_total_() const { return mesh_queue_.size() + midea_queue_.size(); }\n"
        "  void pump_();\n"
        "  void configure_();\n"
        "  void start_();\n"
        "  void stop_();\n"
        "  void next_phase_();\n"
        "  void fail_(const char *why);\n"
        "  static std::vector<uint8_t> decode_(const std::string &hex);\n"
        "};\n"
        "} }\n"
        "\n"
    ),
}

def ensure_file(rel_path, lines):
    """文件缺失时用内置副本创建(含多级目录)；已存在则不覆盖, 保留用户改动。"""
    if os.path.exists(rel_path):
        return False
    d = os.path.dirname(rel_path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(rel_path, 'w', encoding='utf-8', newline='') as f:
        f.write(''.join(lines))
    return True


# ============ 多板自动展开 ============
def expand_boards(data):
    """按 board_count + board_rules 自动生成 N 块板, 再用 board_overrides 按 name 覆盖。

    自动生成字段: name / friendly_name / variant / with_button / src_addr / output / role
    覆盖表只写与默认不同的字段, src_addr 覆盖时由调用方负责保持唯一。
    """
    count = int(data.get('board_count', 1))
    if count < 1 or count > 64:
        raise SystemExit(f"[ERROR] board_count 必须是 1~64, 当前为 {count}")

    rules = data.get('board_rules') or {}
    overrides = {o['name']: o for o in (data.get('board_overrides') or [])}

    prefix = rules.get('name_prefix', 'ble')
    start = int(rules.get('name_start', 3))
    fprefix = rules.get('friendly_prefix', 'cct')
    src_base = int(str(rules.get('src_addr_start', '0x0100')), 16)
    oprefix = rules.get('output_prefix', 'ble_gateway')
    vdefault = rules.get('variant_default', 'NO-BUTTON')
    bdefault = bool(rules.get('with_button_default', False))

    boards = []
    for i in range(count):
        index = start + i
        name = f"{prefix}-{index}"
        board = {
            'name': name,
            'friendly_name': fprefix if i == 0 else f"{fprefix}{i + 1}",
            'variant': vdefault,
            'with_button': bdefault,
            'src_addr': f"0x{src_base + i:04X}",
            'output': f"{oprefix}_{index}.yaml",
            'role': f"第 {i + 1} 块 ESP32 蓝牙代理覆盖",
        }
        # 用特例表覆盖 (name 本身不可改)
        for key, value in overrides.get(name, {}).items():
            if key != 'name':
                board[key] = value
        # 一致性: with_button 与 variant 联动, 避免只改一处导致固件与说明不符
        if board.get('with_button') and board.get('variant') != 'WITH-BUTTON':
            board['variant'] = 'WITH-BUTTON'
        boards.append(board)

    # 唯一性 & 合法性校验 —— 多板冲突大部分源于此
    for field in ('name', 'src_addr', 'output'):
        values = [str(b[field]).lower() for b in boards]
        if len(values) != len(set(values)):
            raise SystemExit(f"[ERROR] 板子 {field} 重复: {values}")
    for b in boards:
        addr = int(str(b['src_addr']), 16)
        if addr < 2 or addr > 0x7FFF:
            raise SystemExit(f"[ERROR] {b['name']} src_addr={b['src_addr']} 越界 (需 0x0002~0x7FFF)")
    return boards


def variant_tag(board):
    """固件变体短标签: 有按键 btn / 无按键 nobtn (与历史命名一致)。"""
    return 'btn' if board.get('with_button') else 'nobtn'


def board_label(board):
    """CI artifact / 固件文件名的短标签, 全局唯一。"""
    return f"{board['name']}-{variant_tag(board)}"


def emit_matrix(boards):
    """输出供 GitHub Actions fromJson 使用的 matrix。"""
    import json
    include = []
    for b in boards:
        include.append({
            'config': b['output'],
            'label': board_label(b),
            'device': b['name'],
            'board': b['name'],
            'role': b.get('role', ''),
            'variant': b['variant'],
            'src_addr': b['src_addr'],
            'friendly_name': b['friendly_name'],
        })
    print(json.dumps({'include': include}, ensure_ascii=False))


def emit_release_body(boards, mesh):
    """输出 Release 说明正文 (含固件表格), 供 CI 写进 body_path。"""
    lines = [
        '## 多板 ESP32 网关固件自动构建',
        '',
        f'本次共编译 **{len(boards)}** 块板。全部内置：美的 HomLux BLE 控制 + 小米 Mesh 本地发射 + 蓝牙代理。',
        'HA 安装原版 `esphome-xiaomi-mesh` 集成即可使用，无需任何补丁。',
        '',
        '| # | 固件 (OTA) | 设备名 | src_addr | 变体 | 用途 |',
        '|---|---|---|---|---|---|',
    ]
    for i, b in enumerate(boards, 1):
        lines.append(
            f"| {i} | `{board_label(b)}-r*.bin` "
            f"| {b['name']} | {b['src_addr']} | {b['variant']} | {b.get('role', '')} |"
        )
    lines += [
        '',
        '### 多板共存说明',
        '',
        '- 每块板 `name` 与 `src_addr` 均唯一，可同时在线，蓝牙代理覆盖不同区域，不会互相顶掉。',
        '- 因为 `name` 不同，各板固件**不能互刷**，请按设备名选择对应固件。',
        '- GPIO / Mesh 密钥全板一致，控制的是同一批灯；HA 集成只需指向其中一块板发命令。',
        f"- Mesh 灯数量: {len(mesh.get('lights', []))} 个；net_key/app_key 已在编译期写入固件。",
        '',
        '### 烧录方式',
        '',
        '- `.bin`：已在运行的设备用 OTA 在线升级（对应设备名）。',
        '- `.factory.bin`：首次 USB/串口烧录。',
        '',
        '> 固件数量由 `devices.yaml` 的 `board_count` 控制，改一个数字即可增减。',
    ]
    print('\n'.join(lines))


def write_manifest(boards, devices, mesh):
    """生成本地固件清单文件, 便于人工核对每块板的身份与说明。"""
    lines = [
        '# 固件清单 (自动生成)',
        '',
        f'- 板数: {len(boards)}',
        f'- 美的房间: {len(devices)}',
        f"- 小米 Mesh 灯: {len(mesh.get('lights', []))}",
        '',
        '| 设备名 | 显示名 | src_addr | 变体 | 按键 | 配置 | 用途 |',
        '|---|---|---|---|---|---|---|',
    ]
    for b in boards:
        lines.append(
            f"| {b['name']} | {b['friendly_name']} | {b['src_addr']} | {b['variant']} "
            f"| {'是' if b.get('with_button') else '否'} | {b['output']} | {b.get('role', '')} |"
        )
    with open('FIRMWARE_MANIFEST.md', 'w', encoding='utf-8', newline='') as f:
        f.write('\n'.join(lines) + '\n')
    print('  generated FIRMWARE_MANIFEST.md')


def board_header(board):
    """写进每块板配置顶部的说明注释。"""
    return (
        '# ============================================================\n'
        f"# 固件配置: {board['output']}\n"
        f"# 设备名: {board['name']}    HA 显示名: {board['friendly_name']}\n"
        f"# Mesh src_addr: {board['src_addr']}    变体: {board['variant']}\n"
        f"# 用途: {board.get('role', '')}\n"
        '# 由 generate.py 从 devices.yaml 生成, 请勿手改\n'
        '# ============================================================\n'
    )


# Canonical source templates override embedded fallback copies for recovery consistency.
import json as _json
EMBEDDED_TEMPLATES['midea_ble_controller.h.j2'] = "#pragma once\n#include <vector>\n#include <string>\n#include <cmath>\n#include <cstring>\n#include <cstdint>\n#include <cstdio>\n#include <algorithm>\n#include <functional>\n#include <Arduino.h> // 确保 Arduino 框架下 millis() 可用\n\n// ================================================================\n//                    实体同步回调\n// ================================================================\nstruct MideaDevice;\nusing EntitySyncCallback = std::function<void(int idx, const MideaDevice& dev)>;\nstatic EntitySyncCallback g_sync_callback = nullptr;\n\nstatic void register_entity_sync(EntitySyncCallback cb) {\n    g_sync_callback = cb;\n}\n\n// ================================================================\n//                    1. 美的 BLE 协议 - 指令生成\n// ================================================================\ninline std::vector<uint8_t> midea_encode_table(const std::string &mac) {\n    uint8_t hx[6];\n    for(int i=0; i<6; i++) hx[i] = std::stoi(mac.substr(i*2, 2), nullptr, 16);\n    std::vector<uint8_t> tb(16);\n    int l=0, r=1;\n    for(int i=0; i<15; i++) {\n        tb[i] = (hx[l] + hx[r]) & 0xFF;\n        r++;\n        if(r==6) { l++; r=l+1; }\n    }\n    tb[15] = 0;\n    for(int i=0; i<6; i++) tb[15] = (tb[15] + hx[i]) & 0xFF;\n    return tb;\n}\n\ninline std::string midea_make_packet(const std::string &mac, const std::vector<uint8_t> &values, int flag) {\n    auto tb = midea_encode_table(mac);\n    uint8_t ch=0x01, ver=0x01;\n    uint8_t cmd_type = (values.size() > 1) ? 0x01 : 0x00;\n    uint8_t chk = (ch + ver + cmd_type);\n    for(auto v : values) chk = (chk + v) & 0xFF;\n    std::vector<uint8_t> p = {ch, ver, cmd_type};\n    for(auto v : values) p.push_back(v);\n    while(p.size() < 15) p.push_back(0x00);\n    p.push_back(chk);\n    const char* H = \"0123456789ABCDEF\";\n    auto th = [&](uint8_t b) -> std::string { return std::string(1, H[b>>4]) + std::string(1, H[b&0xF]); };\n    std::string s = \"0201021BFF114D19\" + th(0x10 | (flag & 0x0F)) + mac + \"01\";\n    int idx = flag & 0x0F;\n    for(size_t i=1; i<16; i++) { s += th(p[i] ^ tb[idx % 16]); idx++; }\n    return s;\n}\n\ninline std::string midea_end_packet(const std::string &mac, int flag) { return midea_make_packet(mac, {0x00}, flag); }\ninline std::string midea_build_cmd(const std::string &mac, const std::vector<uint8_t> &values, int ctrl_f, int end_f) {\n    return midea_make_packet(mac, values, ctrl_f) + \"|\" + midea_end_packet(mac, end_f);\n}\n\ninline uint8_t midea_kelvin_to_val(int kelvin) { return std::max(0, std::min(255, (int)std::round((kelvin - 2700.0) * 255.0 / 3800.0))); }\ninline uint8_t midea_pct_to_val(int pct) { return std::round(pct * 255.0 / 100.0); }\n\ninline std::string midea_light_on(const std::string &mac, int pct, int kelvin) { (void)pct; (void)kelvin; return midea_build_cmd(mac, {0x06}, 2, 4); }\ninline std::string midea_light_off(const std::string &mac) { return midea_build_cmd(mac, {0x06}, 2, 4); }\ninline std::string midea_light_brightness(const std::string &mac, int pct, int current_ct) { return midea_build_cmd(mac, {0x5B, midea_pct_to_val(pct), midea_kelvin_to_val(current_ct)}, 2, 4); }\ninline std::string midea_light_color_temp(const std::string &mac, int kelvin) { return midea_build_cmd(mac, {0x55, midea_kelvin_to_val(kelvin)}, 7, 12); }\n\ninline std::string midea_fan_on(const std::string &mac, int speed) {\n    uint8_t cmd; int cf, ef;\n    switch(speed) {\n        case 1: cmd=0x19; cf=10; ef=7;  break; case 2: cmd=0x1A; cf=0;  ef=5;  break;\n        case 3: cmd=0x81; cf=13; ef=5;  break; case 4: cmd=0x88; cf=8;  ef=12; break;\n        case 5: cmd=0x85; cf=10; ef=12; break; case 6: cmd=0x86; cf=5;  ef=1;  break;\n        default: return \"\";\n    }\n    return midea_build_cmd(mac, {cmd}, cf, ef);\n}\ninline std::string midea_fan_off(const std::string &mac) { return midea_build_cmd(mac, {0x09}, 8, 15); }\ninline std::string midea_fan_nature(const std::string &mac) { return midea_build_cmd(mac, {0x1B}, 3, 9); }\ninline std::string midea_fan_reverse(const std::string &mac) { return midea_build_cmd(mac, {0x1C}, 6, 10); }\ninline std::string midea_display_toggle(const std::string &mac) { return midea_build_cmd(mac, {0x8C}, 1, 11); }\ninline std::string midea_fan_delay(const std::string &mac, int hours) {\n    uint8_t cmd = 0;\n    switch (hours) {\n        case 0: cmd=0x50; break; case 1: cmd=0x52; break; case 2: cmd=0x53; break;\n        case 3: cmd=0x54; break; case 4: cmd=0x56; break; case 5: cmd=0x57; break;\n        case 6: cmd=0x58; break; default: return \"\";\n    }\n    return midea_build_cmd(mac, {cmd}, 4, 8);\n}\ninline std::string midea_light_scene_bright(const std::string &mac) { return midea_build_cmd(mac, {0x5B, 0xFF, 0xFF}, 2, 4); }\ninline std::string midea_light_scene_soft(const std::string &mac) { return midea_build_cmd(mac, {0x5B, 0x7F}, 2, 4); }\n\n// ================================================================\n//                    2. 辅助函数 & 设备模型\n// ================================================================\nstatic std::string mac_bytes_to_str(const uint8_t* mac) {\n    char buf[13]; snprintf(buf, sizeof(buf), \"%02X%02X%02X%02X%02X%02X\", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]); return std::string(buf);\n}\nstatic int raw_to_percent(uint8_t raw) { int p = (int)(raw / 255.0f * 100.0f); return (p < 0) ? 0 : ((p > 100) ? 100 : p); }\nstatic int raw_to_kelvin(uint8_t raw) { int p = (int)(raw / 255.0f * 100.0f); if(p<0)p=0; if(p>100)p=100; return 2700 + (6500 - 2700) * p / 100; }\n\n#define DEVICE_COUNT {{ devices | length }}\n\nstruct MideaDevice {\n    const char* name;\n    uint8_t mac[6];\n    const char* light_topic;\n    const char* fan_topic;\n    bool light_on = false;\n    int brightness = 50;\n    int color_temp = 4600;\n    bool fan_on = false;\n    int fan_speed = 1;\n    bool fan_reverse = false;\n    bool fan_nature = false;\n    bool display_closed = false;\n    bool fan_extra_valid = false;\n    int fan_timer_minutes = 0;\n    bool fan_timer_valid = false;\n    bool online = false;\n    bool ever_seen = false;\n    uint32_t last_seen_ms = 0;\n    // 首次收到有效广播时也同步一次，避免默认值与广播值相同而漏发 HA 初始状态。\n    bool state_initialized = false;\n    uint32_t last_publish_ms = 0;\n    std::string mac_str() const { return mac_bytes_to_str(mac); }\n    std::string cmd_light_on() const { return midea_light_on(mac_str(), brightness, color_temp); }\n    std::string cmd_light_off() const { return midea_light_off(mac_str()); }\n    std::string cmd_fan_on() const { return midea_fan_on(mac_str(), fan_speed); }\n    std::string cmd_fan_off() const { return midea_fan_off(mac_str()); }\n    std::string cmd_brightness(int brt) const { return midea_light_brightness(mac_str(), brt, color_temp); }\n    std::string cmd_color_temp(int ct) const { return midea_light_color_temp(mac_str(), ct); }\n    bool update_light(bool on, int brt, int ct) { bool c=(light_on!=on)||(brightness!=brt)||(color_temp!=ct); if(c){light_on=on;brightness=brt;color_temp=ct;} return c; }\n    bool update_fan(bool on, int spd) { bool c=(fan_on!=on)||(fan_speed!=spd); if(c){fan_on=on;fan_speed=spd;} return c; }\n};\n\nstatic MideaDevice g_devices[DEVICE_COUNT] = {\n    {% for dev in devices %}\n    {\"{{ dev.name }}\", {0}, \"{{ dev.light_topic }}\", \"{{ dev.fan_topic }}\"}{% if not loop.last %},{% endif %}\n    {% endfor %}\n};\n\nstatic void set_device_mac(int idx, const std::string& mac_str) {\n    if (idx < 0 || idx >= DEVICE_COUNT || mac_str.length() != 12) return;\n    for(int i=0; i<6; i++) g_devices[idx].mac[i] = (uint8_t)std::stoi(mac_str.substr(i*2, 2), nullptr, 16);\n}\n\n// ================================================================\n//                    3. 队列 & MQTT & BLE 解析\n// ================================================================\nstatic std::function<void(const std::string&)> g_ble_send_fn = nullptr;\nstatic std::function<void(const char*, const char*)> g_mqtt_pub_fn = nullptr;\n\nstatic void ble_set_send_function(std::function<void(const std::string&)> fn) { g_ble_send_fn = fn; }\nstatic void mqtt_set_publish_function(std::function<void(const char*, const char*)> fn) { g_mqtt_pub_fn = fn; }\n\n// 美的命令直接进入 BLETx 共享 FIFO，与小米 Mesh 使用同一个发送调度器。\n// BLETx 会把 control/end 两帧作为同一个 Job 连续发送，避免被 Mesh 帧插入。\nstatic void ble_queue_add(const std::string& hex) {\n    if (hex.empty()) return;\n    if (g_ble_send_fn) g_ble_send_fn(hex);\n}\n\n// 👇 修复：使用 millis()\nstatic void device_publish_bemfa(MideaDevice& dev) {\n    // 离线时不再把最后一次状态当作实时反馈重复发布。\n    if (!dev.online || !g_mqtt_pub_fn || millis() - dev.last_publish_ms < 200) return;\n    dev.last_publish_ms = millis();\n    std::string lt = std::string(dev.light_topic) + \"/up\";\n    g_mqtt_pub_fn(lt.c_str(), dev.light_on ? (\"on#\" + std::to_string(dev.brightness) + \"#\" + std::to_string(dev.color_temp)).c_str() : \"off\");\n    std::string ft = std::string(dev.fan_topic) + \"/up\";\n    g_mqtt_pub_fn(ft.c_str(), dev.fan_on ? (\"on#\" + std::to_string(dev.fan_speed)).c_str() : \"off\");\n    if (dev.fan_extra_valid) {\n        const std::string rt = std::string(dev.fan_topic) + \"_reverse/up\";\n        const std::string nt = std::string(dev.fan_topic) + \"_nature/up\";\n        const std::string dt = std::string(dev.fan_topic) + \"_display/up\";\n        g_mqtt_pub_fn(rt.c_str(), dev.fan_reverse ? \"on\" : \"off\");\n        g_mqtt_pub_fn(nt.c_str(), dev.fan_nature ? \"on\" : \"off\");\n        g_mqtt_pub_fn(dt.c_str(), dev.display_closed ? \"off\" : \"on\");\n    }\n    if (dev.fan_timer_valid) {\n        const std::string tt = std::string(dev.fan_topic) + \"_timer/up\";\n        g_mqtt_pub_fn(tt.c_str(), std::to_string(dev.fan_timer_minutes).c_str());\n    }\n}\n\nstatic void publish_all_devices() { for (int i = 0; i < DEVICE_COUNT; i++) { g_devices[i].last_publish_ms = 0; device_publish_bemfa(g_devices[i]); } }\n\nstatic void tick_device_presence() {\n    const uint32_t now = millis();\n    for (int i = 0; i < DEVICE_COUNT; ++i) {\n        MideaDevice& dev = g_devices[i];\n        if (dev.online && (uint32_t)(now - dev.last_seen_ms) >= 60000U) {\n            dev.online = false;\n            if (g_sync_callback) g_sync_callback(i, dev);\n        }\n    }\n}\n\nstatic int parse_ble_device(const uint8_t* raw, size_t sz, int idx) {\n    MideaDevice& dev = g_devices[idx];\n    for (int i = 2; i <= (int)sz - 6; i++) {\n        if (memcmp(&raw[i], dev.mac, 6) != 0) continue;\n        int rem = (int)sz - i; if (rem < 16) return -1;\n        const uint32_t now = millis();\n        const bool came_online = !dev.online;\n        dev.last_seen_ms = now;\n        dev.ever_seen = true;\n        dev.online = true;\n        bool l=false; int b=0, c=2700; bool f=false; int s=0;\n        bool extra_changed = false;\n        uint8_t mode = raw[i+8];\n        bool alt = (mode==0x10||mode==0x11||mode==0x12||mode==0x13||mode==0x20||mode==0x21||mode==0x32||mode==0x33);\n        if (alt) { l=(mode==0x11||mode==0x13||mode==0x21||mode==0x33); f=(mode==0x12||mode==0x13||mode==0x20||mode==0x21||mode==0x32||mode==0x33); b=raw_to_percent(raw[i+11]); c=raw_to_kelvin(raw[i+12]); s=f?(raw[i+15]+1):0; }\n        else {\n            if(rem>=8) l=(raw[i+7]&0x01)!=0;\n            if(rem>=13) b=raw_to_percent(raw[i+12]);\n            if(rem>=14) c=raw_to_kelvin(raw[i+13]);\n            if(rem>=17) {\n                const uint8_t fan_flags = raw[i+16];\n                f=(fan_flags&0x01)!=0;\n                if(rem>=18) {\n                    const bool reverse_now = (fan_flags&0x02)!=0;\n                    const bool nature_now = (fan_flags&0x04)!=0;\n                    const bool display_now = (fan_flags&0x10)!=0;\n                    const int timer_now = ((int)raw[i+14] << 8) | (int)raw[i+15];\n                    extra_changed = !dev.fan_extra_valid || dev.fan_reverse != reverse_now ||\n                        dev.fan_nature != nature_now || dev.display_closed != display_now ||\n                        !dev.fan_timer_valid || dev.fan_timer_minutes != timer_now;\n                    dev.fan_reverse = reverse_now;\n                    dev.fan_nature = nature_now;\n                    dev.display_closed = display_now;\n                    dev.fan_extra_valid = true;\n                    dev.fan_timer_minutes = timer_now;\n                    dev.fan_timer_valid = true;\n                    s=raw[i+17]+1;\n                }\n            }\n        }\n        if(f&&(s<1||s>6)){int fs=0;if(rem>=16){int t=raw[i+15]+1;if(t>=1&&t<=6)fs=t;}if(fs==0&&rem>=18){int t=raw[i+17]+1;if(t>=1&&t<=6)fs=t;}s=(fs>=1&&fs<=6)?fs:1;}\n        bool lc = dev.update_light(l, b, c); bool fc = dev.update_fan(f, s);\n        const bool first_report = !dev.state_initialized;\n        if (first_report) dev.state_initialized = true;\n        if (lc || fc || extra_changed || first_report || came_online) {\n            device_publish_bemfa(dev);\n            if (g_sync_callback) g_sync_callback(idx, dev);\n            return idx;\n        }\n        return -1;\n    }\n    return -1;\n}\n\nstatic int parse_ble_advertisement(const std::vector<uint8_t>& raw) { if (raw.size() < 20) return -1; for (int i = 0; i < DEVICE_COUNT; i++) { int idx = parse_ble_device(raw.data(), raw.size(), i); if (idx >= 0) return idx; } return -1; }\n\nstatic void handle_light_mqtt(int idx, const std::string& p) {\n    if (idx < 0 || idx >= DEVICE_COUNT) return;\n    MideaDevice& dev = g_devices[idx];\n    if (p == \"on\" || p == \"off\") ble_queue_add(dev.cmd_light_on());\n    else if (p.find(\"on#\") == 0) {\n        std::string r = p.substr(3);\n        size_t pos = r.find('#');\n        int brt = std::stoi(r.substr(0, pos));\n        ble_queue_add(midea_light_brightness(dev.mac_str(), brt, dev.color_temp));\n        if (pos != std::string::npos) {\n            int ct = std::stoi(r.substr(pos + 1));\n            if (ct >= 2700 && ct <= 6500) ble_queue_add(midea_light_color_temp(dev.mac_str(), ct));\n        }\n    } else if (p == \"bright\") ble_queue_add(midea_light_scene_bright(dev.mac_str()));\n    else if (p == \"soft\") ble_queue_add(midea_light_scene_soft(dev.mac_str()));\n    // 设备状态仅在收到下一帧真实 BLE 广播后同步。\n}\n\nstatic void handle_fan_mqtt(int idx, const std::string& p) {\n    if (idx < 0 || idx >= DEVICE_COUNT) return;\n    MideaDevice& dev = g_devices[idx];\n    if (p == \"on\") ble_queue_add(midea_fan_on(dev.mac_str(), dev.fan_speed < 1 ? 1 : dev.fan_speed));\n    else if (p == \"off\") ble_queue_add(dev.cmd_fan_off());\n    else if (p == \"reverse\") ble_queue_add(midea_fan_reverse(dev.mac_str()));\n    else if (p == \"nature\") ble_queue_add(midea_fan_nature(dev.mac_str()));\n    else if (p == \"display\") ble_queue_add(midea_display_toggle(dev.mac_str()));\n    else if (p.rfind(\"speed#\", 0) == 0) {\n        int speed = std::stoi(p.substr(6));\n        if (speed >= 1 && speed <= 6) ble_queue_add(midea_fan_on(dev.mac_str(), speed));\n    } else if (p.rfind(\"timer#\", 0) == 0) {\n        int hours = std::stoi(p.substr(6));\n        if (hours >= 0 && hours <= 6) ble_queue_add(midea_fan_delay(dev.mac_str(), hours));\n    } else if (p.find(\"on#\") == 0) {\n        int speed = std::stoi(p.substr(3));\n        if (speed < 1) speed = 1;\n        if (speed > 6) speed = 6;\n        ble_queue_add(midea_fan_on(dev.mac_str(), speed));\n    }\n    // 设备状态仅在收到下一帧真实 BLE 广播后同步。\n}\n\n\n// 👇 修复：使用 millis()\nstatic void tick_heartbeat() { \n    static uint32_t last_hb = 0; \n    if (millis() - last_hb < 60000) return; \n    last_hb = millis(); \n    publish_all_devices(); \n}\n"
EMBEDDED_TEMPLATES['ble_gateway.yaml.j2'] = "# ===================== 项目配置 & MAC 地址管理 =====================\n# 由 generate.py 渲染，勿手改；改配置请编辑 devices.yaml\nsubstitutions:\n  device_name: \"{{ device.name }}\"\n  friendly_name: \"{{ device.friendly_name }}\"\n  project_name: \"{{ device.friendly_name }}\"\n  variant_name: \"{{ variant_cfg.variant }}\"\n  build_time: \"Unknown\"\n  {% for dev in devices %}\n  mac_{{ dev.id }}: \"{{ dev.mac }}\"\n  {% endfor %}\n\nesphome:\n  name: ${device_name}\n  friendly_name: \"${friendly_name}\"\n  comment: \"${project_name} - ${variant_name} - Build: ${build_time}\"\n  includes:\n    - midea_ble_controller.h\n    - xiaomi_mesh.h\n    - mesh_devices.h\n  on_boot:\n    priority: 600\n    then:\n      - lambda: |-\n          {% for dev in devices %}\n          set_device_mac({{ loop.index0 }}, \"${mac_{{ dev.id }}}\");\n          {% endfor %}\n          ble_set_send_function([](const std::string& hex) { id(tx).send_midea_hex(hex); });\n          mqtt_set_publish_function([](const char* topic, const char* payload) { id(bemfa).publish(topic, payload); });\n          register_entity_sync([](int idx, const MideaDevice& dev) {\n              {% for dev in devices %}\n              if (idx == {{ loop.index0 }}) {\n                  if (dev.online) {\n                      id({{ dev.id }}_light_on).publish_state(dev.light_on);\n                      id({{ dev.id }}_fan_on).publish_state(dev.fan_on);\n                      id({{ dev.id }}_light_sw).publish_state(dev.light_on);\n                      id({{ dev.id }}_fan_sw).publish_state(dev.fan_on);\n                      id({{ dev.id }}_brt).publish_state(dev.brightness);\n                      id({{ dev.id }}_ct).publish_state(dev.color_temp);\n                      id({{ dev.id }}_spd).publish_state(dev.fan_speed);\n                      id({{ dev.id }}_brt_n).publish_state(dev.brightness);\n                      id({{ dev.id }}_ct_n).publish_state(dev.color_temp);\n                      id({{ dev.id }}_spd_n).publish_state(dev.fan_speed);\n                      if (dev.fan_extra_valid) {\n                          id({{ dev.id }}_fan_reverse).publish_state(dev.fan_reverse);\n                          id({{ dev.id }}_fan_nature).publish_state(dev.fan_nature);\n                          id({{ dev.id }}_display_closed).publish_state(dev.display_closed);\n                      }\n                      if (dev.fan_timer_valid) {\n                          id({{ dev.id }}_fan_timer_minutes).publish_state(dev.fan_timer_minutes);\n                          id({{ dev.id }}_fan_timer_h).publish_state((dev.fan_timer_minutes + 59) / 60);\n                      }\n                  } else if (dev.ever_seen) {\n                      id({{ dev.id }}_light_on).invalidate_state();\n                      id({{ dev.id }}_fan_on).invalidate_state();\n                      id({{ dev.id }}_light_sw).invalidate_state();\n                      id({{ dev.id }}_fan_sw).invalidate_state();\n                      id({{ dev.id }}_brt).invalidate_state();\n                      id({{ dev.id }}_ct).invalidate_state();\n                      id({{ dev.id }}_spd).invalidate_state();\n                      id({{ dev.id }}_brt_n).invalidate_state();\n                      id({{ dev.id }}_ct_n).invalidate_state();\n                      id({{ dev.id }}_spd_n).invalidate_state();\n                      id({{ dev.id }}_fan_reverse).invalidate_state();\n                      id({{ dev.id }}_fan_nature).invalidate_state();\n                      id({{ dev.id }}_display_closed).invalidate_state();\n                      id({{ dev.id }}_fan_timer_minutes).invalidate_state();\n                      id({{ dev.id }}_fan_timer_h).invalidate_state();\n                  }\n              } {% if not loop.last %}else {% endif %}\n              {% endfor %}\n          });\n          // 小米 Mesh 本地引擎: 注入发送函数 + 配置密钥/身份\n          mesh_set_sender([](const std::string &hex) { id(tx).send_mesh_hex(hex); });\n          g_mesh.configure(MESH_NET_KEY, MESH_APP_KEY, MESH_SRC_ADDR, MESH_IV_INDEX, MESH_SEQ_START);\n          ESP_LOGI(\"mesh\", \"local engine ready: midea=%d rooms, xiaomi=%d lights\", DEVICE_COUNT, MESH_LIGHT_COUNT);\n\n# ===================== ESP32 =====================\nesp32:\n  board: esp32dev\n  flash_size: 4MB\n  framework:\n    type: arduino\n    sdkconfig_options:\n      # 强制单核模式，防止双核初始化导致崩溃\n      CONFIG_FREERTOS_UNICORE: y\n    advanced:\n      ignore_efuse_mac_crc: true\n      ignore_efuse_custom_mac: true\n\nlogger:\n  baud_rate: 0\n  level: INFO\n\nwifi:\n  ssid: !secret wifi_ssid\n  password: !secret wifi_password\n  fast_connect: true\n  power_save_mode: none\n  ap:\n    ssid: \"${device_name} Fallback\"\n    password: \"12345678\"\n\ncaptive_portal:\nweb_server:\n  port: 80\nota:\n  - platform: esphome\napi:\n  reboot_timeout: 0s\n  custom_services: true\n  homeassistant_services: true\n  services:\n    # ---- 小米 Mesh 本地控制 (无需 HA 参与) ----\n    - service: mesh_onoff\n      variables: { light_index: int, is_on: bool }\n      then:\n        - lambda: 'mesh_onoff(light_index, is_on);'\n    - service: mesh_brightness\n      variables: { light_index: int, pct: int }\n      then:\n        - lambda: 'mesh_brightness(light_index, (uint8_t) pct);'\n    - service: mesh_color_temp\n      variables: { light_index: int, kelvin: int }\n      then:\n        - lambda: 'mesh_color_temp(light_index, (uint16_t) kelvin);'\n    # ---- 美的控制 (无需 MQTT，直接经 API 调用) ----\n    - service: midea_onoff\n      variables: { room: int, is_on: bool }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(is_on ? g_devices[room].cmd_light_on() : g_devices[room].cmd_light_off());\n    - service: midea_brightness\n      variables: { room: int, pct: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(g_devices[room].cmd_brightness(pct));\n    - service: midea_color_temp\n      variables: { room: int, kelvin: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(g_devices[room].cmd_color_temp(kelvin));\n    - service: midea_fan\n      variables: { room: int, is_on: bool, speed: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(is_on ? midea_fan_on(g_devices[room].mac_str(), speed) : g_devices[room].cmd_fan_off());\n    - service: midea_fan_reverse\n      variables: { room: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(midea_fan_reverse(g_devices[room].mac_str()));\n    - service: midea_fan_nature\n      variables: { room: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(midea_fan_nature(g_devices[room].mac_str()));\n    - service: midea_display_toggle\n      variables: { room: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            ble_queue_add(midea_display_toggle(g_devices[room].mac_str()));\n    - service: midea_fan_timer\n      variables: { room: int, hours: int }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT || hours < 0 || hours > 6) return;\n            ble_queue_add(midea_fan_delay(g_devices[room].mac_str(), hours));\n    - service: midea_light_scene\n      variables: { room: int, scene: string }\n      then:\n        - lambda: |-\n            if (room < 0 || room >= DEVICE_COUNT) return;\n            if (scene == \"bright\") ble_queue_add(midea_light_scene_bright(g_devices[room].mac_str()));\n            else if (scene == \"soft\") ble_queue_add(midea_light_scene_soft(g_devices[room].mac_str()));\n    # ---- 原始 PDU 透传 (兼容旧 HA 集成 esphome_xiaomi_mesh) ----\n    # 集成传入纯 net_pdu，这里补 0x2A AD 头再交给 ble_tx\n    - service: send_mesh_pdu\n      variables:\n        pdu_hex: string\n      then:\n        - lambda: |-\n            const size_t n = pdu_hex.size() / 2;\n            const char *H = \"0123456789abcdef\";\n            const unsigned L = (unsigned)(n + 1);\n            char head[2] = { H[(L >> 4) & 0x0f], H[L & 0x0f] };\n            id(tx).send_mesh_hex(std::string(head, 2) + \"2a\" + pdu_hex);\n    - service: send_raw_hex\n      variables:\n        hex_data: string\n      then:\n        - lambda: 'id(tx).send_mesh_hex(hex_data);'\n\nexternal_components:\n  - source:\n      type: local\n      path: components\n  - source: github://NicoIIT/esphome-ble_adv_proxy\n\nble_tx:\n  id: tx\nesp32_ble:\n  io_capability: none\n  enable_on_boot: true\nbluetooth_proxy:\n  active: true\n  cache_services: true\nble_adv_proxy:\n  use_max_tx_power: true\n\n# ===================== 全局变量 =====================\nglobals:\n  {% for dev in devices %}\n  - id: {{ dev.id }}_current_ct_kelvin\n    type: int\n    restore_value: no\n    initial_value: '4600'\n  {% endfor %}\n  {% if variant_cfg.with_button %}\n  # 有按键版: 当前选中的小米灯索引 + 美的房间索引\n  - id: cur_mesh_light\n    type: int\n    restore_value: no\n    initial_value: '0'\n  - id: cur_room\n    type: int\n    restore_value: no\n    initial_value: '0'\n  # LED 状态机: 反馈颜色 0=灭/1=蓝/2=白/3=蓝白, 反馈截止毫秒, HA在线标志\n  - id: led_fb_color\n    type: int\n    restore_value: no\n    initial_value: '0'\n  - id: led_fb_until\n    type: uint32_t\n    restore_value: no\n    initial_value: '0'\n  - id: led_ha_online\n    type: bool\n    restore_value: no\n    initial_value: 'false'\n  {% endif %}\n\n# ===================== 巴法云 MQTT =====================\nmqtt:\n  id: bemfa\n  broker: bemfa.com\n  port: 9501\n  username: !secret mqtt_username\n  password: !secret mqtt_password\n  client_id: !secret mqtt_client_id\n  keepalive: 30s\n  discovery: false\n  birth_message:\n  will_message:\n  on_connect:\n    - delay: 2s\n    - lambda: 'publish_all_devices();'\n  on_message:\n    {% for dev in devices %}\n    - topic: \"{{ dev.light_topic }}\"\n      then:\n        - lambda: 'handle_light_mqtt({{ loop.index0 }}, x);'\n    - topic: \"{{ dev.fan_topic }}\"\n      then:\n        - lambda: 'handle_fan_mqtt({{ loop.index0 }}, x);'\n    {% endfor %}\n\n# ===================== BLE 扫描 =====================\nesp32_ble_tracker:\n  scan_parameters:\n    interval: 160ms\n    window: 60ms\n    active: false\n  on_ble_advertise:\n    - then:\n        - lambda: |-\n            auto datas = x.get_manufacturer_datas();\n            for (auto &data : datas) parse_ble_advertisement(data.data);\n\n# ===================== 定时任务 =====================\ninterval:\n  - interval: 1s\n    then:\n      - lambda: 'tick_device_presence();'\n  - interval: 60s\n    then:\n      - lambda: 'tick_heartbeat();'\n  {% if variant_cfg.with_button %}\n  # 有按键版 LED 状态机 (100ms tick):\n  #   优先级: 按键反馈闪(800ms) > HA离线白灯慢闪 > 在线常灭\n  #   单击=蓝闪 / 双击=白闪 / 长按=蓝白双闪\n  #   只在灯状态变化时写硬件, 避免高频 API 刷屏\n  - interval: 100ms\n    then:\n      - lambda: |-\n          static uint32_t last_tick = 0;\n          static bool phase = false, last_b = false, last_w = false;\n          const uint32_t now = millis();\n          const bool fb = (now < id(led_fb_until)) && (id(led_fb_color) > 0);\n          const bool online = id(ha_status).state;\n          id(led_ha_online) = online;\n          bool want_b = false, want_w = false;\n          if (fb) {\n            phase = (now / 200) % 2 == 0;          // 反馈: 200ms 翻转, 800ms 内闪 4 次\n            const int c = id(led_fb_color);\n            if (c == 1) want_b = phase;            // 单击 -> 蓝\n            else if (c == 2) want_w = phase;       // 双击 -> 白\n            else if (c == 3) { want_b = phase; want_w = phase; }  // 长按 -> 蓝白双闪\n          } else if (!online) {\n            if (now - last_tick >= 800) { phase = !phase; last_tick = now; }\n            want_w = phase;                        // 离线 -> 白灯 0.8s 慢闪\n          }\n          // 在线且无反馈 -> 双灭 (want_b/want_w 保持 false)\n          if (want_b != last_b) {\n            if (want_b) id(blue_led).turn_on().perform(); else id(blue_led).turn_off().perform();\n            last_b = want_b;\n          }\n          if (want_w != last_w) {\n            if (want_w) id(white_led).turn_on().perform(); else id(white_led).turn_off().perform();\n            last_w = want_w;\n          }\n  {% endif %}\n\n# ===================== 每个房间的实体 =====================\npackages:\n  {% for dev in devices %}\n  room_{{ dev.id }}: !include { file: templates/room.yaml, vars: { room_id: {{ dev.id }}, room_name: \"{{ dev.name }}\", device_index: {{ loop.index0 }} } }\n  {% endfor %}\n\n# ===================== 有按键版: 4 键 + 蓝白 LED =====================\n{% if variant_cfg.with_button %}\noutput:\n  - platform: gpio\n    id: blue_led_out\n    pin: {number: GPIO27, inverted: true}\n  - platform: gpio\n    id: white_led_out\n    pin: {number: GPIO26, inverted: true}\n\nlight:\n  - platform: binary\n    name: \"Blue LED\"\n    id: blue_led\n    output: blue_led_out\n    restore_mode: RESTORE_DEFAULT_OFF\n  - platform: binary\n    name: \"White LED\"\n    id: white_led\n    output: white_led_out\n    restore_mode: RESTORE_DEFAULT_OFF\n\n# LED 逻辑全部由下方 interval 状态机驱动, 不再用阻塞式 while 脚本,\n# 避免\"离线慢闪\"和\"按键反馈闪\"争抢同一个灯。\n# 反馈颜色由按键 lambda 写入 led_fb_color (1=蓝/2=白/3=蓝白) + led_fb_until。\n\nbinary_sensor:\n  # HA 在线检测: 有 API 客户端(HA)连接时为 ON, 否则 OFF。\n  # WiFi 断开时 API 必然断开, HA 关闭时 API 也断开 —— 一个传感器覆盖两种情况。\n  - platform: status\n    id: ha_status\n    name: \"HA Link\"\n\n  # KEY1 GPIO34: 短按=当前小米灯开关 / 双击=下一盏小米灯 / 长按=小米灯全开\n  - platform: gpio\n    id: key1\n    name: \"KEY1\"\n    pin: {number: GPIO34, inverted: true}\n    filters:\n      - delayed_on: 20ms\n      - delayed_off: 20ms\n    on_multi_click:\n      - timing:\n          - ON for at least 8s\n        then:  # 超长按 + KEY4 = 恢复出厂\n          - if:\n              condition:\n                binary_sensor.is_on: key4\n              then:\n                - lambda: |-\n                    for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, false);\n                    App.reboot();\n      - timing:\n          - ON for at least 1.5s\n        then:  # 长按: 所有小米灯全开 (反馈: 蓝白双闪)\n          - lambda: |-\n              for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, true);\n              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at most 0.3s\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 双击: 切到下一盏小米灯 (反馈: 白闪)\n          - lambda: |-\n              id(cur_mesh_light) = (id(cur_mesh_light) + 1) % MESH_LIGHT_COUNT;\n              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 短按: 当前小米灯开关 (反馈: 蓝闪)\n          - lambda: |-\n              static bool st = false; st = !st;\n              mesh_onoff(id(cur_mesh_light), st);\n              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n\n  # KEY2 GPIO35: 短按=当前小米灯亮度+ / 双击=亮度- / 长按=小米灯全关 / 5连击=安全重启\n  - platform: gpio\n    id: key2\n    name: \"KEY2\"\n    pin: {number: GPIO35, inverted: true}\n    filters:\n      - delayed_on: 20ms\n      - delayed_off: 20ms\n    on_multi_click:\n      - timing:\n          - ON for at least 1.5s\n        then:  # 长按: 所有小米灯全关 (反馈: 蓝白双闪)\n          - lambda: |-\n              for (int i = 0; i < MESH_LIGHT_COUNT; i++) mesh_onoff(i, false);\n              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at most 0.3s\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 双击: 亮度减 (反馈: 白闪)\n          - lambda: |-\n              static uint8_t br = 80; br = br > 10 ? br - 10 : 10;\n              mesh_brightness(id(cur_mesh_light), br);\n              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 短按: 亮度加 + 5连击安全重启 (反馈: 蓝闪)\n          - lambda: |-\n              static int tap = 0; static uint8_t br = 50;\n              br = br < 100 ? br + 10 : 100; mesh_brightness(id(cur_mesh_light), br);\n              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n              tap++;\n              if (tap >= 5) { tap = 0; for (int j = 0; j < 8; j++) { id(blue_led).toggle(); delay(150); } App.safe_reboot(); }\n              else { delay(5000); tap = 0; }\n\n  # KEY3 GPIO32: 短按=切下一个美的房间 / 双击=当前房间灯开关 / 长按=当前房间风扇开关\n  - platform: gpio\n    id: key3\n    name: \"KEY3\"\n    pin: {number: GPIO32, inverted: true}\n    filters:\n      - delayed_on: 20ms\n      - delayed_off: 20ms\n    on_multi_click:\n      - timing:\n          - ON for at least 1.5s\n        then:  # 长按: 当前美的房间风扇开关 (反馈: 蓝白双闪)\n          - lambda: |-\n              auto &d = g_devices[id(cur_room)]; d.fan_on = !d.fan_on;\n              if (d.fan_speed < 1) d.fan_speed = 1;\n              ble_queue_add(d.fan_on ? d.cmd_fan_on() : d.cmd_fan_off());\n              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at most 0.3s\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 双击: 当前美的房间灯开关 (反馈: 白闪)\n          - lambda: |-\n              auto &d = g_devices[id(cur_room)]; d.light_on = !d.light_on;\n              if (d.brightness < 1) d.brightness = 50;\n              ble_queue_add(d.light_on ? d.cmd_light_on() : d.cmd_light_off());\n              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 短按: 切下一个美的房间 (反馈: 蓝闪)\n          - lambda: |-\n              id(cur_room) = (id(cur_room) + 1) % DEVICE_COUNT;\n              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n\n  # KEY4 GPIO33: 短按=风扇风速循环 / 双击=色温切换 / 长按=(配合KEY1恢复出厂)\n  - platform: gpio\n    id: key4\n    name: \"KEY4\"\n    pin: {number: GPIO33, inverted: true}\n    filters:\n      - delayed_on: 20ms\n      - delayed_off: 20ms\n    on_multi_click:\n      - timing:\n          - ON for at least 1.5s\n        then:  # 长按: 空 (配合 KEY1 超长按触发恢复出厂) (反馈: 蓝白双闪)\n          - lambda: |-\n              ESP_LOGI(\"key4\", \"hold (with KEY1 = factory reset)\");\n              id(led_fb_color) = 3; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at most 0.3s\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 双击: 当前美的房间色温 2700 <-> 6500 (反馈: 白闪)\n          - lambda: |-\n              auto &d = g_devices[id(cur_room)];\n              d.color_temp = (d.color_temp >= 5000) ? 2700 : 6500;\n              ble_queue_add(d.cmd_color_temp(d.color_temp));\n              id(led_fb_color) = 2; id(led_fb_until) = millis() + 800;\n      - timing:\n          - ON for at most 0.5s\n          - OFF for at least 0.3s\n        then:  # 短按: 当前美的房间风速循环 (反馈: 蓝闪)\n          - lambda: |-\n              auto &d = g_devices[id(cur_room)];\n              d.fan_speed = d.fan_speed >= 6 ? 1 : d.fan_speed + 1;\n              d.fan_on = true;\n              ble_queue_add(d.cmd_fan_on());\n              id(led_fb_color) = 1; id(led_fb_until) = millis() + 800;\n{% endif %}\n\n# ===================== 全局传感器 =====================\nsensor:\n  - platform: uptime\n    name: \"Uptime\"\n    update_interval: 60s\n  - platform: internal_temperature\n    name: \"ESP32 Temp\"\n    unit_of_measurement: \"°C\"\n    accuracy_decimals: 1\n    update_interval: 60s\n  - platform: wifi_signal\n    name: \"WiFi dBm\"\n    id: wifi_signal_db\n    update_interval: 60s\n  - platform: copy\n    source_id: wifi_signal_db\n    name: \"WiFi Pct\"\n    filters:\n      - lambda: return min(max(2*(x+100.0),0.0),100.0);\n    unit_of_measurement: \"%\"\n    accuracy_decimals: 0\n\ntext_sensor:\n  - platform: template\n    name: \"Build Time\"\n    lambda: 'return {\"${build_time}\"};'\n    update_interval: 3600s\n  - platform: version\n    name: \"ESPHome Ver\"\n    hide_timestamp: true\n  - platform: wifi_info\n    ip_address:\n      name: \"ESP IP\"\n    ssid:\n      name: \"ESP SSID\"\n\nbutton:\n  - platform: restart\n    name: \"Restart GW\"\n    icon: mdi:restart\n    entity_category: diagnostic\n"
EMBEDDED_STATIC['templates/room.yaml'] = "# templates/room.yaml\n# 状态仅由真实 BLE 广播回填；控制命令不提前修改状态缓存。\nbinary_sensor:\n  - platform: template\n    name: \"${room_name}灯光状态 ${room_id}_LightOn\"\n    id: ${room_id}_light_on\n    device_class: light\n  - platform: template\n    name: \"${room_name}风扇状态 ${room_id}_FanOn\"\n    id: ${room_id}_fan_on\n    device_class: running\n  - platform: template\n    name: \"${room_name}风扇反转状态 ${room_id}_FanReverse\"\n    id: ${room_id}_fan_reverse\n  - platform: template\n    name: \"${room_name}自然风状态 ${room_id}_FanNature\"\n    id: ${room_id}_fan_nature\n  - platform: template\n    name: \"${room_name}屏显关闭状态 ${room_id}_DisplayClosed\"\n    id: ${room_id}_display_closed\n\nswitch:\n  - platform: template\n    name: \"${room_name}灯光开关 ${room_id}_LightSw\"\n    id: ${room_id}_light_sw\n    icon: mdi:ceiling-light\n    optimistic: false\n    restore_mode: DISABLED\n    turn_on_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_light_on());'\n    turn_off_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_light_off());'\n\n  - platform: template\n    name: \"${room_name}风扇开关 ${room_id}_FanSw\"\n    id: ${room_id}_fan_sw\n    icon: mdi:fan\n    optimistic: false\n    restore_mode: DISABLED\n    turn_on_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_fan_on());'\n    turn_off_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_fan_off());'\n\nnumber:\n  - platform: template\n    name: \"${room_name}亮度设置 ${room_id}_Brightness\"\n    id: ${room_id}_brt_n\n    min_value: 1\n    max_value: 100\n    step: 1\n    unit_of_measurement: \"%\"\n    icon: mdi:brightness-percent\n    set_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_brightness((int)x));'\n    lambda: |-\n      return {};\n    update_interval: never\n\n  - platform: template\n    name: \"${room_name}色温设置 ${room_id}_ColorTemp\"\n    id: ${room_id}_ct_n\n    min_value: 2700\n    max_value: 6500\n    step: 100\n    unit_of_measurement: \"K\"\n    icon: mdi:thermometer\n    set_action:\n      - lambda: 'ble_queue_add(g_devices[${device_index}].cmd_color_temp((int)x));'\n    lambda: |-\n      return {};\n    update_interval: never\n\n  - platform: template\n    name: \"${room_name}风速设置 ${room_id}_FanSpeed\"\n    id: ${room_id}_spd_n\n    min_value: 1\n    max_value: 6\n    step: 1\n    icon: mdi:fan-speed-1\n    set_action:\n      - lambda: 'ble_queue_add(midea_fan_on(g_devices[${device_index}].mac_str(), (int)x));'\n    lambda: |-\n      return {};\n    update_interval: never\n\n  - platform: template\n    name: \"${room_name}风扇定时 ${room_id}_FanTimer\"\n    id: ${room_id}_fan_timer_h\n    min_value: 0\n    max_value: 6\n    step: 1\n    unit_of_measurement: \"h\"\n    icon: mdi:timer-outline\n    set_action:\n      - lambda: 'ble_queue_add(midea_fan_delay(g_devices[${device_index}].mac_str(), (int)x));'\n    lambda: |-\n      return {};\n    update_interval: never\n\nsensor:\n  - platform: template\n    name: \"${room_name}亮度反馈 ${room_id}_Brt\"\n    id: ${room_id}_brt\n    unit_of_measurement: \"%\"\n    accuracy_decimals: 0\n    update_interval: never\n  - platform: template\n    name: \"${room_name}色温反馈 ${room_id}_CT\"\n    id: ${room_id}_ct\n    unit_of_measurement: \"K\"\n    update_interval: never\n  - platform: template\n    name: \"${room_name}风速反馈 ${room_id}_Spd\"\n    id: ${room_id}_spd\n    update_interval: never\n  - platform: template\n    name: \"${room_name}风扇定时剩余分钟 ${room_id}_TimerMinutes\"\n    id: ${room_id}_fan_timer_minutes\n    unit_of_measurement: \"min\"\n    accuracy_decimals: 0\n    update_interval: never\n\nbutton:\n  - platform: template\n    name: \"${room_name}风扇正反转切换 ${room_id}_FanDirectionToggle\"\n    id: ${room_id}_fan_reverse_toggle\n    on_press:\n      - lambda: 'ble_queue_add(midea_fan_reverse(g_devices[${device_index}].mac_str()));'\n  - platform: template\n    name: \"${room_name}自然风切换 ${room_id}_FanNatureToggle\"\n    id: ${room_id}_fan_nature_toggle\n    on_press:\n      - lambda: 'ble_queue_add(midea_fan_nature(g_devices[${device_index}].mac_str()));'\n  - platform: template\n    name: \"${room_name}屏显切换 ${room_id}_DisplayToggle\"\n    id: ${room_id}_display_toggle\n    on_press:\n      - lambda: 'ble_queue_add(midea_display_toggle(g_devices[${device_index}].mac_str()));'\n  - platform: template\n    name: \"${room_name}明亮模式 ${room_id}_BrightScene\"\n    id: ${room_id}_bright_scene\n    on_press:\n      - lambda: 'ble_queue_add(midea_light_scene_bright(g_devices[${device_index}].mac_str()));'\n  - platform: template\n    name: \"${room_name}柔和模式 ${room_id}_SoftScene\"\n    id: ${room_id}_soft_scene\n    on_press:\n      - lambda: 'ble_queue_add(midea_light_scene_soft(g_devices[${device_index}].mac_str()));'\n"

def main():
    import sys
    args = sys.argv[1:]

    with open('devices.yaml', 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    devices = data['devices']
    mesh = data['mesh']
    boards = expand_boards(data)  # ★ 按 board_count 自动展开

    # ---- 信息输出模式 (CI prepare job 用) ----
    # 必须最先处理: 这类模式的 stdout 是给机器解析的纯 JSON / Markdown,
    # 绝不能混入任何诊断信息(如补全静态文件的提示), 否则 matrix.json 会被污染。
    if '--emit-matrix' in args:
        emit_matrix(boards)
        return
    if '--emit-release-body' in args:
        emit_release_body(boards, mesh)
        return

    # 0) 真正生成配置时才补齐静态依赖文件(仓库缺哪个补哪个)。
    #    诊断信息走 stderr, 保证 stdout 只有结构化输出, 便于 CI 解析。
    for rel, lines in EMBEDDED_STATIC.items():
        if ensure_file(rel, lines):
            print(f"  restored missing file: {rel}", file=sys.stderr)

    # 可选参数: 板名. CI matrix 每个 job 传自己的板名, 只生成那块板的文件,
    # 避免多块板的 mesh_devices.h(src_addr 不同) 在同一目录互相覆盖。
    # 'all' 或不传: 本地生成全部板 (注意 mesh_devices.h 会是最后一块的 src_addr)。
    only = args[0] if args and not args[0].startswith('--') else None
    if only == 'all':
        only = None
    targets = [b for b in boards if (only is None or b['name'] == only)]
    if not targets:
        raise SystemExit(f"[ERROR] no board matched '{only}'. available: {[b['name'] for b in boards]}")

    env = Environment(loader=ChoiceLoader([
        FileSystemLoader('.'),
        DictLoader(EMBEDDED_TEMPLATES),
    ]))

    # 1) 美的控制器头文件 (所有板子共用同一份房间表)
    tpl_h = env.get_template('midea_ble_controller.h.j2')
    with open('midea_ble_controller.h', 'w', encoding='utf-8', newline='') as f:
        f.write(tpl_h.render(devices=devices))

    tpl_mesh = env.get_template('mesh_devices.h.j2')
    tpl_main = env.get_template('ble_gateway.yaml.j2')

    for board in targets:
        # 2) 该板的 Mesh 设备表头文件 (注入本板唯一 src_addr)
        with open('mesh_devices.h', 'w', encoding='utf-8', newline='') as f:
            f.write(tpl_mesh.render(mesh=mesh, src_addr=board['src_addr']))

        # 3) 该板的固件配置 (device/variant_cfg 都指向这块板)
        with open(board['output'], 'w', encoding='utf-8', newline='') as f:
            f.write(board_header(board))
            f.write(tpl_main.render(devices=devices, mesh=mesh, device=board,
                                    variants={b['name']: b for b in boards},
                                    variant_key=board['name'], variant_cfg=board))
        print(f"  generated {board['output']}  (name={board['name']}, friendly={board['friendly_name']}, "
              f"src_addr={board['src_addr']}, button={board['with_button']}, role={board.get('role','')})")

    # 4) 本地生成全部板时, 顺手产出固件清单供人工核对
    if only is None:
        write_manifest(boards, devices, mesh)

    print(f"[OK] {len(devices)} rooms, {len(mesh['lights'])} mesh lights, "
          f"{len(boards)} boards total, {len(targets)} generated")

if __name__ == '__main__':
    main()
