"""用 reportlab 按原表版式重排两张表，每张一页 A4 纵向，中文字体 simhei。"""

import base64
import binascii
import os
import re
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    Paragraph,
    SimpleDocTemplate,
    PageBreak,
    Spacer,
    Table,
    TableStyle,
)

from .template_texts import (
    APPLICANT_SIGN,
    VILLAGE_SIGN,
    APPROVAL_SEAL,
    APPROVAL_SIGN,
)

FONT_PATH = Path(__file__).resolve().parents[3] / 'house_build_templates' / 'simhei.ttf'
FONT_NAME = 'HBFont'
_registered = False

BUILD_TYPES = [(1, '原址翻建'), (2, '改扩建'), (3, '异址新建')]
LAND_TYPES = [(1, '建设用地'), (2, '未利用地'), (3, '农用地(耕地、林地、草地、其它)')]

# 落款与机构意见文案见 template_texts（与空表原文一致）

AREA_UNIT_RE = re.compile(r'\s*(平方米|平米|m²|m2|㎡)\s*$', re.IGNORECASE)


def _ensure_font():
    global _registered
    if _registered:
        return FONT_NAME
    if FONT_PATH.exists():
        pdfmetrics.registerFont(TTFont(FONT_NAME, str(FONT_PATH)))
    else:
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
        return 'STSong-Light'
    _registered = True
    return FONT_NAME


def _s(value):
    return '' if value is None else str(value).strip()


def _area_text(value):
    """面积值统一成 "120.5"，单位在渲染时单独画上标。"""
    text = _s(value)
    if not text:
        return ''
    return AREA_UNIT_RE.sub('', text).strip()


def _area_p(value, size=10, align=1):
    """面积段落：数字 + 上标 m²（simhei 没有 ² 字形，用上标画出来）。"""
    text = _area_text(value)
    if not text:
        return ''
    font = _ensure_font()
    style = ParagraphStyle(
        'hbarea%d_%d' % (size, align),
        fontName=font,
        fontSize=size,
        leading=size * 1.45,
        alignment=align,
        wordWrap='CJK',
    )
    return Paragraph('%s m<super rise=2 size=6>2</super>' % escape(text), style)


def _area_markup(value, size=10):
    """面积的内联标记：数字 + 上标 2，前后不再带单位文字。"""
    text = _area_text(value)
    if not text:
        return ''
    return '%s m<super rise=2 size=%d>2</super>' % (escape(text), max(4, int(size * 0.6)))


def _pick(options, selected):
    """把选中值归一到一个选项名：支持序号、选项名、"1.原址翻建"、部分关键词。
    空值返回 None，绝不再因为空串而把所有选项都打勾。"""
    sel = _s(selected)
    if not sel:
        return None
    for no, name in options:
        if sel == str(no) or sel == name:
            return name
    for no, name in options:
        if sel.startswith('%d.' % no) or ('%d.' % no) in sel:
            return name
    for no, name in options:
        if len(sel) >= 2 and (sel in name or name in sel):
            return name
    return None


def _tick(options, selected, head, sep='\n'):
    """只勾唯一命中的那一个选项。"""
    pick = _pick(options, selected)
    return '%s%s' % (head, sep.join(
        '%d.%s%s' % (no, name, '√' if name == pick else '')
        for no, name in options
    ))


def _p(text, size=10, align=0, leading=None, firstLineIndent=0, rightIndent=0):
    font = _ensure_font()
    style = ParagraphStyle(
        'hb%d_%d' % (size, align),
        fontName=font,
        fontSize=size,
        leading=leading or size * 1.45,
        alignment=align,
        firstLineIndent=firstLineIndent,
        rightIndent=rightIndent,
        wordWrap='CJK',
    )
    return Paragraph(escape(_s(text)).replace('\n', '<br/>'), style)


def _raw_p(markup, size=10, align=0, leading=None, firstLineIndent=0):
    """已是 reportlab 标记的段落，不再转义。"""
    font = _ensure_font()
    style = ParagraphStyle(
        'hbraw%d_%d' % (size, align),
        fontName=font,
        fontSize=size,
        leading=leading or size * 1.45,
        alignment=align,
        firstLineIndent=firstLineIndent,
        wordWrap='CJK',
    )
    return Paragraph(markup.replace('\n', '<br/>'), style)


def _need_height(text, width, size=10):
    text = _s(text)
    if not text:
        return 0
    per_line = max(4, int(width / (size * 1.02)))
    lines = 0
    for seg in text.split('\n'):
        lines += max(1, (len(seg) + per_line - 1) // per_line)
    return lines * (size * 1.45) + 8


def _fit_heights(heights, limit, floor=16.0):
    """总高超过一页可用高度时等比压缩，保证整表落在一页内。"""
    total = sum(heights)
    if total <= limit:
        return heights
    ratio = limit / total
    return [max(floor, round(h * ratio, 1)) for h in heights]


def _date_cn(value):
    text = _s(value)
    if len(text) >= 10:
        return '%s年%s月%s日' % (text[0:4], int(text[5:7]), int(text[8:10]))
    return ''


class _SignatureLine(Flowable):
    """申请人落款行：申请人： + 手写签名图 + 签名日期，整体右对齐。"""

    def __init__(self, label, image_path, date_text, size=10, image_height=28,
                 start_ratio=None, font=None):
        super().__init__()
        self.label = label
        self.image_path = image_path
        self.date_text = date_text
        self.size = size
        self.image_height = image_height
        self.start_ratio = start_ratio
        self.font = font or _ensure_font()
        self._image_ratio = 2.0
        self._avail_width = 0
        if image_path:
            try:
                iw, ih = ImageReader(image_path).getSize()
                if ih:
                    self._image_ratio = float(iw) / float(ih)
            except Exception:
                self._image_ratio = 2.0

    def wrap(self, availWidth, availHeight):
        self._avail_width = availWidth
        self.height = max(self.size * 1.45, self.image_height + 2, 34)
        return availWidth, self.height

    def draw(self):
        canvas = self.canv
        label_width = pdfmetrics.stringWidth(self.label, self.font, self.size)
        date_width = pdfmetrics.stringWidth(self.date_text, self.font, self.size)
        image_height = self.image_height
        image_width = image_height * self._image_ratio
        blank = max(0, self._avail_width - label_width - date_width - 6)
        image_width = min(image_width, blank)
        total = label_width + image_width + (4 if self.date_text else 0) + date_width
        if self.start_ratio is None:
            start = max(0, self._avail_width - total)
        else:
            start = min(max(0, self._avail_width * self.start_ratio),
                        max(0, self._avail_width - total))
        baseline = 3

        canvas.setFont(self.font, self.size)
        canvas.drawString(start, baseline, self.label)
        if self.image_path and image_width > 2:
            try:
                canvas.drawImage(
                    self.image_path,
                    start + label_width + 2,
                    1,
                    width=image_width,
                    height=image_height,
                    mask='auto',
                    preserveAspectRatio=True,
                )
            except Exception:
                pass
        if self.date_text:
            canvas.drawString(
                start + label_width + image_width + 4,
                baseline,
                self.date_text,
            )


def _trim_signature(path):
    """裁掉手签画布四周的大片空白，只保留有效笔迹，避免缩成一个小点。"""
    try:
        image = Image.open(path)
        image.load()
        if image.mode != 'RGBA':
            image = image.convert('RGBA')
        alpha = image.getchannel('A')
        if alpha.getextrema()[0] < 250:
            mask = alpha.point(lambda value: 255 if value > 40 else 0)
        else:
            gray = image.convert('L')
            mask = gray.point(lambda value: 255 if value < 245 else 0)
        box = mask.getbbox()
        if not box:
            return
        pad = max(4, int(max(box[2] - box[0], box[3] - box[1]) * 0.04))
        box = (max(0, box[0] - pad), max(0, box[1] - pad),
               min(image.width, box[2] + pad), min(image.height, box[3] + pad))
        image.crop(box).save(path, 'PNG')
    except (OSError, ValueError):
        pass


def _signature_file(app, tmp_dir, filename='applicant_signature.png'):
    """把库里的 base64 签名落成临时 PNG，供 PDF 嵌图；无效返回 None。"""
    encoded = _s(app.get('applicant_signature'))
    if not encoded:
        return None
    try:
        if encoded.startswith('data:') and ',' in encoded:
            encoded = encoded.split(',', 1)[1]
        raw = base64.b64decode(re.sub(r'\s+', '', encoded), validate=True)
        if not raw:
            return None
        path = os.path.join(tmp_dir, filename)
        with open(path, 'wb') as file:
            file.write(raw)
        ImageReader(path).getSize()
        _trim_signature(path)
        return path
    except (binascii.Error, ValueError, OSError, TypeError):
        return None


def _disposal_text(app):
    """现宅基地处置情况：纯文本版（供高度估算）。"""
    mode = _s(app.get('current_disposal'))
    area = _area_text(app.get('current_land_area'))
    other = _s(app.get('current_disposal_other'))
    keep = '√' if mode in ('1', '保留') else ''
    back = '√' if (mode in ('2', '退给村集体') or '退' in mode) else ''
    oth = '√' if mode in ('3', '其他') else ''
    return '1.保留( %s m² )%s;2.退给村集体%s；3.其他(%s)%s' % (area, keep, back, other, oth)


def _disposal_markup(app, size=9):
    """现宅基地处置情况：带 m 上标 2 的段落标记。"""
    mode = _s(app.get('current_disposal'))
    area = _area_markup(app.get('current_land_area'), size)
    other = escape(_s(app.get('current_disposal_other')))
    keep = '√' if mode in ('1', '保留') else ''
    back = '√' if (mode in ('2', '退给村集体') or '退' in mode) else ''
    oth = '√' if mode in ('3', '其他') else ''
    return '1.保留( %s )%s;2.退给村集体%s；3.其他(%s)%s' % (area, keep, back, other, oth)


def _build_apply(app, width, limit, applicant_signature_path=None):
    """申请表：9 列网格，按模板合并区拼装。

    家庭成员行数按实际人数展开：空白模板给 5 行，人多就继续往下加行，
    不再截断到 5 人（2026-12-11 用户反馈）。成员行之后的所有行整体下移。
    一页排不下时，多出的成员另起“家庭成员信息（续）”页，避免把申请理由、
    村委会意见等固定格压到变形。返回 (table, 续页成员列表)。
    """
    col = [width * r for r in (61.1 / 474.2, 49.1 / 474.2, 49.1 / 474.2, 49.1 / 474.2,
                               49.1 / 474.2, 49.1 / 474.2, 53.8 / 474.2, 49.1 / 474.2,
                               64.7 / 474.2)]
    members_all = app.get('members') or []
    # 固定格（不含成员行）大致占用：标题 28 + 表头/申请人 75 + 10 个固定行 250
    # + 申请理由 50 + 村委会意见 69 + 备注 30 ≈ 502；成员行最低按 19 留字。
    usable = limit - 14
    capacity = max(5, int((usable - 502) / 19.0))
    member_rows = min(max(5, len(members_all)), capacity)
    members = members_all[:member_rows]
    overflow = members_all[member_rows:]
    extra = member_rows - 5

    def R(row):
        """成员区之后的固定行号，按多出来的成员行整体下移。"""
        return row if row < 9 else row + extra

    grid = [['' for _ in range(9)] for _ in range(23 + extra)]

    def put(row, colno, text, size=10, align=0):
        grid[row][colno] = _p(text, size, align) if text is not None else ''

    def put_area(row, colno, value, size=10, align=1):
        grid[row][colno] = _area_p(value, size, align)

    def put_raw(row, colno, markup, size=9, align=0):
        grid[row][colno] = _raw_p(markup, size, align)

    def put_sign(row, colno, text, sign, size=10, signature_path=None, date_text=''):
        flow = []
        if text:
            flow.append(_p(text, size, 0))
        flow.append(Spacer(1, 14))
        if signature_path:
            flow.append(_SignatureLine('申请人：', signature_path, date_text, size))
        else:
            flow.append(_p(sign, size, 2))
        grid[row][colno] = flow

    put(0, 0, '农村宅基地和建房(规划许可)申请表', 16, 1)
    put(1, 0, '申请人信息', 11, 1)
    put(1, 1, '姓名', 10, 1); put(1, 2, _s(app.get('owner_name')), 10, 1)
    put(1, 3, '性别', 10, 1); put(1, 4, _s(app.get('owner_gender')), 10, 1)
    put(1, 5, '年龄', 10, 1); put(1, 6, _s(app.get('owner_age')), 10, 1)
    put(1, 7, '联系电话', 10, 1); put(1, 8, _s(app.get('owner_phone')), 10, 1)

    put(2, 1, '身份证号', 10, 1); put(2, 2, _s(app.get('owner_id_card')), 10, 1)
    put(2, 4, '户口所在地', 10, 1); put(2, 6, _s(app.get('owner_hukou')), 10, 1)

    put(3, 0, '家庭成员\n信息', 11, 1)
    put(3, 1, '姓名', 10, 1); put(3, 2, '年龄', 10, 1)
    put(3, 3, '与户主\n关系', 9, 1); put(3, 4, '身份证号', 10, 1)
    put(3, 6, '户口所在地', 10, 1)

    # 成员多时行被压到 19 上下，10 号字两行会叠在一起，降到 9 号；
    # 姓名列窄，长姓名再按实际字宽降到 8 号，保证一行放下不压行。
    msize = 10 if member_rows <= 10 else 9

    def fit_size(text, box_width, sizes=(10, 9, 8, 7)):
        if not text:
            return msize
        font = _ensure_font()
        for size in sizes:
            if pdfmetrics.stringWidth(text, font, size) <= box_width - 8:
                return size
        return sizes[-1]

    name_width = col[1]
    relation_width = col[3]
    for index in range(member_rows):
        row = 4 + index
        member = members[index] if index < len(members) else {}
        name = _s(member.get('name'))
        relation = _s(member.get('relation'))
        put(row, 1, name, fit_size(name, name_width, (msize, 9, 8, 7)), 1)
        put(row, 2, _s(member.get('age')), msize, 1)
        put(row, 3, relation, fit_size(relation, relation_width, (msize, 9, 8, 7)), 1)
        put(row, 4, _s(member.get('id_card')), msize, 1)
        put(row, 6, _s(member.get('hukou')), msize, 1)

    put(R(9), 0, '拟申请\n宅基地\n及建房\n(规划许可)\n情况', 11, 1)
    put(R(9), 1, '宅基地面积', 10, 1); put_area(R(9), 3, app.get('apply_land_area'), 10, 1)
    put(R(9), 4, '建筑面积', 10, 1); put_area(R(9), 5, app.get('building_area'), 10, 1)
    put(R(9), 6, '权属证书号', 9, 1); put(R(9), 7, _s(app.get('cert_no')), 9, 1)

    put(R(10), 1, '现宅基地处置情况', 10, 1)
    put_raw(R(10), 3, _disposal_markup(app, 9), 9, 0)
    put(R(11), 1, '宅基地面积', 10, 1); put_area(R(11), 3, app.get('current_land_area'), 10, 1)
    put(R(11), 5, '房基占地面积', 10, 1); put_area(R(11), 7, app.get('foundation_area'), 10, 1)

    put(R(12), 1, '四至', 10, 1)
    put(R(12), 2, '东至：%s        南至：%s' % (_s(app.get('east_to')), _s(app.get('south_to'))), 9, 0)
    put(R(13), 2, '西至：%s             北至：%s' % (_s(app.get('west_to')), _s(app.get('north_to'))), 9, 0)
    put(R(12), 6, _tick(BUILD_TYPES, app.get('build_type'), '建房类型：'), 9, 0)

    put(R(14), 1, '地类', 10, 1)
    put(R(14), 2, _tick(LAND_TYPES, app.get('land_type'), '', '    '), 9, 0)

    put(R(16), 1, '住房建筑面积', 10, 1); put_area(R(16), 3, app.get('house_floor_area'), 10, 1)
    put(R(16), 4, '建筑\n层数', 10, 1); put(R(16), 5, _s(app.get('floors')), 10, 1)
    put(R(16), 6, '建筑高度', 10, 1); put(R(16), 7, _s(app.get('building_height')), 10, 1)

    neighbor = _s(app.get('neighbor_opinion'))
    yes = '√' if neighbor in ('1', '是') else ''
    no = '√' if neighbor in ('2', '否') else ''
    put(R(17), 1, '是否征求相邻权利人意见：   1.是%s      2.否%s' % (yes, no), 10, 0)

    design = _s(app.get('design_plan'))
    yes = '√' if design in ('1', '是') else ''
    no = '√' if design in ('2', '否') else ''
    put(R(18), 1, '是否有农村住宅设计方案或拟采用的住宅建设通用图集：  1.是%s     2.否%s' % (yes, no), 9, 0)

    put(R(19), 0, '申请理由', 11, 1)
    put_sign(
        R(19),
        1,
        _s(app.get('apply_reason')),
        APPLICANT_SIGN,
        10,
        signature_path=applicant_signature_path,
        date_text=_date_cn(app.get('applicant_signature_at')),
    )

    put(R(21), 0, '村集体经济\n组织或村民\n委员会意见', 11, 1)
    put_sign(R(21), 1, _s(app.get('village_opinion')), VILLAGE_SIGN, 10)

    put(R(22), 0, '备注', 10, 1)
    put(R(22), 1, '宅基地涉及占用耕地的，宅基地面积最高不超过170平方米；宅基地不涉及占用耕地的，\n'
                  '宅基地面积最高不超过200平方米。', 10, 0)

    spans = [
        ('SPAN', (0, 0), (8, 0)),
        ('SPAN', (0, 1), (0, 2)),
        ('SPAN', (2, 2), (3, 2)), ('SPAN', (4, 2), (5, 2)), ('SPAN', (6, 2), (8, 2)),
        ('SPAN', (0, 3), (0, 3 + member_rows)),
        ('SPAN', (4, 3), (5, 3)), ('SPAN', (6, 3), (8, 3)),
    ]
    for index in range(member_rows):
        row = 4 + index
        spans.append(('SPAN', (4, row), (5, row)))
        spans.append(('SPAN', (6, row), (8, row)))
    spans += [
        ('SPAN', (0, R(9)), (0, R(18))),
        ('SPAN', (1, R(9)), (2, R(9))), ('SPAN', (7, R(9)), (8, R(9))),
        ('SPAN', (1, R(10)), (2, R(10))), ('SPAN', (3, R(10)), (8, R(10))),
        ('SPAN', (1, R(11)), (2, R(11))), ('SPAN', (3, R(11)), (4, R(11))),
        ('SPAN', (5, R(11)), (6, R(11))), ('SPAN', (7, R(11)), (8, R(11))),
        ('SPAN', (1, R(12)), (1, R(13))), ('SPAN', (2, R(12)), (5, R(12))),
        ('SPAN', (2, R(13)), (5, R(13))), ('SPAN', (6, R(12)), (8, R(15))),
        ('SPAN', (1, R(14)), (1, R(15))), ('SPAN', (2, R(14)), (5, R(15))),
        ('SPAN', (1, R(16)), (2, R(16))), ('SPAN', (7, R(16)), (8, R(16))),
        ('SPAN', (1, R(17)), (8, R(17))),
        ('SPAN', (1, R(18)), (8, R(18))),
        ('SPAN', (0, R(19)), (0, R(20))),
        ('SPAN', (1, R(19)), (8, R(20))),
        ('SPAN', (1, R(21)), (8, R(21))),
        ('SPAN', (1, R(22)), (8, R(22))),
    ]

    heights = ([28.0] + [25.0] * (3 + member_rows + 10)
               + [25.0, 25.0] + [69.0, 30.0])

    reason_text = '%s\n\n%s' % (_s(app.get('apply_reason')), APPLICANT_SIGN)
    need = _need_height(reason_text, width - col[0], 10)
    if applicant_signature_path:
        # 签名图行约 34 高，比空白文本行多占约 20，避免把落款压出格。
        need = _need_height(_s(app.get('apply_reason')), width - col[0], 10) + 14 + 36
    if need > heights[R(19)] + heights[R(20)]:
        heights[R(20)] += need - heights[R(19)] - heights[R(20)]

    village_text = '%s\n\n%s' % (_s(app.get('village_opinion')), VILLAGE_SIGN)
    need = _need_height(village_text, width - col[0], 10)
    if need > heights[R(21)]:
        heights[R(21)] = need

    # 固定格保持原有高度，只压成员行：整表等比压缩会把申请理由、村委会意见
    # 挤到字叠字（2026-12-11）。
    member_total = sum(heights[4:4 + member_rows])
    fixed_total = sum(heights) - member_total
    room = usable - fixed_total
    if member_rows and room < member_total:
        row_h = max(15.0, room / float(member_rows))
        for index in range(member_rows):
            heights[4 + index] = round(row_h, 1)
    if sum(heights) > usable:
        # 申请理由/意见写得特别长时仍兜底等比压缩，尽量不串页。
        heights = _fit_heights(heights, usable, 13.0)
    table = Table(grid, colWidths=col, rowHeights=heights)
    table.setStyle(TableStyle(
        spans + [
            ('GRID', (0, 0), (-1, -1), 0.6, '#000000'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('VALIGN', (1, R(19)), (8, R(20)), 'BOTTOM'),
            ('VALIGN', (1, R(21)), (8, R(21)), 'BOTTOM'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]
    ))
    return table, overflow


def _build_member_continuation(members, width, limit):
    """家庭成员续页：一页排不下的成员，按 5 列续接表打印。"""
    col = [width * r for r in (61.1 / 474.2, 49.1 / 474.2, 49.1 / 474.2, 49.1 / 474.2,
                               49.1 / 474.2, 49.1 / 474.2, 53.8 / 474.2, 49.1 / 474.2,
                               64.7 / 474.2)]
    widths = [col[1], col[2], col[3], col[4] + col[5], col[6] + col[7] + col[8]]

    rows = [[_p('姓名', 10, 1), _p('年龄', 10, 1), _p('与户主\n关系', 9, 1),
             _p('身份证号', 10, 1), _p('户口所在地', 10, 1)]]
    for member in members:
        rows.append([
            _p(_s(member.get('name')), 10, 1),
            _p(_s(member.get('age')), 10, 1),
            _p(_s(member.get('relation')), 10, 1),
            _p(_s(member.get('id_card')), 10, 1),
            _p(_s(member.get('hukou')), 10, 1),
        ])

    heights = [28.0] + [25.0] * len(members)
    room = limit - 14 - 40  # 40 留给标题
    if sum(heights) > room:
        heights = _fit_heights(heights, room, 13.0)

    table = Table(rows, colWidths=widths, rowHeights=heights, repeatRows=1)
    table.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.6, '#000000'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    caption = _p('农村宅基地和建房(规划许可)申请表——家庭成员信息（续）', 13, 1)
    return [caption, Spacer(1, 8), table]


def _seal_indent(size=9):
    """(盖章) 右缩进量：正好落在落款“月”字正上方，不贴最右。"""
    font = _ensure_font()
    tail = APPROVAL_SIGN[APPROVAL_SIGN.rfind('月'):]
    month_center = pdfmetrics.stringWidth(tail, font, size) - pdfmetrics.stringWidth('月', font, size) / 2.0
    seal_width = pdfmetrics.stringWidth(APPROVAL_SEAL, font, size)
    return max(0.0, month_center - seal_width / 2.0)


def _build_approval(app, width, limit):
    """审批表：9 列网格，按模板合并区拼装。"""
    ratios = (70.8, 49.2, 49.2, 49.2, 49.2, 49.2, 49.2, 41.6, 49.2)
    total = sum(ratios)
    col = [width * r / total for r in ratios]

    grid = [['' for _ in range(9)] for _ in range(17)]

    def put(row, colno, text, size=10, align=0):
        grid[row][colno] = _p(text, size, align) if text is not None else ''

    def put_area(row, colno, value, size=10, align=1):
        grid[row][colno] = _area_p(value, size, align)

    put(0, 0, '农村宅基地和建房(规划许可)审批表', 16, 1)
    put(1, 0, '申请人信息', 11, 1)
    put(1, 1, '姓名', 10, 1); put(1, 2, _s(app.get('owner_name')), 10, 1)
    put(1, 3, '性别', 10, 1); put(1, 4, _s(app.get('owner_gender')), 10, 1)
    put(1, 5, '身份证号', 10, 1); put(1, 6, _s(app.get('owner_id_card')), 10, 1)

    put(2, 1, '家庭住址', 10, 1)
    put(2, 2, _s(app.get('approval_address')) or _s(app.get('owner_hukou')), 10, 0)
    put(3, 1, '申请理由', 10, 1)
    put(3, 2, _s(app.get('apply_reason')), 10, 0)

    put(4, 0, '拟批准\n宅基地\n及建房情况', 11, 1)
    put(4, 1, '宅基地面积', 9, 1); put_area(4, 2, app.get('approval_land_area'), 10, 1)
    put(4, 5, '房基占地\n面积', 9, 1); put_area(4, 6, app.get('approval_foundation_area'), 10, 1)
    put(5, 1, '地址', 10, 1); put(5, 2, _s(app.get('approval_address')) or _s(app.get('owner_hukou')), 10, 0)
    put(6, 1, '四至', 10, 1)
    put(6, 2, '东至：%s        南至：%s' % (_s(app.get('east_to')), _s(app.get('south_to'))), 9, 0)
    put(7, 2, '   西至：%s             北至：%s' % (_s(app.get('west_to')), _s(app.get('north_to'))), 9, 0)
    put(6, 6, _tick(BUILD_TYPES, app.get('approval_build_type') or app.get('build_type'), '建房类型：'), 9, 0)
    put(8, 1, '地类', 10, 1)
    put(8, 2, _tick(LAND_TYPES, app.get('approval_land_type') or app.get('land_type'), '', '    '), 9, 0)

    put(10, 1, '住房建筑面积', 10, 1); put_area(10, 3, app.get('approval_house_floor_area'), 10, 1)
    put(10, 4, '建筑层数', 10, 1); put(10, 5, _s(app.get('approval_floors')), 10, 1)
    put(10, 6, '建筑高度', 10, 1); put(10, 8, _s(app.get('approval_height')), 10, 1)

    labels = [
        ('natural', '乡镇承担自然\n资源职责的\n机构意见'),
        ('housing', '乡镇承担住房\n建设职责的\n机构意见'),
        ('agriculture', '乡镇承担农业\n农村职责的\n机构审查意见'),
        ('other', '其他机构部门\n审批意见'),
        ('government', '乡镇(人民)政府、\n街道办事处\n审批意见'),
    ]
    for index, (key, label) in enumerate(labels):
        row = 11 + index
        put(row, 0, label, 9, 1)
        # 意见格不再印示例意见正文，只留 (盖章) + 空白负责人/年月日，落款贴右下角
        grid[row][1] = [
            _p(APPROVAL_SEAL, 9, 2, rightIndent=_seal_indent(9)),
            Spacer(1, 10),
            _p(APPROVAL_SIGN, 9, 2),
        ]

    put(16, 1, '1.其他机构部门审批意见由各地根据实际情况进行添加；\n'
               '2.宅基地涉及占用耕地的，宅基地面积最高不超过170平方米：宅基地不涉及占用耕地的，\n'
               '宅基地面积最高不超过200平方米。', 9, 0)

    spans = [
        ('SPAN', (0, 0), (8, 0)),
        ('SPAN', (0, 1), (0, 3)),
        ('SPAN', (6, 1), (8, 1)),
        ('SPAN', (2, 2), (8, 2)),
        ('SPAN', (2, 3), (8, 3)),
        ('SPAN', (0, 4), (0, 10)),
        ('SPAN', (2, 4), (4, 4)), ('SPAN', (6, 4), (8, 4)),
        ('SPAN', (2, 5), (8, 5)),
        ('SPAN', (1, 6), (1, 7)),
        ('SPAN', (2, 6), (5, 6)), ('SPAN', (2, 7), (5, 7)),
        ('SPAN', (6, 6), (8, 9)),
        ('SPAN', (1, 8), (1, 9)), ('SPAN', (2, 8), (5, 9)),
        ('SPAN', (1, 10), (2, 10)), ('SPAN', (6, 10), (7, 10)),
    ]
    for row in range(11, 16):
        spans.append(('SPAN', (1, row), (8, row)))
    spans.append(('SPAN', (1, 16), (8, 16)))

    heights = [26.0] + [25.0] * 10 + [75.0] * 5 + [50.0]

    reason = _s(app.get('apply_reason'))
    need = _need_height(reason, sum(col[2:]), 10)
    if need > heights[3]:
        heights[3] = need

    heights = _fit_heights(heights, limit, 14.0)
    table = Table(grid, colWidths=col, rowHeights=heights, repeatRows=0)
    table.setStyle(TableStyle(
        spans + [
            ('GRID', (0, 0), (-1, -1), 0.6, '#000000'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('VALIGN', (1, 11), (8, 15), 'BOTTOM'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]
    ))
    return table


def export_app_pdf(app, meeting_info=None):
    """返回生成好的 pdf 绝对路径，调用方负责清理临时目录。"""
    if app is None:
        raise ValueError('申请记录不存在')
    _ensure_font()

    tmp_dir = tempfile.mkdtemp(prefix='hb_pdf_')
    out_name = '宅基地建房申请_%s_%s.pdf' % (_s(app.get('owner_name')) or '未命名', _s(app.get('app_no')) or '')
    out_path = os.path.join(tmp_dir, out_name)
    applicant_signature_path = _signature_file(app, tmp_dir)

    left = 0.86875 * 72
    right = 0.822222 * 72
    top = 0.279166 * 72
    bottom = 0.70 * 72
    width = A4[0] - left - right
    limit = A4[1] - top - bottom

    doc = SimpleDocTemplate(
        out_path,
        pagesize=A4,
        leftMargin=left,
        rightMargin=right,
        topMargin=top,
        bottomMargin=bottom,
        title='宅基地建房申请_%s' % _s(app.get('owner_name')),
        author='人口通',
    )
    apply_table, overflow = _build_apply(app, width, limit, applicant_signature_path)
    story = [apply_table]
    if overflow:
        story.append(PageBreak())
        story.extend(_build_member_continuation(overflow, width, limit))
    story += [
        PageBreak(),
        _build_approval(app, width, limit),
    ]
    # 追加“一户一档”6 张附页；局部导入避免与附页模块循环引用。
    from .export_support_pdf import build_support_story
    story.append(PageBreak())
    story.extend(build_support_story(app, width, applicant_signature_path, meeting_info))
    # 证件附页：身份证正反面同页（正面在前）、户口簿一页两张；没传照片就不加页。
    from .export_photos_pdf import build_photo_story
    story.extend(build_photo_story(app, width, limit, tmp_dir, _ensure_font()))
    doc.build(story)
    return out_path


def _page_layout():
    left = 0.86875 * 72
    right = 0.822222 * 72
    top = 0.279166 * 72
    bottom = 0.70 * 72
    return left, right, top, bottom, A4[0] - left - right, A4[1] - top - bottom


def export_apps_pdf(apps, meeting_info=None):
    """多户合并导出：每户申请表、审批表和 4 张一户一表附页，最后共用会议记录和公示。

    每户 6 页；会议记录、公示各 1 页，按选中户数生成一份，不再随每户重复。
    """
    apps = [app for app in (apps or []) if app]
    if not apps:
        raise ValueError('至少需要一条建房申请')
    _ensure_font()

    tmp_dir = tempfile.mkdtemp(prefix='hb_batch_pdf_')
    out_name = '宅基地建房一户一档_%d户.pdf' % len(apps)
    out_path = os.path.join(tmp_dir, out_name)

    left, right, top, bottom, width, limit = _page_layout()
    doc = SimpleDocTemplate(
        out_path,
        pagesize=A4,
        leftMargin=left,
        rightMargin=right,
        topMargin=top,
        bottomMargin=bottom,
        title='宅基地建房一户一档_%d户' % len(apps),
        author='人口通',
    )

    story = []
    for index, app in enumerate(apps):
        signature_path = _signature_file(
            app, tmp_dir, 'applicant_signature_%d.png' % index
        )
        if index:
            story.append(PageBreak())
        apply_table, overflow = _build_apply(app, width, limit, signature_path)
        story.append(apply_table)
        if overflow:
            story.append(PageBreak())
            story.extend(_build_member_continuation(overflow, width, limit))
        story.append(PageBreak())
        story.append(_build_approval(app, width, limit))
        story.append(PageBreak())
        # 局部导入避免与附页模块循环引用。
        from .export_support_pdf import build_household_support_story
        story.extend(build_household_support_story(app, width, signature_path, meeting_info))
        # 每户自己的证件附页；文件名加户序号前缀，避免多户共用临时目录时互相覆盖。
        from .export_photos_pdf import build_photo_story
        story.extend(build_photo_story(app, width, limit, tmp_dir, _ensure_font(),
                                       tag='p%d_' % index))

    from .export_support_pdf import build_shared_support_story
    story.append(PageBreak())
    story.extend(build_shared_support_story(apps, width, meeting_info))

    doc.build(story)
    return out_path




