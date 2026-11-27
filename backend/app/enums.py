"""集中定义枚举与状态集合（字符串落库，便于阅读与核对）。"""
from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    CLERK = "clerk"          # 营业员
    NETWORK = "network"      # 网络办理员
    ADMIN = "admin"


class Reason(StrEnum):
    NORMAL_UPGRADE = "normal_upgrade"      # 正常换卡/升级，旧卡仍在手中
    TERMINAL_CHANGE = "terminal_change"  # 更换终端，需要兼容配置
    DAMAGED = "damaged"                   # 卡片损坏（旧卡可能不在手/不可用）
    LOST = "lost"                         # 报失：必须先挂失


class Strategy(StrEnum):
    PREPARE_FIRST = "prepare_first"  # 先备新配置再停旧：中断 T+3~T+4
    STOP_FIRST = "stop_first"        # 先停旧再备新：中断 T+1~T+4


class OrderStatus(StrEnum):
    SUBMITTED = "submitted"                       # 客户已提交，待营业受理/核验
    IDENTITY_FAILED = "identity_failed"
    PENDING_ASSIGNMENT = "pending_assignment"     # 身份通过，待分配卡
    CARD_ASSIGNED = "card_assigned"
    PREPARING = "preparing"                       # 配置制作中（2 分钟）
    PREPARE_FAILED = "prepare_failed"             # 新配置被拒/不兼容
    PREPARED = "prepared"                         # 未激活新配置就绪
    LOSS_REPORTING = "loss_reporting"
    LOSS_REPORTED = "loss_reported"               # 已挂失
    STOPPING_OLD = "stopping_old"
    STOP_OLD_UNKNOWN = "stop_old_unknown"         # 停旧指令结果未知
    OLD_STOPPED = "old_stopped"
    ENABLING_NEW = "enabling_new"
    ENABLE_REJECTED = "enable_rejected"           # 例如配置套餐版本过期
    ACTIVE_PENDING_CONFIRM = "active_pending_confirm"
    CONFIRMED = "confirmed"                       # 客户确认新卡实际可用
    SETTLED = "settled"                           # 已结清，流程完成
    CANCELLED = "cancelled"
    EXCHANGE_REQUESTED = "exchange_requested"     # 已启新后的受控退换中
    EXCHANGED = "exchanged"                       # 受控退换办结


# 仍在占用号码、不允许第二人同时办理的状态
OPEN_ORDER_STATUSES = {
    OrderStatus.SUBMITTED,
    OrderStatus.PENDING_ASSIGNMENT,
    OrderStatus.CARD_ASSIGNED,
    OrderStatus.PREPARING,
    OrderStatus.PREPARE_FAILED,
    OrderStatus.PREPARED,
    OrderStatus.LOSS_REPORTING,
    OrderStatus.LOSS_REPORTED,
    OrderStatus.STOPPING_OLD,
    OrderStatus.STOP_OLD_UNKNOWN,
    OrderStatus.OLD_STOPPED,
    OrderStatus.ENABLING_NEW,
    OrderStatus.ENABLE_REJECTED,
    OrderStatus.ACTIVE_PENDING_CONFIRM,
    OrderStatus.CONFIRMED,
    OrderStatus.EXCHANGE_REQUESTED,
}


class CardStatus(StrEnum):
    IN_STOCK = "in_stock"        # 虚构卡库可分配
    RESERVED = "reserved"        # 已分配/预留
    IN_USE = "in_use"            # 对应凭据已激活
    RETIRED = "retired"          # 换卡后旧卡已随旧凭据停用/作废
    RELEASED = "released"        # 异常后释放回库（仍可再分配）
    QUARANTINE = "quarantine"    # 问题卡隔离


class CredentialStatus(StrEnum):
    ACTIVE = "active"                    # 当前有效激活凭据（全局唯一约束）
    PREPARING = "preparing"
    PREPARED = "prepared"                # 制卡完成 = 未激活配置就绪
    PREPARE_REJECTED = "prepare_rejected"
    STOPPED = "stopped"                  # 旧凭据已停用
    LOSS_BLOCKED = "loss_blocked"        # 挂失停用
    RETURNED = "returned"                # 受控退换后停用/退回


class CommandKind(StrEnum):
    REPORT_LOSS = "report_loss"
    PREPARE_PROFILE = "prepare_profile"
    STOP_CREDENTIAL = "stop_credential"
    ENABLE_CREDENTIAL = "enable_credential"
    QUERY_COMMAND = "query_command"
    REFRESH_PROFILE = "refresh_profile"


class CommandStatus(StrEnum):
    QUEUED = "queued"          # 已创建，尚未下发
    SENT = "sent"              # 已发，等待回执
    SUCCEEDED = "succeeded"    # 成功
    REJECTED = "rejected"      # 被网络/适配器拒绝
    UNKNOWN = "unknown"        # 超时且未拿到回执，结果未知


class FaultMode(StrEnum):
    NORMAL = "normal"
    LOSE_RESPONSE = "lose_response"        # 执行成功但回执丢失 -> 未知
    REJECT_INCOMPATIBLE = "reject_incompatible"
    DELAY_RECEIPT = "delay_receipt"        # 回执晚到（按 delay_min 模拟）


class TaskStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    CANCELLED = "cancelled"


class TaskAssignee(StrEnum):
    CLERK = "clerk"
    NETWORK = "network"
    CUSTOMER = "customer"


class SettlementStatus(StrEnum):
    PENDING = "pending"
    PAID = "paid"


class ExchangeStatus(StrEnum):
    REQUESTED = "requested"
    APPROVED = "approved"
    COMPLETED = "completed"
    REJECTED = "rejected"


# ============================================================ 宽带移机（独立业务模型）

class BbPathCode(StrEnum):
    SHARED_REUSE = "P"      # 复用已验收公共入户通道：30 分钟 / 200 元
    DEDICATED = "Q"         # 新建独立通道（已获物业许可）：120 分钟 / 600 元


class BbOrderStatus(StrEnum):
    SUBMITTED = "submitted"                 # 客户提交迁址申请（未勘察）
    SURVEY_DRAFT = "survey_draft"           # 工勘草稿：只试排，不占资源
    RESOURCE_CONFLICT = "resource_conflict" # 施工确认时资源被占，退回重排
    CHANGE_REQUESTED = "change_requested"   # 施工不可穿通后已申请变更，待重新勘察
    CONSTRUCTING = "constructing"           # 施工中（已原子锁定完整路径）
    CONSTRUCTION_BLOCKED = "construction_blocked"  # 施工不可穿通，保留已做工程
    INSTALLED_READY = "installed_ready"     # 装机完成，测试就绪
    TEST_FAILED = "test_failed"             # 新线验收未通过，旧址服务不得停
    TEST_PASSED = "test_passed"             # 新线验收通过，待客户确认切换
    CUTOVER_CONFIRMED = "cutover_confirmed" # 客户确认切换，旧设备/旧端口待办
    COMPLETED = "completed"                 # 旧设备收验、旧端口拆除完成
    CANCELLED = "cancelled"


BB_OPEN_ORDER_STATUSES = {
    BbOrderStatus.SUBMITTED, BbOrderStatus.SURVEY_DRAFT,
    BbOrderStatus.RESOURCE_CONFLICT, BbOrderStatus.CHANGE_REQUESTED,
    BbOrderStatus.CONSTRUCTING, BbOrderStatus.CONSTRUCTION_BLOCKED,
    BbOrderStatus.INSTALLED_READY, BbOrderStatus.TEST_FAILED,
    BbOrderStatus.TEST_PASSED, BbOrderStatus.CUTOVER_CONFIRMED,
}


class BbResourceState(StrEnum):
    FREE = "free"                       # 可用（未被任何工单锁定/占用）
    RESERVED = "reserved"               # 施工确认已锁定（未验收）
    IN_SERVICE = "in_service"           # 已被正式线路占用
    PENDING_DISMANTLE = "pending_dismantle"  # 旧址：主线路已切换，待拆
    CONSUMED = "consumed"               # 已实际施工/取消后保留，需恢复才能释放
    RETIRED = "retired"                 # 已拆除/可重新分配
    FAULTY = "faulty"                   # 物理故障，不可用


class BbChannelKind(StrEnum):
    SHARED = "shared"                   # 已验收公共入户通道（有共享容量）
    DEDICATED = "dedicated"             # 按单新建独立通道


class BbChannelStatus(StrEnum):
    ACCEPTED = "accepted"               # 已验收，可复用
    PLANNED = "planned"                 # 规划中，需施工
    UNDER_CONSTRUCTION = "under_construction"
    IN_SERVICE = "in_service"
    RETIRED = "retired"


class BbPermitKind(StrEnum):
    CHANNEL_AUTHORIZATION = "channel_authorization"  # 通道使用授权（公共通道）
    PROPERTY_PERMIT = "property_permit"              # 物业许可（独立通道）
    CONSTRUCTION_PERMIT = "construction_permit"      # 工程备案/施工许可（独立通道）


class BbPermitStatus(StrEnum):
    REQUIRED = "required"
    REQUESTED = "requested"
    GRANTED = "granted"


class BbSurveyStatus(StrEnum):
    DRAFT = "draft"                     # 草稿：试排记录，不占端口
    USED = "used"                       # 已用于施工确认
    INVALIDATED = "invalidated"         # 重排/被替换
    CONFLICTED = "conflicted"           # 施工确认遇冲突


class BbWorkOrderStatus(StrEnum):
    STARTED = "started"
    FINISHED = "finished"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class BbWorkStepStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class BbTestStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


class BbChargeStatus(StrEnum):
    CANDIDATE = "candidate"    # 候选费用（未开工前）
    CONFIRMED = "confirmed"    # 已确认应收
    WAIVED = "waived"          # 未采用/不收取


class BbLineStatus(StrEnum):
    ACTIVE = "active"              # 正式在服（主线路）
    PROVISIONED = "provisioned"    # 新线已装，未验收
    TESTING_OK = "testing_ok"      # 测试通过，未切换
    TEST_FAILED = "test_failed"
    STOPPED = "stopped"            # 已停服务，资源待拆
    CANCELLED = "cancelled"
    DISMANTLED = "dismantled"


class BbChangeStatus(StrEnum):
    REQUESTED = "requested"
    APPLIED = "applied"
    REJECTED = "rejected"


class BbEquipmentStatus(StrEnum):
    AT_OLD_SITE = "at_old_site"
    RECOVERED = "recovered"
    MISSING = "missing"
    WRITTEN_OFF = "written_off"


class BbReceiptKind(StrEnum):
    CUTOVER = "cutover"
    TEST = "test"
    CONSTRUCTION = "construction"


class BbHolderType(StrEnum):
    RELOCATION = "relocation"
    MAINTENANCE = "maintenance"


class BbAllocStatus(StrEnum):
    TRIAL = "trial"          # 勘察试排：不占资源
    LOCKED = "locked"        # 施工确认锁定
    CONSUMED = "consumed"    # 实际已施工/取消后保留
    RELEASED = "released"


class BbTaskAssignee(StrEnum):
    """宽带移机待办的受理角色。"""

    CLERK = "clerk"          # 营业：工勘草稿/许可/变更
    NETWORK = "network"      # 装维：施工/测试/回收/拆旧端口
    CUSTOMER = "customer"    # 客户：确认切换
