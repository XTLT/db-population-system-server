"""以“建房资料空表.xlsx”为底稿填值，导出可直接打印的两张表。"""

import math
import os
import re
import shutil
import tempfile
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment

from .template_texts import APPLICANT_SIGN, VILLAGE_SIGN, APPROVAL_SIGN

TEMPLATE = Path(__file__).resolve().parents[3] / 'house_build_templates' / '建房资料空表.xlsx'

BUILD_TYPES = [(1, '原址翻建'), (2, '改扩建'), (3, '异址新建')]
LAND_TYPES = [(1, '建设用地'), (2, '未利用地'), (3, '农用地(耕地、林地、草地、其它  )')]

# 落款沿用空表原文（template_texts），姓名/日期留空由当事人手写、盖章
# 意见格 (盖章) 左补空档数：按 B:I 合并区宽 98.375 字符估算，使其落在“月”正上方
SEAL_LEFT_PAD = 64

# 面积统一按“数值 m²”输出，输入自带的中文单位先剥掉
AREA_UNIT_RE = re.compile(r'\s*(平方米|平米|m²|m2|㎡)\s*$', re.IGNORECASE)


def _s(value):
    return '' if value is None else str(value).strip()


def _area(value):
    """面积值统一成 “120.5 m²”，空值保持空。"""
    text = _s(value)
    if not text:
        return ''
    text = AREA_UNIT_RE.sub('', text).strip()
    if not text:
        return ''
    return '%s m²' % text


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
    """把选项文本按选中项打 √：只勾唯一命中的那一个。"""
    pick = _pick(options, selected)
    return '%s%s' % (head, sep.join(
        '%d.%s%s' % (no, name, '√' if name == pick else '')
        for no, name in options
    ))


def _four_to(app):
    return '东至：%s        南至：%s' % (_s(app.get('east_to')), _s(app.get('south_to')))


def _four_from(app):
    return '西至：%s             北至：%s' % (_s(app.get('west_to')), _s(app.get('north_to')))


def _date_cn(value):
    text = _s(value)
    if len(text) >= 10:
        return '%s年%s月%s日' % (text[0:4], int(text[5:7]), int(text[8:10]))
    return ''


def _disposal_text(app):
    mode = _s(app.get('current_disposal'))
    area = _s(app.get('current_land_area'))
    other = _s(app.get('current_disposal_other'))
    keep = '√' if (mode in ('1', '保留') or mode.startswith('保留')) else ''
    back = '√' if (mode in ('2', '退给村集体') or '退' in mode) else ''
    oth = '√' if (mode in ('3', '其他') or mode == '其他') else ''
    return '1.保留( %s m²)%s;2.退给村集体%s；3.其他(%s)%s' % (area, keep, back, other, oth)


def _set(ws, coord, value, wrap=False):
    cell = ws[coord]
    cell.value = value
    if wrap:
        align = cell.alignment
        cell.alignment = Alignment(
            horizontal=align.horizontal or 'left',
            vertical=align.vertical or 'center',
            wrap_text=True,
            shrink_to_fit=False,
            indent=align.indent or 0,
        )


def _autofit(ws, row, char_units, base_height, min_height=None):
    """按文本长度估算所需行高，超过原行高才放大，避免长文本被裁掉。"""
    values = []
    for col in range(2, 10):
        value = ws.cell(row=row, column=col).value
        if value:
            values.append(str(value))
    text = '\n'.join(values)
    if not text:
        return
    per_line = max(6, int(char_units / 2))
    lines = 0
    for seg in text.split('\n'):
        lines += max(1, math.ceil(len(seg) / per_line))
    need = lines * 15.5 + 6
    have = min_height or base_height
    if need > have:
        ws.row_dimensions[row].height = round(need, 1)


def _fill_apply(ws, app):
    members = app.get('members') or []

    _set(ws, 'C2', _s(app.get('owner_name')))
    _set(ws, 'E2', _s(app.get('owner_gender')))
    _set(ws, 'G2', _s(app.get('owner_age')))
    _set(ws, 'I2', _s(app.get('owner_phone')))
    _set(ws, 'C3', _s(app.get('owner_id_card')))
    _set(ws, 'G3', _s(app.get('owner_hukou')))

    for index in range(5):
        row = 5 + index
        member = members[index] if index < len(members) else {}
        _set(ws, 'B%d' % row, _s(member.get('name')))
        _set(ws, 'C%d' % row, _s(member.get('age')))
        _set(ws, 'D%d' % row, _s(member.get('relation')))
        _set(ws, 'E%d' % row, _s(member.get('id_card')))
        _set(ws, 'G%d' % row, _s(member.get('hukou')))

    _set(ws, 'D10', _area(app.get('apply_land_area')))
    _set(ws, 'F10', _area(app.get('building_area')))
    _set(ws, 'H10', _s(app.get('cert_no')))
    _set(ws, 'D11', _disposal_text(app), wrap=True)
    _set(ws, 'D12', _area(app.get('current_land_area')))
    _set(ws, 'H12', _area(app.get('foundation_area')))
    _set(ws, 'C13', _four_to(app))
    _set(ws, 'C14', _four_from(app))
    _set(ws, 'G13', _tick(BUILD_TYPES, app.get('build_type'), '建房类型：'))
    _set(ws, 'C15', _tick(LAND_TYPES, app.get('land_type'), '', '    '))
    _set(ws, 'D17', _area(app.get('house_floor_area')))
    _set(ws, 'F17', _s(app.get('floors')))
    _set(ws, 'H17', _s(app.get('building_height')))

    neighbor = _s(app.get('neighbor_opinion'))
    yes = '√' if neighbor in ('1', '是') else ''
    no = '√' if neighbor in ('2', '否') else ''
    _set(ws, 'B18', '是否征求相邻权利人意见：   1.是%s      2.否%s' % (yes, no))

    design = _s(app.get('design_plan'))
    yes = '√' if design in ('1', '是') else ''
    no = '√' if design in ('2', '否') else ''
    _set(ws, 'B19', '是否有农村住宅设计方案或拟采用的住宅建设通用图集：  1.是%s     2.否%s' % (yes, no), wrap=True)

    # 落款贴单元格右下角：理由左对齐，落款行用空格顶到右侧（单元格内无法混排对齐）
    reason = _s(app.get('apply_reason'))
    opinion = _s(app.get('village_opinion'))
    sign_pad = ' ' * 33
    _set(ws, 'B20', '%s\n\n%s%s' % (reason, sign_pad, APPLICANT_SIGN), wrap=True)
    _set(ws, 'B22', '%s\n%s%s' % (opinion, sign_pad, VILLAGE_SIGN), wrap=True)
    for coord in ('B20', 'B22'):
        ws[coord].alignment = Alignment(horizontal='left', vertical='bottom', wrap_text=True)

    # B:I 合并区总宽 98.375 字符（B/C/D/E/F/H=13、G=9.25、I=11.125），约 49 个汉字一行
    _autofit(ws, 20, 98.375, 25.0, min_height=25.0)
    _autofit(ws, 22, 98.375, 69.0, min_height=69.0)

    if len(members) > 5:
        _append_member_continuation(ws, members)


def _append_member_continuation(ws, members):
    """家庭成员超过 5 人时的续页块。

    模板表体 5..9 行是成员行，往下整体是合并好的固定格，插入行会破坏
    合并区（D11:I11、B22:I22、A10:A19 等），所以在备注之后另起一段
    “家庭成员（续）”续接表，样式沿用第 5 行单元格。
    """
    from copy import copy

    pool = ['B5', 'C5', 'D5', 'E5', 'F5', 'G5', 'H5', 'I5']
    start = 25  # 24 行留空一行，避免与备注贴在一起

    ws.row_dimensions[start].height = 24.0
    ws.merge_cells(start_row=start, start_column=2, end_row=start, end_column=9)
    title = ws.cell(row=start, column=2, value='家庭成员信息（续）')
    title.alignment = Alignment(horizontal='center', vertical='center')
    title_font = copy(ws['B4'].font)
    title_font.bold = True
    title.font = title_font
    for column in range(2, 10):
        ws.cell(row=start, column=column)._style = copy(ws['B4']._style)

    header_row = start + 1
    ws.row_dimensions[header_row].height = 25.0
    headers = {2: '姓名', 3: '年龄', 4: '与户主关系', 5: '身份证号', 7: '户口所在地'}
    for column in range(2, 10):
        cell = ws.cell(row=header_row, column=column, value=headers.get(column, ''))
        cell._style = copy(ws['B4']._style)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.merge_cells(start_row=header_row, start_column=5, end_row=header_row, end_column=6)
    ws.merge_cells(start_row=header_row, start_column=7, end_row=header_row, end_column=9)

    row = header_row
    for member in members[5:]:
        row += 1
        ws.row_dimensions[row].height = 24.0
        values = {
            2: _s(member.get('name')),
            3: _s(member.get('age')),
            4: _s(member.get('relation')),
            5: _s(member.get('id_card')),
            7: _s(member.get('hukou')),
        }
        for column in range(2, 10):
            cell = ws.cell(row=row, column=column, value=values.get(column, ''))
            cell._style = copy(ws['B5']._style)
            cell.alignment = Alignment(horizontal='center', vertical='center')
        ws.merge_cells(start_row=row, start_column=5, end_row=row, end_column=6)
        ws.merge_cells(start_row=row, start_column=7, end_row=row, end_column=9)

    ws.print_area = 'A1:I%d' % row
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    if ws.sheet_properties.pageSetUpPr is None:
        from openpyxl.worksheet.properties import PageSetupProperties
        ws.sheet_properties.pageSetUpPr = PageSetupProperties()
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _fill_approval(ws, app):
    _set(ws, 'C2', _s(app.get('owner_name')))
    _set(ws, 'E2', _s(app.get('owner_gender')))
    _set(ws, 'G2', _s(app.get('owner_id_card')))
    _set(ws, 'C3', _s(app.get('approval_address')) or _s(app.get('owner_hukou')))
    _set(ws, 'C4', _s(app.get('apply_reason')), wrap=True)
    _set(ws, 'C5', _area(app.get('approval_land_area')))
    _set(ws, 'G5', _area(app.get('approval_foundation_area')))
    _set(ws, 'C6', _s(app.get('approval_address')) or _s(app.get('owner_hukou')))
    _set(ws, 'C7', _four_to(app))
    _set(ws, 'C8', _four_from(app))
    _set(ws, 'G7', _tick(BUILD_TYPES, app.get('approval_build_type') or app.get('build_type'), '建房类型：'))
    _set(ws, 'C9', _tick(LAND_TYPES, app.get('approval_land_type') or app.get('land_type'), '', '    '))
    _set(ws, 'D11', _area(app.get('approval_house_floor_area')))
    _set(ws, 'F11', _s(app.get('approval_floors')))
    _set(ws, 'I11', _s(app.get('approval_height')))

    # 五个机构意见格只保留 (盖章) 与空白负责人/年月日，示例意见正文不再打印进表内
    # 行高保持模板的 75，不参与自动加高（剩余内容固定，加高会撑成两页）
    # 负责人落款换成加宽空档的版本，只改字间距、文案不动，留出手写位置
    # (盖章) 前面补空档，让它落在落款“月”字正上方，不贴单元格右边
    for row in (12, 13, 14, 15, 16):
        cell = ws['B%d' % row]
        value = str(cell.value or '')
        seal = value.find('(盖章)')
        if seal > 0:
            value = value[seal:]
        index = value.rfind('负责人：')
        if index >= 0:
            value = value[:index] + ' ' * 30 + APPROVAL_SIGN
        cell.value = ' ' * SEAL_LEFT_PAD + value
        cell.alignment = Alignment(horizontal='left', vertical='bottom', wrap_text=True)


def export_app_xlsx(app):
    """返回生成好的 xlsx 绝对路径，调用方负责清理临时目录。"""
    if app is None:
        raise ValueError('申请记录不存在')

    tmp_dir = tempfile.mkdtemp(prefix='hb_export_')
    out_name = '宅基地建房申请_%s_%s.xlsx' % (_s(app.get('owner_name')) or '未命名', _s(app.get('app_no')) or '')
    out_path = os.path.join(tmp_dir, out_name)
    shutil.copyfile(TEMPLATE, out_path)

    wb = load_workbook(out_path)
    apply_ws = wb.worksheets[0]
    approval_ws = wb.worksheets[1] if len(wb.worksheets) > 1 else None
    _fill_apply(apply_ws, app)
    if approval_ws is not None:
        _fill_approval(approval_ws, app)
    wb.save(out_path)
    return out_path









