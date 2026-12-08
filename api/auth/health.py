from flask import jsonify

from . import bp


@bp.route('/health')
def api_health():
    """健康检查端点（移动端域名检查使用）。

    多村部署时顺带回报村名，客户端连上后能立刻确认"这是本村"。
    """
    from config_funcs import get_instance_info

    info = get_instance_info()
    return jsonify({
        'status': 'ok',
        'healthy': True,
        'village_code': info['village_code'],
        'village_name': info['village_name'],
    })