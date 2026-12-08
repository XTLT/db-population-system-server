#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设置本实例（本村）身份：村名 / 乡镇名 / 村码。

一村一套独立部署后，客户端连接时要确认"对面是哪个村"，村名就存在
数据目录的 instance.json 里。安装脚本会自动带 -v/-t 参数写一次，
日后改名直接跑本脚本即可，改完客户端下次连接就能看到新村名。

用法：
    venv/bin/python scripts/set_village.py --show
    venv/bin/python scripts/set_village.py --name 兴隆村 --town 三合镇
    venv/bin/python scripts/set_village.py --code xinglong
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import INSTANCE_FILE  # noqa: E402
from config_funcs import get_instance_info, write_instance_info  # noqa: E402


def _show():
    info = get_instance_info()
    print(f"配置文件: {INSTANCE_FILE}")
    print(f"村码    : {info['village_code'] or '（未设置）'}")
    print(f"村名    : {info['village_name'] or '（未设置）'}")
    print(f"乡镇名  : {info['town_name'] or '（未设置）'}")
    if not info['village_name']:
        print("提示：未设置村名时，客户端只能显示为“未命名”。")


def main():
    parser = argparse.ArgumentParser(description='设置本村身份信息')
    parser.add_argument('--name', help='村名，如 兴隆村')
    parser.add_argument('--town', help='乡镇名，如 三合镇')
    parser.add_argument('--code', help='村码，用于安装包与更新目录命名，如 xinglong')
    parser.add_argument('--show', action='store_true', help='只查看当前设置')
    args = parser.parse_args()

    if args.show or not any([args.name, args.town, args.code]):
        _show()
        return 0

    patch = {}
    if args.name is not None:
        patch['village_name'] = args.name
    if args.town is not None:
        patch['town_name'] = args.town
    if args.code is not None:
        patch['village_code'] = args.code

    info = write_instance_info(patch)
    print("已保存：")
    print(f"  配置文件: {INSTANCE_FILE}")
    print(f"  村码    : {info['village_code'] or '（未设置）'}")
    print(f"  村名    : {info['village_name'] or '（未设置）'}")
    print(f"  乡镇名  : {info['town_name'] or '（未设置）'}")
    return 0


if __name__ == '__main__':
    sys.exit(main())