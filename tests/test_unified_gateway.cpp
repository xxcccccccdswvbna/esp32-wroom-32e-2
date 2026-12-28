// Host test: g++ -std=c++17 -I components/unified_gateway tests/test_unified_gateway.cpp -o /tmp/t && /tmp/t
#include <cassert>
#include <cstdio>
#include "unified_gateway.h"

using namespace unified_gateway;

int main() {
  static const Model kFanV1{"fan_light_v1", Protocol::kMideaBle,
                            kCapLight|kCapBrightness|kCapColorTemp|kCapFan|kCapFanReverse|kCapNatureWind|kCapTimer|kCapScene};
  static const Model kMeshLight{"mesh_light", Protocol::kXiaomiMesh,
                                kCapLight|kCapBrightness|kCapColorTemp};
  Registry<4> reg;
  assert(reg.add({"midea_bedroom_01", "主卧风扇灯", "bedroom", &kFanV1, 0xAABBCCDDEEFFULL}));
  assert(reg.add({"midea_living_01", "客厅风扇灯", "living_room", &kFanV1, 0x112233445566ULL}));
  assert(reg.add({"xiaomi_dining_01", "餐厅灯", "dining_room", &kMeshLight, 25}));
  assert(!reg.add({"midea_bedroom_01", "dup", "bedroom", &kFanV1, 1}));  // duplicate id

  // Desired != reported: command must not fake real state.
  Command on{"midea_bedroom_01", CommandKind::kPower, 1, Source::kBemfa, 0};
  assert(reg.apply_desired(on));
  Device *d = reg.find("midea_bedroom_01");
  assert(d->desired.power && !d->reported.has_reported);
  assert(d->availability == Availability::kUnknown);

  // Capability gate: V1 has no eco wind; mesh light has no fan.
  Command eco{"midea_bedroom_01", CommandKind::kWindMode, 2, Source::kHomeAssistant, 1};
  assert(!reg.apply_desired(eco));
  Command fan{"xiaomi_dining_01", CommandKind::kFanSpeed, 3, Source::kLocalWeb, 1};
  assert(!reg.apply_desired(fan));
  Command bad_kelvin{"midea_bedroom_01", CommandKind::kColorTemp, 9000, Source::kLocalWeb, 2};
  assert(!reg.apply_desired(bad_kelvin));

  // Real feedback fills reported + availability, then times out to offline.
  DeviceState st{};
  st.power = true; st.brightness_pct = 75; st.kelvin = 3000; st.fan_speed = 3;
  assert(reg.report("midea_bedroom_01", st, 1000));
  assert(d->reported.has_reported && d->availability == Availability::kOnline);
  reg.tick_availability(1000 + 60001);
  assert(d->availability == Availability::kOffline);
  assert(default_priority(CommandKind::kPower) < default_priority(CommandKind::kBrightness));

  // Dispatcher: power outranks brightness; full queue evicts lowest priority.
  static Command seen[4];
  static int seen_n = 0;
  Dispatcher<2> disp;
  disp.set_handler([](const Command &c, void *) { seen[seen_n++] = c; return true; }, nullptr);
  assert(disp.submit({"midea_kkt", CommandKind::kBrightness, 50, Source::kLocalWeb, 2}));
  assert(disp.submit({"midea_kkt", CommandKind::kColorTemp, 3000, Source::kBemfa, 2}));
  assert(disp.submit({"midea_kkt", CommandKind::kPower, 0, Source::kHomeAssistant, 0}));
  assert(disp.pending() == 2);
  assert(disp.dispatch_one() && seen[0].kind == CommandKind::kPower);

  std::printf("unified_gateway host test: OK (%zu devices)\n", reg.count());
  return 0;
}
