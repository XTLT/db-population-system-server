"""按 id 取一条建房申请（含成员），不存在返回 None。"""

from ..._base import get_session
from ...models.house_build_app import HouseBuildApp, HouseBuildMember
from .photo_store import list_photos
from .serialize_app import serialize_app
from .seq_sort import seq_key


def get_house_build_app(app_id):
    session = get_session()
    try:
        app = session.get(HouseBuildApp, app_id)
        if app is None:
            return None
        members = (
            session.query(HouseBuildMember)
            .filter(HouseBuildMember.app_id == app_id)
            .all()
        )
        # seq 是字符串，直接 order_by 会排成 1、10、11…2（成员超过 9 人时乱序），
        # 导出申请表成员顺序就错了，这里按数值排序。
        members.sort(key=lambda m: seq_key(m.seq))
        return serialize_app(app, members, list_photos(session, app_id))
    finally:
        session.close()
