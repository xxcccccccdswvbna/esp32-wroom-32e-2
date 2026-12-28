#!/usr/bin/env python3
"""devices.yaml -> unified_devices.h（refactor/unified-gateway）。

增减风扇灯个数 = 增删 devices.yaml 的 devices 条目；增减小小米灯 =
增删 mesh.lights 条目。不改任何代码。注册表容量按实际设备数生成，
不预留空槽，ESP32 RAM 只花在真实设备上。
用法: python3 scripts/gen_unified_registry.py [devices.yaml] [unified_devices.h]
"""
import sys
import yaml

MODELS = {
    "fan_light_v1": ("kMideaBle", "kCapLight|kCapBrightness|kCapColorTemp|kCapFan|"
                     "kCapFanReverse|kCapNatureWind|kCapTimer|kCapScene"),
    "fan_light_v3": ("kMideaBle", "kCapLight|kCapBrightness|kCapColorTemp|kCapFan|"
                     "kCapFanReverse|kCapNatureWind|kCapEcoWind|kCapTimer|kCapScene"),
    "mesh_light": ("kXiaomiMesh", "kCapLight|kCapBrightness|kCapColorTemp"),
}


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "devices.yaml"
    dst = sys.argv[2] if len(sys.argv) > 2 else "unified_devices.h"
    data = yaml.safe_load(open(src, encoding="utf-8"))
    fans = data.get("devices") or []
    lights = (data.get("mesh") or {}).get("lights") or []

    ids, topics, addrs, macs = set(), set(), set(), set()
    rows = []
    for d in fans:
        model = d.get("model", "fan_light_v1")
        if model not in MODELS or MODELS[model][0] != "kMideaBle":
            raise SystemExit(f"[ERROR] 美的设备 {d.get('id')} 型号不支持: {model}")
        for key in ("id", "name", "light_topic", "fan_topic"):
            if not d.get(key):
                raise SystemExit(f"[ERROR] 美的设备缺少 {key}: {d}")
        if d["id"] in ids:
            raise SystemExit(f"[ERROR] 设备 id 重复: {d['id']}")
        ids.add(d["id"])
        for t in (d["light_topic"], d["fan_topic"]):
            if t in topics:
                raise SystemExit(f"[ERROR] 巴法云 topic 重复: {t}")
            topics.add(t)
        mac = str(d.get("mac") or "").replace(":", "").replace("-", "")
        addr = 0
        if mac:
            if len(mac) != 12 or any(c not in "0123456789abcdefABCDEF" for c in mac):
                raise SystemExit(f"[ERROR] 美的设备 {d['id']} mac 格式错误")
            if mac.upper() in macs:
                raise SystemExit(f"[ERROR] 美的设备 mac 重复: {d['id']}")
            macs.add(mac.upper())
            addr = int(mac, 16)
        rows.append((f"midea_{d['id']}", d["name"], d.get("room", d["id"]), model, addr))
    for i, l in enumerate(lights):
        addr = int(l["addr"])
        if addr in addrs:
            raise SystemExit(f"[ERROR] 小米 Mesh 地址重复: {addr}")
        addrs.add(addr)
        rows.append((f"xiaomi_{addr}", l.get("name", f"灯-{addr}"), "", "mesh_light", addr))

    used = sorted({r[3] for r in rows})
    out = ["#pragma once",
           "// 由 scripts/gen_unified_registry.py 从 devices.yaml 生成，请勿手改。",
           "// 增减风扇/小米灯只改 devices.yaml 条目，重新生成即可。",
           '#include "unified_gateway.h"', '#include <functional>', "",
           "namespace unified_gateway {", ""]
    for m in used:
        if m.startswith("fan_light"):
            out.append(f"inline constexpr const Model &kModel_{m} = midea_models::k{''.join(w.capitalize() for w in m.split('_'))};")
        else:
            proto, caps = MODELS[m]
            out.append(f'inline constexpr Model kModel_{m}{{"{m}", Protocol::{proto}, {caps}}};')
    out += ["", f"inline constexpr size_t kMideaCount = {len(fans)};",
            f"inline constexpr size_t kMeshCount = {len(lights)};",
            f"inline constexpr size_t kDeviceCount = {len(rows)};",
            f"inline Registry<{max(len(rows),1)}> &registry() {{",
            "  static Registry<kDeviceCount> reg;",
            "  static bool init = [] {", "    bool ok = true;"]
    for rid, name, room, model, addr in rows:
        out.append(f'    ok &= reg.add({{"{rid}", "{name}", "{room}", &kModel_{model}, {addr}ULL}});')
    out += ["    return ok;", "  }();", "  (void)init;", "  return reg;", "}", "",
            "inline Dispatcher<16> &dispatcher() {",
            "  static Dispatcher<16> disp;",
            "  return disp;",
            "}",
            "",
            "// All entry points (HA API / local Web / Bemfa / keys) funnel here:",
            "// capability + desired-state validation, priority queue, then the",
            "// existing protocol action runs unchanged.",
            "inline bool run_command(const char *id, CommandKind kind, int32_t value,",
            "                        Source source, const std::function<bool()> &action) {",
            "  Command cmd{id, kind, value, source, default_priority(kind)};",
            "  if (!submit_validated(registry(), dispatcher(), cmd)) return false;",
            "  dispatcher().set_handler(",
            "      [](const Command &, void *ctx) {",
            "        return (*static_cast<std::function<bool()> *>(ctx))();",
            "      },",
            "      const_cast<std::function<bool()> *>(&action));",
            "  return dispatcher().dispatch_one();",
            "}",
            "inline bool run_midea(int idx, CommandKind kind, int32_t value, Source source,",
            "                      const std::function<bool()> &action) {",
            "  if (idx < 0 || (size_t)idx >= kMideaCount) return false;",
            "  return run_command(registry().at(idx)->id, kind, value, source, action);",
            "}",
            "inline bool run_mesh(int idx, CommandKind kind, int32_t value, Source source,",
            "                     const std::function<bool()> &action) {",
            "  if (idx < 0 || (size_t)idx >= kMeshCount) return false;",
            "  return run_command(registry().at(kMideaCount + idx)->id, kind, value, source, action);",
            "}",
            "// Real BLE feedback only: reported state + availability.",
            "inline void report_midea(int idx, const DeviceState &state, uint32_t now_ms) {",
            "  if (idx < 0 || (size_t)idx >= kMideaCount) return;",
            "  registry().report(registry().at(idx)->id, state, now_ms);",
            "}",
            "inline void tick_availability(uint32_t now_ms) {",
            "  registry().tick_availability(now_ms);",
            "}",
            "",
            "}  // namespace unified_gateway", ""]
    open(dst, "w", encoding="utf-8", newline="\n").write("\n".join(out))
    print(f"[OK] {len(fans)} 台美的风扇灯 + {len(lights)} 台小米 Mesh 灯 -> {dst}")


if __name__ == "__main__":
    main()
