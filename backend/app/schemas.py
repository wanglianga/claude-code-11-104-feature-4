"""请求体模型。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class OrderCreateIn(BaseModel):
    msisdn: str
    reason: str
    strategy: str | None = None  # 不传则按 reason / old_card_in_hand 决定
    old_card_in_hand: bool = True
    terminal_model: str | None = None
    remark: str | None = None
    # 演练故障注入：{"stop_fault":"lose_response", "prepare_fault":"reject_incompatible"}
    fault_flags: dict[str, Any] = Field(default_factory=dict)


class IdentityIn(BaseModel):
    id_number: str
    channel: str | None = None


class AssignCardIn(BaseModel):
    card_id: int | None = None
    card_no: str | None = None
    auto: bool = False


class TickIn(BaseModel):
    minutes: int = 1


class AutoIn(BaseModel):
    enabled: bool


class PlanChangeIn(BaseModel):
    msisdn: str
    to_plan_code: str = "PLAN_5G_299"
    approve: bool = True


class LateReceiptIn(BaseModel):
    msisdn: str
    delay_min: int = 2
    duplicate: bool = True


class FaultIn(BaseModel):
    fault_flags: dict[str, Any]


class ExchangeIn(BaseModel):
    reason: str = "客户在新卡激活后申请取消"


class SettleIn(BaseModel):
    channel: str = "虚构支付-话费账户"


# ---------------------------------------------------------------- 宽带移机

class BbRelocCreateIn(BaseModel):
    old_msisdn: str | None = None     # 营业/管理员：按客户号码定位
    customer_id: int | None = None
    old_line_no: str | None = None    # 不传则取该客户主线路
    new_site_code: str | None = None  # 新址编码，如 NEW-B1203
    new_site_id: int | None = None
    desired_speed_mbps: int | None = None
    contact_phone: str | None = None
    remark: str | None = None
    fault_flags: dict[str, Any] = Field(default_factory=dict)


class BbSurveyIn(BaseModel):
    path_code: str
    chosen_reason: str | None = None


class BbPermitIn(BaseModel):
    permit_id: int | None = None
    kind: str | None = None
    issuer: str | None = None


class BbConfirmConstructionIn(BaseModel):
    survey_id: int | None = None


class BbChangeIn(BaseModel):
    note: str | None = None


class BbCancelIn(BaseModel):
    reason: str | None = None


class BbCutoverIn(BaseModel):
    client_receipt_no: str | None = None


class BbRecoverIn(BaseModel):
    asset_nos: list[str] | None = None
    recovered_count: int | None = None   # 演示“少一件”：只回收前 N 件
    note: str | None = None


class BbScenarioOccupyIn(BaseModel):
    pass


class BbScenarioReleaseIn(BaseModel):
    order_no: str


class BbTestFailIn(BaseModel):
    fail: bool = True


class BbBlockStepIn(BaseModel):
    step_key: str | None = None
