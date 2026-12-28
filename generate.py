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

# xiaomi_mesh.h 已是仓库独立文件（自实现 AES-CCM，兼容 mbedTLS 4），不再内嵌副本。
EMBEDDED_STATIC = {}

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
        'xiaomi_mesh.h',
        'ble_gateway.yaml.j2',
        'templates/room.yaml',
        'components/ble_tx/__init__.py',
        'components/ble_tx/ble_tx.cpp',
        'components/ble_tx/ble_tx.h',
        'components/unified_gateway/unified_gateway.h',
        'components/unified_gateway/midea_models.h',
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
    shutil.copyfile('components/unified_gateway/midea_models.h',
                    'midea_models.h')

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
