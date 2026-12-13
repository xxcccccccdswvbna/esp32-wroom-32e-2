#!/usr/bin/env python3
"""
从 devices.yaml 生成两套固件配置 + 头文件。
用法: python generate.py
输出:
  ble_gateway.yaml          (无按键版)
  ble_gateway_button.yaml   (有按键版)
  midea_ble_controller.h    (美的控制器, 按 devices 展开)
  xiaomi_mesh.h             (静态, 不生成)
  mesh_devices.h            (小米 Mesh 设备表, 按 mesh 展开)
"""
import yaml
from jinja2 import Environment, FileSystemLoader

def main():
    with open('devices.yaml', 'r', encoding='utf-8') as f:
        data = yaml.safe_load(f)
    devices = data['devices']
    mesh = data['mesh']
    variants = data['variants']
    device = data['device']

    env = Environment(loader=FileSystemLoader('.'))

    # 1) 美的控制器头文件 (按设备列表展开)
    tpl_h = env.get_template('midea_ble_controller.h.j2')
    with open('midea_ble_controller.h', 'w', encoding='utf-8') as f:
        f.write(tpl_h.render(devices=devices))

    # 2) 小米 Mesh 设备表头文件 (按 mesh 展开)
    tpl_mesh = env.get_template('mesh_devices.h.j2')
    with open('mesh_devices.h', 'w', encoding='utf-8') as f:
        f.write(tpl_mesh.render(mesh=mesh))

    # 3) 每套变体各生成一份 YAML
    tpl_main = env.get_template('ble_gateway.yaml.j2')
    for key, var in variants.items():
        with open(var['output'], 'w', encoding='utf-8') as f:
            f.write(tpl_main.render(devices=devices, mesh=mesh, device=device,
                                    variants=variants, variant_key=key,
                                    variant_cfg=var))
        print(f"  generated {var['output']}  (device_name={device['name']}, button={var['with_button']})")

    print(f"[OK] {len(devices)} rooms, {len(mesh['lights'])} mesh lights, {len(variants)} variants")

if __name__ == '__main__':
    main()
