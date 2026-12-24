import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import fan

midea_fan_ns = cg.esphome_ns.namespace("midea_fan")
MideaFan = midea_fan_ns.class_("MideaFan", fan.Fan, cg.Component)

# Native HA fan entity for HomLux/Midea BLE fans.
# Control requests are translated to BLE commands only; reported state is
# published exclusively from real BLE advertisements via sync_from_device().
CONFIG_SCHEMA = fan.fan_schema(
    MideaFan, default_restore_mode="NO_RESTORE"
).extend({
    # Upper bound is enforced at runtime against DEVICE_COUNT in C++.
    cv.Required("room_index"): cv.int_range(min=0),
}).extend(cv.COMPONENT_SCHEMA)


async def to_code(config):
    var = await fan.new_fan(config)
    await cg.register_component(var, config)
    cg.add(var.set_room_index(config["room_index"]))
