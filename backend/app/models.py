"""数据库模型。

身份边界：客户(customers) / 号码(phone_numbers) / 实体卡(sim_cards) /
终端(terminals) / 激活凭据(credentials) 各有独立身份，不互相替代。

宽带移机（bb_* 表）是独立的业务模型：旧址线路、新址楼宇、入户通道、
孔位、端口、通道授权、工勘草稿、施工工单、装机测试、切换回执、设备回收。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class User(Base):
    __tablename__ = "ss_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password: Mapped[str] = mapped_column(String(128))  # 仅演练用明文/弱哈希
    display_name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("ss_customers.id"), nullable=True)
    contact: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Customer(Base):
    __tablename__ = "ss_customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    id_type: Mapped[str] = mapped_column(String(32), default="居民身份证(虚构)")
    id_number: Mapped[str] = mapped_column(String(64))  # 虚构证件号
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Plan(Base):
    __tablename__ = "ss_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    data_mb: Mapped[int] = mapped_column(Integer, default=0)
    voice_min: Mapped[int] = mapped_column(Integer, default=0)
    # 已确认的业务权限，例如 ["5G","VoLTE","国际漫游"]
    permissions: Mapped[list] = mapped_column(JSON, default=list)
    monthly_fee: Mapped[int] = mapped_column(Integer, default=0)  # 分/元？用元整数
    version: Mapped[int] = mapped_column(Integer, default=1)


class Terminal(Base):
    __tablename__ = "ss_terminals"

    id: Mapped[int] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(String(64), unique=True)
    brand: Mapped[str] = mapped_column(String(64))
    required_form_factor: Mapped[str] = mapped_column(String(16), default="nano")
    requires_5g: Mapped[bool] = mapped_column(Boolean, default=False)
    required_profile_type: Mapped[str] = mapped_column(String(32), default="universal_v2")


class PhoneNumber(Base):
    __tablename__ = "ss_phone_numbers"

    id: Mapped[int] = mapped_column(primary_key=True)
    msisdn: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("ss_customers.id"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("ss_plans.id"))
    plan_version: Mapped[int] = mapped_column(Integer, default=1)
    billing_cycle_day: Mapped[int] = mapped_column(Integer, default=1)  # 账期日，换卡不得改变
    service_status: Mapped[str] = mapped_column(String(24), default="in_service")

    # 本期已用权益（挂在号码/订阅上，不挂在卡或凭据上，换卡不得清零）
    cycle_data_used_mb: Mapped[int] = mapped_column(Integer, default=0)
    cycle_voice_used_min: Mapped[int] = mapped_column(Integer, default=0)
    benefits_used_count: Mapped[int] = mapped_column(Integer, default=0)

    plan: Mapped[Plan] = relationship()


class BenefitLedger(Base):
    """已使用权益流水：用于核对换卡前后已用权益不被重置。"""

    __tablename__ = "ss_benefit_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    number_id: Mapped[int] = mapped_column(ForeignKey("ss_phone_numbers.id"), index=True)
    benefit: Mapped[str] = mapped_column(String(48))
    amount: Mapped[int] = mapped_column(Integer, default=1)
    memo: Mapped[str] = mapped_column(String(128), default="")
    used_at_sim: Mapped[datetime] = mapped_column(DateTime)


class PlanChangeRequest(Base):
    """套餐变更：可在配置准备中获批，用来检验配置继承规则。"""

    __tablename__ = "ss_plan_change_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    number_id: Mapped[int] = mapped_column(ForeignKey("ss_phone_numbers.id"), index=True)
    from_plan_id: Mapped[int] = mapped_column(ForeignKey("ss_plans.id"))
    to_plan_id: Mapped[int] = mapped_column(ForeignKey("ss_plans.id"))
    status: Mapped[str] = mapped_column(String(16), default="requested")  # requested/approved/rejected
    requested_at_sim: Mapped[datetime] = mapped_column(DateTime)
    approved_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SimCard(Base):
    __tablename__ = "ss_sim_cards"

    id: Mapped[int] = mapped_column(primary_key=True)
    iccid: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    card_no: Mapped[str] = mapped_column(String(32), unique=True)  # 卡背面短号
    form_factor: Mapped[str] = mapped_column(String(16), default="nano")  # nano/micro/standard/esim
    network_gen: Mapped[str] = mapped_column(String(8), default="5G")      # 4G/5G
    profile_type: Mapped[str] = mapped_column(String(32), default="universal_v2")
    status: Mapped[str] = mapped_column(String(16), default="in_stock", index=True)
    # 当前被哪张订单预留/占用（不设强外键约束也可，这里显式记录）
    reserved_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock_batch: Mapped[str] = mapped_column(String(32), default="BATCH-DEFAULT")


class Credential(Base):
    """激活凭据：一个号码同一时刻至多一个 status='active'（见部分唯一索引）。"""

    __tablename__ = "ss_credentials"
    __table_args__ = (
        Index(
            "ux_ss_credentials_one_active",
            "number_id",
            unique=True,
            postgresql_where="status = 'active'",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    credential_code: Mapped[str] = mapped_column(String(64), unique=True)  # 虚构 IMSI/凭据号
    number_id: Mapped[int] = mapped_column(ForeignKey("ss_phone_numbers.id"), index=True)
    card_id: Mapped[int | None] = mapped_column(ForeignKey("ss_sim_cards.id"), nullable=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("ss_replace_orders.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), default="preparing", index=True)

    # 配置内容快照：必须继承已确认套餐与业务权限
    profile_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    profile_plan_version: Mapped[int] = mapped_column(Integer, default=1)
    profile_stale: Mapped[bool] = mapped_column(Boolean, default=False)

    original_enable_command_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    prepared_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    activated_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    stopped_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class IdentityVerification(Base):
    __tablename__ = "ss_identity_verifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("ss_replace_orders.id"), index=True)
    channel: Mapped[str] = mapped_column(String(32), default="证件+人脸(虚构适配器)")
    result: Mapped[str] = mapped_column(String(16), default="pending")  # pass/fail/pending
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    verified_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReplaceOrder(Base):
    __tablename__ = "ss_replace_orders"
    __table_args__ = (
        # 同一号码只允许存在一张“在办”换卡单的应用层兜底线索（部分唯一索引）。
        # 终态：settled/cancelled/exchanged。
        Index(
            "ux_ss_orders_one_open_per_number",
            "number_id",
            unique=True,
            postgresql_where="status NOT IN ('settled','cancelled','exchanged')",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    number_id: Mapped[int] = mapped_column(ForeignKey("ss_phone_numbers.id"), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("ss_customers.id"), index=True)
    terminal_id: Mapped[int | None] = mapped_column(ForeignKey("ss_terminals.id"), nullable=True)

    reason: Mapped[str] = mapped_column(String(24))
    old_card_in_hand: Mapped[bool] = mapped_column(Boolean, default=True)
    strategy: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(32), default="submitted", index=True)

    clerk_id: Mapped[int | None] = mapped_column(ForeignKey("ss_users.id"), nullable=True)
    network_operator_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assigned_card_id: Mapped[int | None] = mapped_column(ForeignKey("ss_sim_cards.id"), nullable=True)
    new_credential_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    old_credential_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 场景故障注入：{"stop_fault":"lose_response", ...}
    fault_flags: Mapped[dict] = mapped_column(JSON, default=dict)

    # 计划时间（模拟时刻）与相对 T0 的分钟偏移
    t0_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    planned: Mapped[dict] = mapped_column(JSON, default=dict)

    # 通信中断窗口
    outage_start_planned_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outage_end_planned_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outage_start_actual_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outage_end_actual_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # 客户确认的可用性探测结果
    activation_checks: Mapped[dict] = mapped_column(JSON, default=dict)
    confirmed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    failure_contact: Mapped[str | None] = mapped_column(Text, nullable=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class NetworkCommand(Base):
    __tablename__ = "ss_network_commands"

    id: Mapped[int] = mapped_column(primary_key=True)
    command_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("ss_replace_orders.id"), nullable=True, index=True)
    number_id: Mapped[int] = mapped_column(ForeignKey("ss_phone_numbers.id"), index=True)
    credential_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relates_to_id: Mapped[int | None] = mapped_column(ForeignKey("ss_network_commands.id"), nullable=True)

    kind: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)

    request_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    response_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    response_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    fault_mode: Mapped[str] = mapped_column(String(32), default="normal")
    receipt_delay_min: Mapped[int] = mapped_column(Integer, default=0)

    duration_min: Mapped[int] = mapped_column(Integer, default=1)  # 模拟处理时长
    attempt: Mapped[int] = mapped_column(Integer, default=0)

    queued_at_sim: Mapped[datetime] = mapped_column(DateTime)
    sent_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    estimated_complete_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    due_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    unknown_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # 适配器侧的“网络真实结果”，回执丢失时平台本地状态可能仍是 unknown
    adapter_outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    adapter_executed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CommandReceipt(Base):
    """回执流水（含迟到/重复回执），全部留痕。"""

    __tablename__ = "ss_command_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_no: Mapped[str] = mapped_column(String(48), unique=True)
    command_no: Mapped[str] = mapped_column(String(40), index=True)
    original_command_no: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(16))  # succeeded/rejected
    code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    received_at_sim: Mapped[datetime] = mapped_column(DateTime, index=True)
    applied: Mapped[bool] = mapped_column(Boolean, default=True)
    ignore_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ScheduledReceipt(Base):
    """适配器计划在未来模拟时刻投递的回执（用于“旧启用回执晚到”等）。"""

    __tablename__ = "ss_scheduled_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    deliver_at_sim: Mapped[datetime] = mapped_column(DateTime, index=True)
    command_no: Mapped[str] = mapped_column(String(40), index=True)
    original_command_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), default="succeeded")
    code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    delivered: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    delivered_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duplicate: Mapped[bool] = mapped_column(Boolean, default=False)


class TaskItem(Base):
    """各角色仍需办理的任务清单。"""

    __tablename__ = "ss_task_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("ss_replace_orders.id"), nullable=True, index=True)
    assignee_role: Mapped[str] = mapped_column(String(16), index=True)
    type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(128))
    detail: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    action_hint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    done_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Settlement(Base):
    __tablename__ = "ss_settlements"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("ss_replace_orders.id"), unique=True)
    amount: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    items: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    paid_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ExchangeCase(Base):
    """已启新后取消：只能走受控退换，不能一键恢复旧凭据。"""

    __tablename__ = "ss_exchange_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_no: Mapped[str] = mapped_column(String(32), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("ss_replace_orders.id"), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="requested")
    old_credential_restorable: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="旧凭据已停用，按受控退换流程处理，不做一键恢复。")
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    completed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SimClock(Base):
    """单行表：模拟时钟。所有预计/实际时刻都以它为准。"""

    __tablename__ = "ss_sim_clock"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    now_sim: Mapped[datetime] = mapped_column(DateTime)
    auto: Mapped[bool] = mapped_column(Boolean, default=False)
    seq: Mapped[int] = mapped_column(Integer, default=0)  # 单号序列


# ============================================================
# 宽带移机（Broadband Relocation）—— 独立业务模型
# 全部为虚构地址/楼宇/孔位/端口/通道授权，不依赖真实地图或运营商网络。
# 资源模型：旧址线路、新址楼宇、入户通道、孔位、端口、授权；孔位与端口是可锁定资源。
# ============================================================


class BbSite(Base):
    """虚构地址 + 楼宇（含孔位资源池编码）。"""

    __tablename__ = "bb_sites"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(16), default="old")  # old/new
    address: Mapped[str] = mapped_column(String(128))
    building: Mapped[str] = mapped_column(String(64))
    unit: Mapped[str] = mapped_column(String(32))
    access_note: Mapped[str] = mapped_column(Text, default="")


class BbLine(Base):
    """旧址宽带线路：主线路只应有一条 active；新旧线路允许并存测试。"""

    __tablename__ = "bb_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    line_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("ss_customers.id"), index=True)
    speed_mbps: Mapped[int] = mapped_column(Integer, default=1000)
    product: Mapped[str] = mapped_column(String(64), default="家庭宽带1000M")
    site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"))
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    access_hole_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    access_port_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)


class BbChannel(Base):
    """入户通道：已验收公共通道（有共享容量）或按单新建独立通道。"""

    __tablename__ = "bb_channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"), index=True)
    name: Mapped[str] = mapped_column(String(96))
    kind: Mapped[str] = mapped_column(String(16), default="shared")  # shared/dedicated
    status: Mapped[str] = mapped_column(String(24), default="accepted", index=True)
    capacity: Mapped[int] = mapped_column(Integer, default=1)   # 共享容量（户/线）
    used_capacity: Mapped[int] = mapped_column(Integer, default=0)  # 已占用（非本次可释放）
    scope_note: Mapped[str] = mapped_column(Text, default="")
    notify_parties: Mapped[list] = mapped_column(JSON, default=list)  # 需告知对象
    requires_property_permit: Mapped[bool] = mapped_column(Boolean, default=False)
    acceptance_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbHole(Base):
    """楼宇孔位（竖向/横向穿线孔），是可被施工锁定、占用的资源。"""

    __tablename__ = "bb_holes"

    id: Mapped[int] = mapped_column(primary_key=True)
    hole_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"), index=True)
    channel_id: Mapped[int | None] = mapped_column(ForeignKey("bb_channels.id"), nullable=True)
    floor_from: Mapped[str] = mapped_column(String(24), default="")
    floor_to: Mapped[str] = mapped_column(String(24), default="")
    position: Mapped[str] = mapped_column(String(96), default="")
    state: Mapped[str] = mapped_column(String(24), default="free", index=True)
    trial_holder: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occupied_by_order_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class BbPort(Base):
    """分光/配线端口：施工确认时与孔位一起原子锁定。"""

    __tablename__ = "bb_ports"

    id: Mapped[int] = mapped_column(primary_key=True)
    port_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"), index=True)
    channel_id: Mapped[int | None] = mapped_column(ForeignKey("bb_channels.id"), nullable=True)
    splitter: Mapped[str] = mapped_column(String(32), default="")
    position: Mapped[str] = mapped_column(String(96), default="")
    state: Mapped[str] = mapped_column(String(24), default="free", index=True)
    trial_holder: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occupied_by_order_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class BbAllocation(Base):
    """勘察试排 / 施工锁定的资源路径记录（trial 不占资源，locked 才真正占用）。"""

    __tablename__ = "bb_allocations"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    survey_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path_code: Mapped[str] = mapped_column(String(4))
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    holes: Mapped[list] = mapped_column(JSON, default=list)  # [hole_id,...] 按路径顺序
    ports: Mapped[list] = mapped_column(JSON, default=list)  # [port_id,...]
    status: Mapped[str] = mapped_column(String(16), default="trial")
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    locked_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    released_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class BbPermit(Base):
    """许可/授权动作，按路径与订单独立记录。"""

    __tablename__ = "bb_permits"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    path_code: Mapped[str] = mapped_column(String(4))
    kind: Mapped[str] = mapped_column(String(32))
    no: Mapped[str] = mapped_column(String(48), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="required")
    issuer: Mapped[str] = mapped_column(String(96), default="")
    scope: Mapped[str] = mapped_column(Text, default="")
    requested_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    granted_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbSurvey(Base):
    """工勘草稿：选择路径、列出孔位/端口、给出可解释理由；草稿不占端口。"""

    __tablename__ = "bb_surveys"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    path_code: Mapped[str] = mapped_column(String(4), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    chosen_reason: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    planned_duration_min: Mapped[int] = mapped_column(Integer, default=0)
    planned_fee: Mapped[int] = mapped_column(Integer, default=0)
    trial_conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    used_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    invalidated_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbWorkOrder(Base):
    """施工工单：与移机单一一对应（重新勘察后再版）。"""

    __tablename__ = "bb_work_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    work_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    path_code: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(16), default="started", index=True)
    stage_p1: Mapped[int] = mapped_column(Integer, default=0)  # 已施工分钟（分段失败时保留）
    stage_p2: Mapped[int] = mapped_column(Integer, default=0)
    total_min: Mapped[int] = mapped_column(Integer, default=0)
    started_at_sim: Mapped[datetime] = mapped_column(DateTime)
    finished_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    blocker_step: Mapped[str | None] = mapped_column(String(32), nullable=True)
    progress_note: Mapped[str] = mapped_column(Text, default="")
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_note: Mapped[str] = mapped_column(Text, default="")


class BbWorkStep(Base):
    """施工分段：按计划分钟推进，记录保留已做工程。"""

    __tablename__ = "bb_work_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("bb_work_orders.id"), index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    key: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(96))
    start_min: Mapped[int] = mapped_column(Integer)
    end_min: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    status_note: Mapped[str] = mapped_column(Text, default="")
    completed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbCharge(Base):
    """施工费用候选：勘察给出候选，施工确认后确认应收，未采用则豁免。"""

    __tablename__ = "bb_charges"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    path_code: Mapped[str] = mapped_column(String(4))
    candidate_amount: Mapped[int] = mapped_column(Integer, default=0)
    confirmed_amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="candidate")
    items: Mapped[list] = mapped_column(JSON, default=list)
    confirmed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbTest(Base):
    """新线装机验收测试：失败不得停旧址服务。"""

    __tablename__ = "bb_tests"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    test_no: Mapped[str] = mapped_column(String(40), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="failed")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    throughput_mbps: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    loss_pct: Mapped[int] = mapped_column(Integer, default=0)
    checks: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    old_line_still_active: Mapped[bool] = mapped_column(Boolean, default=True)
    tested_at_sim: Mapped[datetime] = mapped_column(DateTime)


class BbChangeCase(Base):
    """施工中不可穿通：保留实际已做工程，申请变更（不回写为未开工）。"""

    __tablename__ = "bb_change_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_no: Mapped[str] = mapped_column(String(32), unique=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    completed_min: Mapped[int] = mapped_column(Integer, default=0)  # 已实际施工分钟
    work_order_id: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="requested")
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    applied_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbEquipment(Base):
    """旧址客户侧设备：主线路切换后仍需回收/收验的一件件资产。"""

    __tablename__ = "bb_equipment"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    asset_no: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(96))
    location: Mapped[str] = mapped_column(String(96), default="旧址")
    status: Mapped[str] = mapped_column(String(24), default="at_old_site")
    recovered_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")


class BbCommand(Base):
    """宽带侧指令（通道授权/物业许可/施工/装机测试/切换/回收确认/拆旧端口）。"""

    __tablename__ = "bb_commands"

    id: Mapped[int] = mapped_column(primary_key=True)
    command_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("bb_reloc_orders.id"), index=True)
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="sent", index=True)
    path_code: Mapped[str] = mapped_column(String(4), default="")
    fault_mode: Mapped[str] = mapped_column(String(32), default="normal")
    request_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    response_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    response_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_min: Mapped[int] = mapped_column(Integer, default=1)
    sent_at_sim: Mapped[datetime] = mapped_column(DateTime)
    due_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbReceipt(Base):
    """宽带侧回执（含重复到达的切换回执，必须幂等）。"""

    __tablename__ = "bb_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_no: Mapped[str] = mapped_column(String(48), unique=True)
    command_no: Mapped[str] = mapped_column(String(40), index=True)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(24), default="cutover")
    outcome: Mapped[str] = mapped_column(String(16), default="succeeded")
    repeat_no: Mapped[int] = mapped_column(Integer, default=1)
    applied: Mapped[bool] = mapped_column(Boolean, default=True)
    ignore_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    received_at_sim: Mapped[datetime] = mapped_column(DateTime)


class BbTaskItem(Base):
    """宽带移机各角色待办（含切换后仍保留的旧设备/旧端口待办）。"""

    __tablename__ = "bb_task_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("bb_reloc_orders.id"), nullable=True, index=True)
    assignee_role: Mapped[str] = mapped_column(String(16), index=True)
    type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(160))
    detail: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open")
    action_hint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    done_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbHolder(Base):
    """非本移机单占用资源的记录（如维护工单占用孔位），用于制造真实冲突。"""

    __tablename__ = "bb_holders"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default="maintenance")
    holder_type: Mapped[str] = mapped_column(String(16), default="maintenance")  # relocation/maintenance
    order_no: Mapped[str] = mapped_column(String(32), unique=True)
    site_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    holes: Mapped[list] = mapped_column(JSON, default=list)
    ports: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(16), default="active")  # active/released
    occupies_capacity: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at_sim: Mapped[datetime] = mapped_column(DateTime)
    released_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BbRelocOrder(Base):
    """宽带移机单：编排旧址线路、新址资源、工勘、许可、施工、测试、切换与回收。"""

    __tablename__ = "bb_reloc_orders"
    __table_args__ = (
        # 同一客户同一时间只允许一张在办移机单（应用层 + 部分唯一索引兜底）
        Index(
            "ux_bb_reloc_one_open_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=(
                "status NOT IN ('completed','cancelled')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("ss_customers.id"), index=True)
    old_line_id: Mapped[int] = mapped_column(ForeignKey("bb_lines.id"))
    old_site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"))
    new_site_id: Mapped[int] = mapped_column(ForeignKey("bb_sites.id"))
    new_channel_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    path_code: Mapped[str | None] = mapped_column(String(4), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="submitted", index=True)

    desired_speed_mbps: Mapped[int] = mapped_column(Integer, default=1000)
    contact_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    fault_flags: Mapped[dict] = mapped_column(JSON, default=dict)

    survey_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    allocation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_line_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    charge_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    test_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change_case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    planned_start_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    planned_ready_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    construction_started_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    installed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    test_passed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    old_service_stopped_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cutover_confirmed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at_sim: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    failure_contact: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
