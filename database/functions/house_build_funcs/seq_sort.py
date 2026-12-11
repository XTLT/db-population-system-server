"""成员 seq 排序键。

HouseBuildMember.seq 存的是字符串，直接按字符串排序会得到
1、10、11、12…2，成员超过 9 人时申请表成员顺序就乱了（2026-12-11）。
"""


def seq_key(value):
    text = '' if value is None else str(value).strip()
    return (0, int(text)) if text.isdigit() else (1, 0)