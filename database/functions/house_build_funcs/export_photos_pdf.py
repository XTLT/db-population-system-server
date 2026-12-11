"""建房资料附页：身份证正反面（同一页，正面在前）和户口簿（一页两张）。

照片以 base64 存在 house_build_photo 表里，这里解码成临时 JPEG，按 A4 版心
等比缩放排版；只在有照片时追加，没传照片的户导出结果与以前完全一致。
"""

import base64
import io
import os

from PIL import Image
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image as RLImage
from reportlab.platypus import PageBreak, Paragraph, Spacer

KIND_ID_FRONT = 'id_front'
KIND_ID_BACK = 'id_back'
KIND_HOUSEHOLD = 'household'

TITLE_SIZE = 15
CAPTION_SIZE = 10
GAP = 10.0


def _group(photos):
    """按类型分组，保持传入顺序（详情接口已按 kind、页序排好）。"""
    groups = {KIND_ID_FRONT: [], KIND_ID_BACK: [], KIND_HOUSEHOLD: []}
    for photo in photos or []:
        kind = (photo or {}).get('kind') or ''
        if kind in groups and photo.get('data'):
            groups[kind].append(photo)
    return groups


def _decode(photo, tmp_dir, name):
    """把 base64 照片落成临时文件，返回路径与像素尺寸；坏图返回 None。"""
    try:
        raw = base64.b64decode(''.join(str(photo.get('data') or '').split()))
        image = Image.open(io.BytesIO(raw))
        image.load()
        size = image.size
    except Exception:
        return None
    path = os.path.join(tmp_dir, '%s.jpg' % name)
    with open(path, 'wb') as handle:
        handle.write(raw)
    return path, size


def _fit(path, size, max_w, max_h):
    """等比缩放到给定框内，返回 (宽, 高)。"""
    width, height = size
    if not width or not height:
        return max_w, max_h
    scale = min(float(max_w) / width, float(max_h) / height)
    return width * scale, height * scale


def _title(text, font):
    style = ParagraphStyle(
        'hb_photo_title',
        fontName=font,
        fontSize=TITLE_SIZE,
        leading=TITLE_SIZE * 1.5,
        alignment=1,
    )
    return Paragraph(text, style)


def _caption(text, font):
    style = ParagraphStyle(
        'hb_photo_caption',
        fontName=font,
        fontSize=CAPTION_SIZE,
        leading=CAPTION_SIZE * 1.5,
        alignment=1,
        textColor='#333333',
    )
    return Paragraph(text, style)


def _id_story(front, back, width, limit, tmp_dir, font, tag=''):
    """身份证页：一张 A4 上正面在上、反面在下。"""
    story = [_title('申请人身份证复印件', font), Spacer(1, GAP)]
    # 标题 + 两条说明占掉的高度留出来，两张图平分剩余高度
    box_h = (limit - 70.0 - GAP * 3) / 2.0
    for photo, name, caption in ((front, 'photo_id_front', '正面'), (back, 'photo_id_back', '反面')):
        if not photo:
            continue
        item = _decode(photo, tmp_dir, (tag + name) if tag else name)
        if item is None:
            continue
        path, size = item
        draw_w, draw_h = _fit(path, size, width, box_h)
        story.append(RLImage(path, width=draw_w, height=draw_h))
        story.append(Spacer(1, 4))
        story.append(_caption(caption, font))
        story.append(Spacer(1, GAP))
    return story


def _household_story(pages, width, limit, tmp_dir, font, tag=''):
    """户口簿页：一页两张，上下排、上页在前，各按半页高等比缩放。

    户口簿内页是竖版，上下排比左右并排能放得更大，也符合翻页阅读顺序。
    """
    from reportlab.platypus import Table, TableStyle

    story = []
    chunks = [pages[i:i + 2] for i in range(0, len(pages), 2)]
    for page_no, pair in enumerate(chunks):
        if page_no:
            story.append(PageBreak())
        if page_no == 0:
            story.extend([_title('户口簿复印件', font), Spacer(1, GAP)])
            box_h = limit - 74.0
        else:
            box_h = limit - 16.0
        row_h = (box_h - GAP) / 2.0
        cells = []
        for offset, photo in enumerate(pair):
            item = _decode(photo, tmp_dir, (tag or '') + 'photo_hh_%02d_%d' % (
                page_no * 2 + offset + 1, offset))
            if item is None:
                cells.append('')
                continue
            path, size = item
            draw_w, draw_h = _fit(path, size, width, row_h)
            cells.append(RLImage(path, width=draw_w, height=draw_h))
        while len(cells) < 2:
            cells.append('')
        table = Table([[cells[0]], [cells[1]]], colWidths=[width], rowHeights=[row_h, row_h])
        table.setStyle(TableStyle([
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(table)
    return story


def build_photo_story(app, width, limit, tmp_dir, font, tag=''):
    """返回证件附页的 flowable 列表；没有照片时返回空列表。"""
    groups = _group((app or {}).get('photos'))
    front = groups[KIND_ID_FRONT][:1]
    back = groups[KIND_ID_BACK][:1]
    household = groups[KIND_HOUSEHOLD]

    story = []
    if front or back:
        story.append(PageBreak())
        story.extend(_id_story(
            front[0] if front else None,
            back[0] if back else None,
            width, limit, tmp_dir, font, tag,
        ))
    if household:
        story.append(PageBreak())
        story.extend(_household_story(household, width, limit, tmp_dir, font, tag))
    return story