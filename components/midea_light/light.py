import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import light

midea_light_ns = cg.esphome_ns.namespace("midea_light")
MideaLightOutput = midea_light_ns.class_("MideaLightOutput", light.LightOutput)

# This output supports both brightness and color temperature. Keep the
# ESPHome schema aligned with MideaLightOutput.get_traits().
CONFIG_SCHEMA = light.light_schema(
    MideaLightOutput, type_=light.LightType.COLOR_TEMPERATURE
).extend({
    cv.Required("room_index"): cv.int_range(min=0, max=3),
})

async def to_code(config):
    # The generated main.cpp lives at the source root; use the component's
    # full generated-source path so the header is found by the compiler.
    var = await light.new_light(config)
    cg.add(var.set_room_index(config["room_index"]))
