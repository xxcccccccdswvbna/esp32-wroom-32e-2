#pragma once
// =============================================================================
//  Xiaomi SIG BLE Mesh 1.0 / 2.0 — 纯本地 PDU 生成器 (ESP32 / mbedTLS)
//  移植自 HA 集成 esphome_xiaomi_mesh/mesh/_mesh_crypto.py
//  生成 0x2A AD Structure: [len][0x2A][net_pdu...]，直接交给 ble_tx 广播
//  无需 Home Assistant、无需 GATT Proxy
// =============================================================================
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include "esphome/core/hal.h"
extern "C" {
#ifdef USE_ESP_IDF
#include "aes/esp_aes.h"
#else
#include "mbedtls/aes.h"
#endif
}

namespace xiaomi_mesh {

// ---------- 基础 AES 原语 ----------
inline void aes_ecb(const uint8_t key[16], const uint8_t in[16], uint8_t out[16]) {
#ifdef USE_ESP_IDF
  esp_aes_context ctx;
  esp_aes_init(&ctx);
  esp_aes_setkey(&ctx, key, 128);
  esp_aes_crypt_ecb(&ctx, ESP_AES_ENCRYPT, in, out);
  esp_aes_free(&ctx);
#else
  mbedtls_aes_context ctx;
  mbedtls_aes_init(&ctx);
  mbedtls_aes_setkey_enc(&ctx, key, 128);
  mbedtls_aes_crypt_ecb(&ctx, MBEDTLS_AES_ENCRYPT, in, out);
  mbedtls_aes_free(&ctx);
#endif
}

// AES-128-CMAC (NIST SP 800-38B) — 自实现，避免 mbedTLS 版本 API 差异
inline void aes_cmac(const uint8_t key[16], const uint8_t *msg, size_t len, uint8_t out[16]) {
  uint8_t L[16] = {0}, K1[16], K2[16], X[16] = {0}, Y[16], last[16] = {0};
  aes_ecb(key, L, L);
  auto dbl = [](const uint8_t in[16], uint8_t o[16]) {
    uint8_t carry = in[0] >> 7;
    for (int i = 0; i < 15; i++) o[i] = (in[i] << 1) | (in[i + 1] >> 7);
    o[15] = in[15] << 1;
    if (carry) o[15] ^= 0x87;
  };
  dbl(L, K1); dbl(K1, K2);

  size_t n = (len + 15) / 16;
  if (n == 0) n = 1;
  bool complete = (len > 0) && (len % 16 == 0);
  const uint8_t *tail_key = complete ? K1 : K2;
  const uint8_t *tail = msg + (n - 1) * 16;
  size_t tail_len = len - (n - 1) * 16;

  for (size_t i = 0; i < n - 1; i++) {
    for (int j = 0; j < 16; j++) Y[j] = X[j] ^ msg[i * 16 + j];
    aes_ecb(key, Y, X);
  }
  if (len == 0) {
    memcpy(last, tail_key, 16);
  } else {
    memcpy(last, tail, tail_len);
    last[tail_len] = 0x80;
    for (int j = 0; j < 16; j++) last[j] ^= tail_key[j];
  }
  for (int j = 0; j < 16; j++) Y[j] = X[j] ^ last[j];
  aes_ecb(key, Y, out);
}

// ---------- SIG Mesh K1/K2/K3/K4 密钥派生 ----------
inline void s1(const char *m, uint8_t out[16]) {
  const uint8_t zero[16] = {0};
  aes_cmac(zero, (const uint8_t *)m, strlen(m), out);
}
inline void k1(const uint8_t n[16], const uint8_t salt[16], const char *p, uint8_t out[16]) {
  uint8_t t[16];
  aes_cmac(salt, n, 16, t);
  aes_cmac(t, (const uint8_t *)p, strlen(p), out);
}
inline void k2(const uint8_t n[16], uint8_t &nid, uint8_t enc[16], uint8_t priv[16]) {
  uint8_t salt[16], t[16], t1[16], in[18];
  s1("smk2", salt);
  aes_cmac(salt, n, 16, t);
  in[0] = 0; in[1] = 1;
  aes_cmac(t, in, 2, t1);
  nid = t1[15] & 0x7F;
  memcpy(in, t1, 16); in[16] = 0; in[17] = 2;
  aes_cmac(t, in, 18, enc);
  memcpy(in, enc, 16); in[16] = 0; in[17] = 3;
  aes_cmac(t, in, 18, priv);
}
inline uint8_t k4(const uint8_t n[16]) {
  uint8_t salt[16], t[16], out[16];
  s1("smk4", salt);
  aes_cmac(salt, n, 16, t);
  aes_cmac(t, (const uint8_t *)"id6\x01", 4, out);
  return out[15] & 0x3F;
}

// ---------- AES-CCM (tag 4/8, nonce 13, AAD 空) ----------
// Self-contained AES-CCM (RFC 3610, nonce 13 / L=2, no AAD) on aes_ecb:
// mbedTLS 4.x removed the public mbedtls/ccm.h used by older ESP-IDF.
inline void aes_ccm_enc(const uint8_t key[16], const uint8_t nonce[13],
                        const uint8_t *plain, size_t len, int tag_len,
                        uint8_t *out) {
  uint8_t b[16] = {0}, x[16], s[16];
  b[0] = (uint8_t)(((tag_len - 2) / 2) << 3 | 1);  // no AAD, M', L'=1
  memcpy(b + 1, nonce, 13);
  b[14] = (uint8_t)(len >> 8); b[15] = (uint8_t)len;
  aes_ecb(key, b, x);  // CBC-MAC over B0 + padded plaintext
  for (size_t off = 0; off < len; off += 16) {
    uint8_t blk[16] = {0};
    size_t n = len - off < 16 ? len - off : 16;
    memcpy(blk, plain + off, n);
    for (int i = 0; i < 16; i++) blk[i] ^= x[i];
    aes_ecb(key, blk, x);
  }
  auto ctr_block = [&](uint16_t counter, uint8_t dst[16]) {
    uint8_t c[16] = {0};
    c[0] = 1;  // L' only
    memcpy(c + 1, nonce, 13);
    c[14] = (uint8_t)(counter >> 8); c[15] = (uint8_t)counter;
    aes_ecb(key, c, dst);
  };
  ctr_block(0, s);  // S0 masks the tag
  for (int i = 0; i < tag_len; i++) out[len + i] = x[i] ^ s[i];
  for (size_t off = 0, ctr = 1; off < len; off += 16, ctr++) {
    ctr_block((uint16_t)ctr, s);
    size_t n = len - off < 16 ? len - off : 16;
    for (size_t i = 0; i < n; i++) out[off + i] = plain[off + i] ^ s[i];
  }
}

// ---------- Access PDU (上层传输) 加密 ----------
// nonce = [0x01/0x02][seq(4B BE, 最高位 ASZMIC)][src 2B BE][dst 2B BE][iv 4B BE]
inline void encrypt_access(const uint8_t key[16], uint32_t seq, uint16_t src,
                           uint16_t dst, uint32_t iv,
                           const uint8_t *access, size_t len,
                           uint8_t *out, int tag_len = 4) {
  uint8_t nonce[13];
  uint32_t seqf = (seq & 0xFFFFFF) | (uint32_t)(tag_len == 8 ? 1 : 0) << 31;
  nonce[0] = 0x01;
  nonce[1] = (seqf >> 24) & 0xFF; nonce[2] = (seqf >> 16) & 0xFF; nonce[3] = (seqf >> 8) & 0xFF;
  nonce[4] = seqf & 0xFF;
  // SIG Mesh 规范: Nonce 中 SRC/DST 为大端 (>BIHHI)
  nonce[5] = src >> 8; nonce[6] = src & 0xFF;
  nonce[7] = dst >> 8; nonce[8] = dst & 0xFF;
  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;
  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;
  aes_ccm_enc(key, nonce, access, len, tag_len, out);
}

// ---------- Network PDU 加密 + 混淆 ----------
// transport_pdu = [AKF/AID(1B)] + enc_access
inline std::vector<uint8_t> encrypt_network(
    uint8_t nid, const uint8_t enc_key[16], const uint8_t priv_key[16],
    uint32_t iv, uint8_t ttl, uint32_t seq, uint16_t src, uint16_t dst,
    const uint8_t *transport, size_t tlen) {
  uint8_t nonce[13];
  uint32_t ctl_ttl = ttl & 0x7F;  // ctl=0
  uint32_t seq_ttl = ((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF);
  nonce[0] = 0x00;
  nonce[1] = (seq_ttl >> 24) & 0xFF; nonce[2] = (seq_ttl >> 16) & 0xFF;
  nonce[3] = (seq_ttl >> 8) & 0xFF; nonce[4] = seq_ttl & 0xFF;
  // SIG Mesh Network Nonce = >BIH2xI : 0x00 | CTL_TTL+SEQ(4B) | SRC(2B BE) | 2B填充 | IV(4B)
  // 注意: Network Nonce 不含 DST (DST 在加密载荷里)
  nonce[5] = src >> 8; nonce[6] = src & 0xFF;
  nonce[7] = 0; nonce[8] = 0;  // 2 字节保留填充
  nonce[9] = (iv >> 24) & 0xFF; nonce[10] = (iv >> 16) & 0xFF;
  nonce[11] = (iv >> 8) & 0xFF; nonce[12] = iv & 0xFF;

  uint8_t plain[32];
  plain[0] = (dst >> 8) & 0xFF; plain[1] = dst & 0xFF;
  memcpy(plain + 2, transport, tlen);
  uint8_t enc[40];
  aes_ccm_enc(enc_key, nonce, plain, tlen + 2, 4, enc);  // 4B MIC

  // 混淆: P = AES_ECB(priv_key, 00*5 | IV(4B BE) | enc[0..6])
  uint8_t in[16] = {0}, p[16];
  in[5] = (iv >> 24) & 0xFF; in[6] = (iv >> 16) & 0xFF;
  in[7] = (iv >> 8) & 0xFF; in[8] = iv & 0xFF;
  memcpy(in + 9, enc, 7);  // enc 至少 11 字节(dst2 + transport>=1 + mic4)
  aes_ecb(priv_key, in, p);

  uint32_t p_hi = ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
  uint16_t p_lo = ((uint16_t)p[4] << 8) | p[5];
  uint32_t hdr = (((uint32_t)ctl_ttl << 24) | (seq & 0xFFFFFF)) ^ p_hi;

  std::vector<uint8_t> out;
  out.push_back(((iv & 1) << 7) | (nid & 0x7F));
  out.push_back((hdr >> 24) & 0xFF);
  out.push_back((hdr >> 16) & 0xFF);
  out.push_back((hdr >> 8) & 0xFF);
  out.push_back(hdr & 0xFF);
  out.push_back((src ^ p_lo) >> 8);
  out.push_back((src ^ p_lo) & 0xFF);
  size_t enc_len = tlen + 2 + 4;
  out.insert(out.end(), enc, enc + enc_len);
  return out;
}

// ---------- 引擎 ----------
class MeshTX {
 public:
  uint8_t net_key[16], app_key[16], nid, aid, enc_key[16], priv_key[16];
  uint32_t iv = 0;
  uint32_t seq = 1;
  uint16_t src = 0x0001;
  uint8_t ttl = 7;
  uint8_t tid = 1;
  bool ready = false;

  bool configure(const char *net_hex, const char *app_hex, uint16_t unicast = 1,
                 uint32_t iv_index = 0, uint32_t start_seq = 1) {
    auto hx = [](const char *s, uint8_t *o) -> bool {
      if (strlen(s) != 32) return false;
      for (int i = 0; i < 16; i++) {
        auto nib = [](char c) -> int {
          if (c >= '0' && c <= '9') return c - '0';
          if (c >= 'a' && c <= 'f') return c - 'a' + 10;
          if (c >= 'A' && c <= 'F') return c - 'A' + 10;
          return -1;
        };
        int a = nib(s[i * 2]), b = nib(s[i * 2 + 1]);
        if (a < 0 || b < 0) return false;
        o[i] = (a << 4) | b;
      }
      return true;
    };
    if (!hx(net_hex, net_key) || !hx(app_hex, app_key)) return false;
    k2(net_key, nid, enc_key, priv_key);
    aid = k4(app_key);
    iv = iv_index;
    src = unicast;
    seq = start_seq ? start_seq : 1;
    ready = true;
    return true;
  }

  uint32_t next_seq() { return seq & 0xFFFFFF; }
  uint8_t next_tid() { uint8_t v = tid++; return v ? v : (tid = 1); }

  // 构建 AD structure: [len=1+N][0x2A][...]，返回 hex 字符串
  std::string ad(uint16_t dst, const uint8_t *access, size_t alen) {
    if (!ready || alen == 0) return "";
    uint32_t s = next_seq();
    uint8_t enc[64];
    encrypt_access(app_key, s, src, dst, iv, access, alen, enc, 4);
    uint8_t transport[64];
    transport[0] = 0x40 | (aid & 0x3F);  // AKF=1, AID
    memcpy(transport + 1, enc, alen + 4);
    seq++;
    auto pdu = encrypt_network(nid, enc_key, priv_key, iv, ttl, s, src, dst,
                               transport, alen + 5);
    static const char *H = "0123456789abcdef";
    char head[3];
    snprintf(head, sizeof(head), "%02x", (unsigned)(pdu.size() + 1));
    std::string out(head);
    out += "2a";
    for (auto b : pdu) { out += H[b >> 4]; out += H[b & 0x0F]; }
    return out;
  }

  // ---- 高层命令 ----
  // SIG Generic OnOff Set Unack: 82 03 [onoff] [tid]
  std::string onoff(uint16_t dst, bool on) {
    uint8_t a[4] = {0x82, 0x03, (uint8_t)(on ? 1 : 0), next_tid()};
    return ad(dst, a, 4);
  }
  // SIG Light Lightness Set Unack: 82 4D [lightness LE] [tid]
  std::string lightness(uint16_t dst, uint8_t pct) {
    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);
    uint8_t a[5] = {0x82, 0x4D, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8), next_tid()};
    return ad(dst, a, 5);
  }
  // SIG Light CTL Temperature Set Unack: 82 65 [temp LE] [delta LE] [tid]
  std::string color_temp(uint16_t dst, uint16_t kelvin) {
    uint8_t a[7] = {0x82, 0x65, (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, 0, next_tid()};
    return ad(dst, a, 7);
  }
  // SIG Light CTL Set Unack: 82 5F [lightness LE][temp LE][delta][tid]
  std::string ctl(uint16_t dst, uint8_t pct, uint16_t kelvin) {
    uint16_t l = pct == 0 ? 0 : (uint16_t)((uint32_t)pct * 65535 / 100);
    uint8_t a[8] = {0x82, 0x5F, (uint8_t)(l & 0xFF), (uint8_t)(l >> 8),
                    (uint8_t)(kelvin & 0xFF), (uint8_t)(kelvin >> 8), 0, next_tid()};
    return ad(dst, a, 8);
  }
  // Xiaomi MIoT set_property unack: C4 8F 03 [siid][piid][value4][tid][type]
  std::string miot_set(uint16_t dst, uint8_t siid, uint8_t piid,
                       uint32_t value, uint8_t type = 0) {
    uint8_t a[12] = {0xC4, 0x8F, 0x03, siid, piid,
                     (uint8_t)(value & 0xFF), (uint8_t)((value >> 8) & 0xFF),
                     (uint8_t)((value >> 16) & 0xFF), (uint8_t)((value >> 24) & 0xFF),
                     next_tid(), type, 0};
    return ad(dst, a, 11);
  }
};

}  // namespace xiaomi_mesh
