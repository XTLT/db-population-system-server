"""本实例（本村）身份信息：村码、村名、乡镇名。

多村推广路线为"一村一套独立部署"，每套服务只知道本村数据；
客户端连接时需要知道对面是哪个村，避免默认地址连到别的村。

数据存在数据目录下的 instance.json，允许现场直接改文件或用
scripts/set_village.py 命令行改；文件缺失时返回空村名（不影响业务）。
"""
import json
import os
import threading

_LOCK = threading.Lock()
_CACHE = {'mtime': None, 'data': None}

_DEFAULTS = {
    'village_code': '',
    'village_name': '',
    'town_name': '',
}

_ALLOWED_KEYS = ('village_code', 'village_name', 'town_name')


def _instance_file():
    """延迟读取路径：config.py 在 import 期就会 import 本包，顶层 import 会循环。"""
    from config import INSTANCE_FILE
    return INSTANCE_FILE


def _app_name():
    from config import APP_NAME
    return APP_NAME


def _read_file():
    try:
        with open(_instance_file(), 'r', encoding='utf-8') as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return {}
        return raw
    except FileNotFoundError:
        return {}
    except Exception:
        # 文件损坏时不影响服务启动，按"未命名"处理
        return {}


def _normalize(raw):
    data = dict(_DEFAULTS)
    for key in _ALLOWED_KEYS:
        val = raw.get(key)
        if isinstance(val, str):
            data[key] = val.strip()
    return data


def get_instance_info():
    """读取本实例身份信息（按配置文件 mtime 缓存）。"""
    try:
        mtime = os.path.getmtime(_instance_file())
    except OSError:
        mtime = None

    with _LOCK:
        if _CACHE['data'] is not None and _CACHE['mtime'] == mtime:
            return dict(_CACHE['data'])
        data = _normalize(_read_file())
        _CACHE['mtime'] = mtime
        _CACHE['data'] = data
        return dict(data)


def write_instance_info(patch):
    """写入身份信息（只接受 village_code / village_name / town_name）。"""
    current = _normalize(_read_file())
    for key in _ALLOWED_KEYS:
        if key in patch and patch[key] is not None:
            current[key] = str(patch[key]).strip()

    os.makedirs(os.path.dirname(_instance_file()), exist_ok=True)
    tmp = _instance_file() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _instance_file())

    with _LOCK:
        _CACHE['mtime'] = None
        _CACHE['data'] = None
    return get_instance_info()


def instance_summary():
    """给客户端看的摘要：不暴露路径、账号等内部信息。"""
    info = get_instance_info()
    name = info['village_name']
    town = info['town_name']
    if name and town:
        display = f"{town}{name}"
    else:
        display = name or town or f"未命名（{_app_name()}）"
    return {
        'app': _app_name(),
        'instance': {
            'village_code': info['village_code'],
            'village_name': name,
            'town_name': town,
            'display_name': display,
            'named': bool(name),
        },
    }
