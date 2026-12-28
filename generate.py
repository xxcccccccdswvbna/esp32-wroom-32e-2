#!/usr/bin/env python3
"""
从 devices.yaml 生成两套固件配置 + 头文件，并补齐所有编译必需的静态文件。
用法: python generate.py

生成:
  ble_gateway.yaml / ble_gateway_button.yaml   两套固件配置
  midea_ble_controller.h / mesh_devices.h       按 devices.yaml 展开的头文件

自动补齐(仅当仓库里缺失时, 用内置副本创建, 不覆盖已有文件):
  xiaomi_mesh.h

关键 Jinja2 模板与静态组件必须存在于仓库；缺失时明确失败，不再静默使用过期内嵌副本。
=> 完整编译需要仓库中包含所有 .j2 模板、静态组件、devices.yaml 和 secrets.yaml。
"""
import os
import yaml
from jinja2 import Environment, FileSystemLoader

# ============ EMBEDDED_STATIC ============
# 仅 xiaomi_mesh.h 是唯一没有独立仓库副本的内嵌实现；其余文件一律以仓库文件为准。
EMBEDDED_STATIC = {
    'xiaomi_mesh.h': '#pragma once\n// =============================================================================\n//  Xiaomi SIG BLE Mesh 1.0 / 2.0 — 纯本地 PDU 生成器 (ESP32 / mbedTLS)\n//  移植自 HA 集成 esphome_xiaomi_mesh/mesh/_mesh_crypto.py\n//  生成 0x2A AD Structure: [len][0x2A][net_pdu...]，直接交给 ble_tx 广播\n//  无需 Home Assistant、无需 GATT Proxy\n// =============================================================================\n#include <cstdint>\n#include <cstring>\n#include <string>\n#include <vector>\n#include "esphome/core/hal.h"\nextern "C" {\n#ifdef USE_ESP_IDF\n#include "aes/esp_aes.h"\n#else\n#include "mbedtls/aes.h"\n#endif\n#include "mbedtls/ccm.h"\n}\n\nnamespace xiaomi_mesh {\n\n// ---------- 基础 AES 原语 ----------\ninline void aes_ecb(const uint8_t key[16], const uint8_t in[16], uint8_t out[16]) {\n#ifdef USE_ESP_IDF\n  esp_aes_context ctx;\n  esp_aes_init(&ctx);\n  esp_aes_setkey(&ctx, key, 128);\n  esp_aes_crypt_ecb(&ctx, ESP_AES_ENCRYPT, in, out);\n  esp_aes_free(&ctx);\n#else\n  mbedtls_aes_context ctx;\n  mbedtls_aes_init(&ctx);\n  mbedtls_aes_setkey_enc(&ctx, key, 128);\n  mbedtls_aes_crypt_ecb(&ctx, MBEDTLS_AES_ENCRYPT, in, out);\n  mbedtls_aes_free(&ctx);\n#endif\n}\n\n// AES-128-CMAC (NIST SP 800-38B) — 自实现，避免 mbedTLS 版本 API 差异\ninline void aes_cmac(const uint8_t key[16], const uint8_t *msg, size_t len, uint8_t out[16]) {\n  uint8_t L[16] = {0}, K1[16], K2[16], X[16] = {0}, Y[16], last[16] = {0};\n  aes_ecb(key, L, L);\n  auto dbl = [](const uint8_t in[16], uint8_t o[16]) {\n    uint8_t carry = in[0] >> 7;\n    for (int i = 0; i < 15; i++) o[i] = (in[i] << 1) | (in[i + 1] >> 7);\n    o[15] = in[15] << 1;\n    if (carry) o[15] ^= 0x87;\n  };\n  dbl(L, K1); dbl(K1, K2);\n\n  size_t n = (len + 15) / 16;\n  if (n == 0) n = 1;\n  bool complete = (len > 0) && (len % 16 == 0);\n  const uint8_t *tail_key = complete ? K1 : K2;\n  const uint8_t *tail = msg + (n - 1) * 16;\n  size_t tail_len = len - (n - 1) * 16;\n\n  for (size_t i = 0; i < n - 1; i++) {\n    for (int j = 0; j < 16; j++) Y[j] = X[j] ^ msg[i * 16 + j];\n    aes_ecb(key, Y, X);\n  }\n  if (len == 0) {\n    memcpy(last, tail_key, 16);\n  } else {\n    memcpy(last, tail, tail_len);\n    last[tail_len] = 0x80;\n    for (int j = 0; j < 16; j++) last[j] ^= tail_key[j];\n  }\n  for (int j = 0; j < 16; j++) Y[j] = X[j] ^ last[j];\n  aes_ecb(key, Y, out);\n}\n\n// ---------- SIG Mesh K1/K2/K3/K4 密钥派生 ----------\ninline void s1(const char *m, uint8_t out[16]) {\n  const uint8_t zero[16] = {0};\n  aes_cmac(zero, (const uint8_t *)m, strlen(m), out);\n}\ninline void k1(const uint8_t n[16], const uint8_t salt[16], const char *p, uint8_t out[16]) {\n  uint8_t t[16];\n  aes_cmac(salt, n, 16, t);\n  aes_cmac(t, (const uint8_t *)p, strlen(p), out);\n}\ninline void k2(const uint8_t n[16], uint8_t &nid, uint8_t enc[16], uint8_t priv[16]) {\n  uint8_t salt[16], t[16], t1[16], in[18];\n  s1("smk2", salt);\n  aes_cmac(salt, n, 16, t);\n  in[0] = 0; in[1] = 1;\n  aes_cmac(t, in, 2, t1);\n  nid = t1[15] & 0x7F;\n  memcpy(in, t1, 16); in[16] = 0; in[17] = 2;\n  aes_cmac(t, in, 18, enc);\n  memcpy(in, enc, 16); in[16] = 0; in[17] = 3;\n  aes_cmac(t, in, 18, priv);\n}\ninline uint8_t k4(const uint8_t n[16]) {\n  uint8_t salt[16], t[16], out[16];\n  s1("smk4", salt);\n  aes_cmac(salt, n, 16, t);\n  aes_cmac(t, (const uint8_t *)"id6\\x01", 4, out);\n  return out[15] & 0x3F;\n}\n\n// ---------- AES-CCM (tag 4/8, nonce 13, AAD 空) ----------\ninline void aes_ccm_enc(const uint8_t key[16], const uint8_t nonce[13],\n                        const uint8_t *plain, size_t len, int tag_len,\n                        uint8_t *out) {\n  mbedtls_ccm_context ctx;\n  mbedtls_ccm_init(&ctx);\n  mbedtls_ccm_setkey(&ctx, MBEDTLS_CIPHER_ID_AES, key, 128);\n  mbedtls_ccm_encrypt_and_tag(&ctx, len, nonce, 13, NULL, 0,\n                              plain, out, out + len, tag_len);\n  mbedtls_ccm_free(&ctx);\n}\n\n// ---------- Access PDU (上层传输) 加密 ----------\n// nonce = [0x01/0x02][seq(4B BE, 最高位 ASZMIC)][src 2B BE][dst 2B BE][iv 4B BE]\ninline void encrypt_access(const uint8_t key[16], uint32_t seq, uint16_t src,\n                           uint16_t dst, uint32_t iv,\n                           const uint8_t *access, size_t len,\n                           uint8_t *out, int tag_len = 4) {\n  uint8_t nonce[13];\n  uint32_t seqf = (seq & 0xFFFFFF) | (uint32_t)(tag_len == 8 ? 1 : 0) << 31;\n  nonce[0] = 0x01;\n  nonce[1] = (seqf >> 24) & 0xFF; nonce[2] = (seqf >> 16) & 0xFF; nonce[3] = (seqf >> 8) & 0xFF;\n  nonce[4] = seqf & 0xFF;\n  // SIG Mesh 规范: Nonce 中 SRC/DST 为大端 (>BIHHI)\n  nonce[5] = src >> 8; nonce[6] = src & 0xFF;\n  nonce[7] = dst >> 8; nonce[8] = dst & 0xFF;\n  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;\n  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;\n  aes_ccm_enc(key, nonce, access, len, tag_len, out);\n}\n\n// ---------- Network PDU 加密 + 混淆 ----------\n// transport_pdu = [AKF/AID(1B)] + enc_access\ninline std::vector<uint8_t> encrypt_network(\n    uint8_t nid, const uint8_t enc_key[16], const uint8_t priv_key[16],\n    uint32_t iv, uint8_t ttl, uint32_t seq, uint16_t src, uint16_t dst,\n    const uint8_t *transport, size_t tlen) {\n  uint8_t nonce[13];\n  uint32_t ctl_ttl = ttl & 0x7F;  // ctl=0\n  uint32_t seq_ttl = ((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF);\n  nonce[0] = 0x00;\n  nonce[1] = (seq_ttl >> 24) & 0xFF; nonce[2] = (seq_ttl >> 16) & 0xFF;\n  nonce[3] = (seq_ttl >> 8) & 0xFF; nonce[4] = seq_ttl & 0xFF;\n  // SIG Mesh Network Nonce = >BIH2xI : 0x00 | CTL_TTL+SEQ(4B) | SRC(2B BE) | 2B填充 | IV(4B)\n  // 注意: Network Nonce 不含 DST (DST 在加密载荷里)\n  nonce[5] = src >> 8; nonce[6] = src & 0xFF;\n  nonce[7] = 0; nonce[8] = 0;  // 2 字节保留填充\n  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;\n  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;\n\n  uint8_t plain[32];\n  plain[0] = (dst >> 8) & 0xFF; plain[1] = dst & 0xFF;\n  memcpy(plain + 2, transport, tlen);\n  uint8_t enc[40];\n  aes_ccm_enc(enc_key, nonce, plain, tlen + 2, 4, enc);  // 4B MIC\n\n  // 混淆: P = AES_ECB(priv_key, 00*5 | IV(4B BE) | enc[0..6])\n  uint8_t in[16] = {0}, p[16];\n  in[5] = (iv >> 24) & 0xFF; in[6] = (iv >> 16) & 0xFF;\n  in[7] = (iv >> 8) & 0xFF; in[8] = iv & 0xFF;\n  memcpy(in + 9, enc, 7);  // enc 至少 11 字节(dst2 + transport>=1 + mic4)\n  aes_ecb(priv_key, in, p);\n\n  uint32_t p_hi = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];\n  uint16_t p_lo = ((uint16_t)p[4] << 8) | p[5];\n  uint32_t hdr = (((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF)) ^ p_hi;\n\n  std::vector<uint8_t> out;\n  out.push_back(((iv & 1) << 7) | (nid & 0x7F));\n  out.push_back((hdr >> 24) & 0xFF);\n  out.push_back((hdr >> 16) & 0xFF);\n  out.push_back((hdr >> 8) & 0xFF);\n  out.push_back(hdr & 0xFF);\n  out.push_back((src ^ p_lo) >> 8);\n  out.push_back((src ^ p_lo) & 0xFF);\n  size_t enc_len = tlen + 2 + 4;\n  out.insert(out.end(), enc, enc + enc_len);\n  return out;\n}\n\n// ---------- 引擎 ----------\nclass MeshTX {\n public:\n  uint8_t net_key[16], app_key[16], nid, aid, enc_key[16], priv_key[16];\n  uint32_t iv = 0;\n  uint32_t seq = 1;\n  uint16_t src = 0x0001;\n  uint8_t ttl = 7;\n  uint8_t tid = 1;\n  bool ready = false;\n\n  bool configure(const char *net_hex, const char *app_hex, uint16_t unicast = 1,\n                 uint32_t iv_index = 0, uint32_t start_seq = 1) {\n    auto hx = [](const char *s, uint8_t *o) -> bool {\n      if (strlen(s) != 32) return false;\n      for (int i = 0; i < 16; i++) {\n        auto nib = [](char c) -> int {\n          if (c >= \'0\' && c <= \'9\') return c - \'0\';\n          if (c >= \'a\' && c <= \'f\') return c - \'a\' + 10;\n          if (c >= \'A\' && c <= \'F\') return c - \'A\' + 10;\n          return -1;\n        };\n        int a = nib(s[i * 2]), b = nib(s[i * 2 + 1]);\n        if (a < 0 || b < 0) return false;\n        o[i] = (a << 4) | b;\n      }\n      return true;\n    };\n    if (!hx(net_hex, net_key) || !hx(app_hex, app_key)) return false;\n    k2(net_key, nid, enc_key, priv_key);\n    aid = k4(app_key);\n    iv = iv_index;\n    src = unicast;\n    seq = start_seq ? start_seq : 1;\n    ready = true;\n    return true;\n  }\n\n  uint32_t next_seq() { return seq & 0xFFFFFF; }\n  uint8_t next_tid() { uint8_t v = tid++; return v ? v : (tid = 1); }\n\n  // 构建 AD structure: [len=1+N][0x2A][...]，返回 hex 字符串\n  std::string ad(uint16_t dst, const uint8_t *access, size_t alen) {\n    if (!ready || alen == 0) return "";\n    uint32_t s = next_seq();\n    uint8_t enc[64];\n    encrypt_access(app_key, s, src, dst, iv, access, alen, enc, 4);\n    uint8_t transport[64];\n    transport[0] = 0x40 | (aid & 0x3F);  // AKF=1, AID\n    memcpy(transport + 1, enc, alen + 4);\n    seq++;\n    auto pdu = encrypt_network(nid, enc_key, priv_key, iv, ttl, s, src, dst,\n                               transport, alen + 5);\n    static const char *H = "0123456789abcdef";\n    char head[3];\n    snprintf(head, sizeof(head), "%02x", (unsigned)(pdu.size() + 1));\n    std::string out(head);\n    out += "2a";\n    for (auto b : pdu) { out += H[b >> 4]; out += H[b & 0x0F]; }\n    return out;\n  }\n\n  // ---- 高层命令 ----\n  // SIG Generic OnOff Set Unack: 82 03 [onoff] [tid]\n  std::string onoff(uint16_t dst, bool on) {\n    uint8_t a[4] = {0x82, 0x03, (uint8_t)(on ? 1 : 0), next_tid()};\n    return ad(dst, a, 4);\n  }\n  // SIG Light Lightness Set Unack: 82 4D [lightness LE] [tid]\n  std::string lightness(uint16_t dst, uint8_t pct) {\n    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);\n    uint8_t a[5] = {0x82, 0x4D, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8), next_tid()};\n    return ad(dst, a, 5);\n  }\n  // SIG Light CTL Temperature Set Unack: 82 65 [temp LE] [delta LE] [tid]\n  std::string color_temp(uint16_t dst, uint16_t kelvin) {\n    uint8_t a[7] = {0x82, 0x65, (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, 0, next_tid()};\n    return ad(dst, a, 7);\n  }\n  // SIG Light CTL Set Unack: 82 5F [lightness LE][temp LE][delta][tid]\n  std::string ctl(uint16_t dst, uint8_t pct, uint16_t kelvin) {\n    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);\n    uint8_t a[8] = {0x82, 0x5F, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8),\n                    (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, next_tid()};\n    return ad(dst, a, 8);\n  }\n  // Xiaomi MIoT set_property unack: C4 8F 03 [siid][piid][value4][tid][type]\n  std::string miot_set(uint16_t dst, uint8_t siid, uint8_t piid,\n                       uint32_t value, uint8_t type = 0) {\n    uint8_t a[12] = {0xC4, 0x8F, 0x03, siid, piid,\n                     (uint8_t)(value & 0xFF), (uint8_t)((value >> 8) & 0xFF),\n                     (uint8_t)((value >> 16) & 0xFF), (uint8_t)((value >> 24) & 0xFF),\n                     next_tid(), type, 0};\n    return ad(dst, a, 11);\n  }\n};\n\n}  // namespace xiaomi_mesh\n',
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
        '### 本次固件优化',
        '',
        '- **GAP 事件驱动发送**：通过 ESPHome 官方 `register_gap_event_handler` 订阅 ADV DATA/START/STOP 完成事件推进状态机，取代固定等待；保留超时兜底，不覆盖 ESPHome 自己的 GAP 回调，`bluetooth_proxy` 与扫描完全保留。',
        '- **统一广告所有权**：移除与 `ble_tx` 争用同一 GAP 广告状态机的 `ble_adv_proxy` 外部组件；最大发射功率由 `ble_tx` 直接设置（两路默认均为最大 P9）。',
        '- **按来源调节发射**：新增 `ble_tx_power` / `ble_tx_mesh_duration` 服务，可分别调整小米 Mesh 与美的 HomLux 的广播功率和 Mesh 广播时长；美的帧时长保持不变。',
        '- **BLE 双队列公平调度**：小米 Mesh 与美的 HomLux 分队列发送；Mesh 等待时限制连续 Midea 任务数量，降低单一来源长期占用发送机会的风险。',
        '- **发送队列保护**：统一队列容量上限（含正在执行的任务），记录队列丢弃、发送数量、排队等待、任务耗时、高水位和 GAP 超时次数。',
        '- **扫描占空比优化**：`esp32_ble_tracker` 由 160ms/60ms 调整为 120ms/75ms（62.5%），保持被动扫描，提升 Mesh / 美的广播接收率。',
        '- **美的命令原子发送**：控制帧与 END 帧作为同一发送任务，避免 Mesh 帧插入两帧之间。',
        '- **状态同步修正**：首次有效 BLE 广播也同步 HA；设备超过 60 秒未收到广播后将支持失效的 HA 二进制状态置为未知。',
        '- **巴法云同步保护**：保留缓存状态、200ms 发布节流和 60 秒心跳；设备离线不再取消待发布状态，避免 HA 离线判断影响巴法云同步。',
        '- **HomLux 功能范围**：保留已核实的风扇正反转、自然风和定时功能，并保持原有亮度/色温命令顺序。',
        '- **构建发布流程**：按设备清单动态生成多板构建矩阵，检查固件非空后再上传并统一发布。',
        '',
        '> 验证状态：双板编译通过并已实机 OTA；HA 实测色温 2700~6500K 稳定不跳回、灯场景（明亮/柔和）、风扇开关/档位/方向/自然风预设、'
        '小米 Mesh 与美的 6 轮并发控制均通过，HA 日志无 `gap event timeout` / `queue full` / `ADV TX failed` 告警。'
        '未做长时间高负载连续压测，因此不宣称具体吞吐或长期稳定性数值。',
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

    # 生成模式完整预检：关键模板/源码必须来自仓库真实文件。
    # 注意 xiaomi_mesh.h 是唯一内嵌实现，保留自动补齐，不列入必需文件。
    required_files = (
        'devices.yaml',
        'secrets.yaml',
        'midea_ble_controller.h.j2',
        'mesh_devices.h.j2',
        'ble_gateway.yaml.j2',
        'templates/room.yaml',
        'components/ble_tx/__init__.py',
        'components/ble_tx/ble_tx.cpp',
        'components/ble_tx/ble_tx.h',
        'components/unified_gateway/unified_gateway.h',
        'scripts/gen_unified_registry.py',
    )
    missing_files = [p for p in required_files if not os.path.isfile(p)]
    if missing_files:
        raise SystemExit(
            '[ERROR] 缺少固件生成必需文件，已停止生成；不会使用过期内嵌副本: '
            + ', '.join(missing_files)
        )

    # 仅 xiaomi_mesh.h 无独立仓库副本，缺失时按内嵌实现自动补齐。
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

    env = Environment(loader=FileSystemLoader('.'))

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

    # 3.5) 统一核心头文件拷贝到根目录 (ESPHome includes 按文件名引用)
    import shutil
    shutil.copyfile('components/unified_gateway/unified_gateway.h',
                    'unified_gateway.h')

    # 3.6) 统一设备注册表 (refactor): 增减风扇/小米灯只改 devices.yaml 条目
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'gen_unified_registry', 'scripts/gen_unified_registry.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    argv_backup = sys.argv
    sys.argv = ['gen_unified_registry.py', 'devices.yaml', 'unified_devices.h']
    try:
        mod.main()
    finally:
        sys.argv = argv_backup

    # 4) 本地生成全部板时, 顺手产出固件清单供人工核对
    if only is None:
        write_manifest(boards, devices, mesh)

    print(f"[OK] {len(devices)} rooms, {len(mesh['lights'])} mesh lights, "
          f"{len(boards)} boards total, {len(targets)} generated")

if __name__ == '__main__':
    main()
