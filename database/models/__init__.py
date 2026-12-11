"""SQLAlchemy 模型定义：导入即注册到 Base.metadata。"""

from .person import Person
from .student_education import StudentEducation
from .land_subsidy import LandSubsidy
from .pension_insurance import PensionInsurance
from .dibao_payment import DibaoPayment
from .tekun_payment import TekunPayment
from .education_history import EducationHistory
from .user import User
from .login_ip_lock import LoginIpLock
from .operation_log import OperationLog
from .token import Token
from .deleted_person import DeletedPerson
from .report_operation_log import ReportOperationLog
from .report_file import ReportFile
from .notification import Notification
from .age_notice_handled import AgeNoticeHandled
from .pending_correction_handled import PendingCorrectionHandled
from .house_build_app import HouseBuildApp, HouseBuildMember, HouseBuildPhoto
from .custom_report import CustomReport
