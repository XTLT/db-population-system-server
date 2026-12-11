"""建房证件照片（身份证正反面、户口簿各页）的归一化与读写。

照片按 base64 存在 house_build_photo 表，跟数据库一起备份、迁移，不依赖
Photos 目录；上传时统一转正（EXIF）、限制边长并重压成 JPEG，避免手机原图
几 MB 直接进库。
"""

import base64
import binascii
import io
from datetime import datetime
from uuid import uuid4

from PIL import Image, ImageOps

from ...models.house_build_app import HouseBuildPhoto

KINDS = ('id_front', 'id_back', 'household')
KIND_NAMES = {'id_front': '身份证正面', 'id_back': '身份证反面', 'household': '户口簿'}
MAX_PHOTOS = 24
MAX_EDGE = 1600
JPEG_QUALITY = 82
MAX_RAW_BYTES = 12 * 1024 * 1024


def _strip_prefix(value):
    text = str(value or '').strip()
    if text.startswith('data:'):
        comma = text.find(',')
        if comma > 0:
            text = text[comma + 1:]
    return ''.join(text.split())


def normalize_photo(value):
    """把上传的 base64（或 data URL）转成边长受限的 JPEG base64。"""
    text = _strip_prefix(value)
    if not text:
        raise ValueError('照片内容为空')
    try:
        raw = base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError):
        raise ValueError('照片不是有效的图片数据')
    if len(raw) > MAX_RAW_BYTES:
        raise ValueError('单张照片超过 12MB，请压缩后再传')
    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception:
        raise ValueError('照片无法识别，请用 JPG/PNG 图片')
    image = ImageOps.exif_transpose(image)
    if image.mode not in ('RGB', 'L'):
        image = image.convert('RGB')
    if max(image.size) > MAX_EDGE:
        image.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, 'JPEG', quality=JPEG_QUALITY, optimize=True)
    return base64.b64encode(buffer.getvalue()).decode('ascii')


def list_photos(session, app_id):
    """按 kind、页序返回照片，含 base64 数据（详情/导出用）。"""
    rows = (
        session.query(HouseBuildPhoto)
        .filter(HouseBuildPhoto.app_id == app_id)
        .all()
    )
    order = {kind: index for index, kind in enumerate(KINDS)}
    rows.sort(key=lambda p: (order.get(p.kind, 99), _seq_key(p.seq)))
    return [
        {
            'id': p.id,
            'kind': p.kind or '',
            'seq': p.seq or '',
            'data': p.data or '',
        }
        for p in rows
    ]


def _seq_key(value):
    text = str(value or '').strip()
    try:
        return (0, float(text), '')
    except ValueError:
        return (1, 0.0, text)


def sync_photos(session, app_id, photos):
    """按前端提交的列表同步：带 id 的更新、不带 id 的新增、缺的删除。

    photos 为 None 表示这次保存没带照片字段（老客户端），保持原样不动。
    """
    if photos is None:
        return
    if not isinstance(photos, list):
        raise ValueError('照片数据格式不正确')
    if len(photos) > MAX_PHOTOS:
        raise ValueError('证件照片最多 %d 张' % MAX_PHOTOS)

    existing = {
        p.id: p
        for p in session.query(HouseBuildPhoto)
        .filter(HouseBuildPhoto.app_id == app_id)
        .all()
    } if app_id else {}

    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    keep_ids = set()
    counters = {}
    for item in photos:
        item = item or {}
        kind = str(item.get('kind') or '').strip()
        if kind not in KINDS:
            raise ValueError('照片类型不正确：%s' % kind)
        counters[kind] = counters.get(kind, 0) + 1
        seq = str(counters[kind])
        data = item.get('data')
        photo_id = str(item.get('id') or '').strip()
        row = existing.get(photo_id) if photo_id else None
        if row is not None and not data:
            # 老照片原样保留，只更新类型与页序
            row.kind = kind
            row.seq = seq
            keep_ids.add(row.id)
            continue
        if row is None and not data:
            # 只传了 id 却找不到原图（别的端已删除），跳过，不让整次保存失败
            continue
        encoded = normalize_photo(data)
        if row is None:
            row = HouseBuildPhoto(
                id='hbp_' + uuid4().hex[:16],
                app_id=app_id,
                created_at=now,
            )
            session.add(row)
        row.kind = kind
        row.seq = seq
        row.data = encoded
        keep_ids.add(row.id)

    for photo_id, row in existing.items():
        if photo_id not in keep_ids:
            session.delete(row)


def delete_app_photos(session, app_id):
    session.query(HouseBuildPhoto).filter(HouseBuildPhoto.app_id == app_id).delete()