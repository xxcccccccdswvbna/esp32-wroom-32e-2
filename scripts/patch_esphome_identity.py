#!/usr/bin/env python3
"""Keep Chinese ESPHome display names separate from stable ASCII entity IDs.

ESPHome 2026.6.5 derives both duplicate-validation keys and object_id_hash
from the display name. Chinese names collapse to the same sanitized ASCII
string. For non-ASCII names only, use the explicit YAML id for identity while
leaving the transmitted/displayed entity name untouched.
"""
from pathlib import Path

import esphome


path = Path(esphome.__file__).parent / "core" / "entity_helpers.py"
source = path.read_text(encoding="utf-8")

# ESPHome >= 2026.12 hashes the raw (Chinese) entity name for the entity key
# and only uses sanitized object_id for MQTT/Prometheus topic conflict checks.
# With mqtt topic_prefix: "" + discovery: false those checks do not apply, so
# no patch is needed and HA entity identity stays exactly as upstream derives.
if "fnv1_hash_name(base_name)" in source and "validate_no_object_id_conflicts" in source:
    print("ESPHome >=2026.12 raw-name identity: patch not needed")
    raise SystemExit(0)

old_hash = "    object_id_hash = fnv1_hash_object_id(entity_name) if entity_name else 0"
new_hash = """    # Keep the visible Chinese name intact, but derive identity from the
    # explicit stable ASCII YAML id. ASCII-named entities retain old behavior.
    entity_identity = (
        config[CONF_ID].id
        if entity_name and not entity_name.isascii()
        else entity_name
    )
    object_id_hash = fnv1_hash_object_id(entity_identity) if entity_name else 0"""

old_duplicate = """        name_key = get_base_entity_object_id(
            entity_name, CORE.friendly_name, device_name
        )"""
new_duplicate = """        # Chinese display names may sanitize to the same ASCII object id.
        # Their explicit YAML ids are the unique internal identity instead.
        name_key = (
            config[CONF_ID].id
            if entity_name and not entity_name.isascii()
            else get_base_entity_object_id(
                entity_name, CORE.friendly_name, device_name
            )
        )"""

if "entity_identity = (" in source and "Their explicit YAML ids are the unique internal identity" in source:
    print("ESPHome Chinese-name identity patch already applied")
else:
    if source.count(old_hash) != 1:
        raise SystemExit(
            f"Unsupported ESPHome entity_helpers.py: expected one hash anchor, found {source.count(old_hash)}"
        )
    if source.count(old_duplicate) != 1:
        raise SystemExit(
            f"Unsupported ESPHome entity_helpers.py: expected one duplicate-validator anchor, found {source.count(old_duplicate)}"
        )
    source = source.replace(old_hash, new_hash, 1)
    source = source.replace(old_duplicate, new_duplicate, 1)
    path.write_text(source, encoding="utf-8")
    print(f"Applied Chinese display-name / ASCII identity separation to {path}")
