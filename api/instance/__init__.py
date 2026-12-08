# -*- coding: utf-8 -*-
"""实例信息接口：告诉客户端"你连的是哪个村"。

一村一套独立部署后，同一个局域网里可能有多套服务（地址都在 5000 端口），
客户端连接前需要能认出对面是哪一套，避免把 A 村的数据当成本村。

只返回村码/村名/乡镇名，不含任何业务数据，未登录也可读。
"""
from flask import Blueprint, jsonify, request

from config_funcs import instance_summary, write_instance_info
from api.users._helpers import _require_admin
from utils.security.require_auth import require_auth

bp = Blueprint('instance', __name__)


@bp.route('/instance', methods=['GET'])
def api_instance():
    return jsonify(instance_summary())


@bp.route('/instance', methods=['PUT'])
@require_auth
def api_update_instance():
    # 村名会出现在客户端连接界面和自动搜索列表里，只允许管理员改
    if not _require_admin():
        return jsonify({'error': '需要管理员权限'}), 403

    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({'error': '参数格式错误'}), 400

    try:
        write_instance_info(data)
    except Exception as e:
        return jsonify({'error': f'保存失败：{e}'}), 500

    return jsonify(instance_summary())