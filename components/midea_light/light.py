import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import light

midea_light_ns = cg.esphome_ns.namespace("midea_light")
MideaLightOutput = midea_light_ns.class_("MideaLightOutput", light.LightOutput)

# ESPHome 2026.6.x has no COLOR_TEMPERATURE LightType.
# Color-temperature support is advertised by MideaLightOutput.get_traits().
CONFIG_SCHEMA = light.light_schema(
    MideaLightOutput, type_=light.LightType.BRIGHTNESS_ONLY
).extend({
    # Upper bound is enforced at runtime against DEVICE_COUNT in C++.
    cv.Required("room_index"): cv.int_range(min=0),
})

async def to_code(config):
    # The generated main.cpp lives at the source root; use the component's
    # full generated-source path so the header is found by the compiler.
    var = await light.new_light(config)
    cg.add(var.set_room_index(config["room_index"]))
