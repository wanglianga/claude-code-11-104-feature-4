"""宽带移机（Broadband Relocation）工作流与资源模型。

独立于号卡换卡：编排出「旧址线路 → 新址楼宇孔位/端口 → 通道授权 → 工勘 →
施工 → 装机测试 → 客户确认切换 → 旧设备回收/旧端口拆除」。

核心纪律（与题目约束一一对应）：

1. 勘察草稿（survey draft）只做试排（allocation status=trial），**绝不占用**
   孔位/端口；页面上的“可用”只代表试排当下可穿通。
2. 施工确认（confirm-construction）时，用数据库行锁 **原子锁定整条路径需要的
   全部孔位和端口**（holes + ports，全或无）；任一被占，整个事务回滚、退回重排
   （RESOURCE_CONFLICT），不允许只锁住半条路径。
3. 施工过程中发现不可穿通：保留已实际施工的分段（work step done + work order 进度），
   申请变更（BbChangeCase），**不回写为从未开工**。
4. 新线装机测试失败：旧址线路保持 active，**不得停旧服务**；可重试。
5. 客户确认切换（cutover）后：仅确认那条成为正式计费主线路（is_primary=True），
   旧址线路停服务但旧设备/旧端口分别留待办，不因切换自动释放。
6. 重复到达的切换回执幂等：只入账一次，后续 applied=false 留痕忽略。
7. 两条路径 P/Q 都满足同一新址带宽：差别只在等待、施工范围、共享资源、
   需通知对象与费用；不会“根据地址相同自动认为孔位与端口可用”。
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..enums import (
    BB_OPEN_ORDER_STATUSES,
    BbAllocStatus,
    BbChangeStatus,
    BbChannelKind,
    BbChannelStatus,
    BbChargeStatus,
    BbEquipmentStatus,
    BbLineStatus,
    BbOrderStatus,
    BbPathCode,
    BbPermitKind,
    BbPermitStatus,
    BbReceiptKind,
    BbResourceState,
    BbSurveyStatus,
    BbTaskAssignee,
    BbTestStatus,
    BbWorkOrderStatus,
    BbWorkStepStatus,
)
from ..models import (
    BbAllocation,
    BbChangeCase,
    BbChannel,
    BbCharge,
    BbCommand,
    BbEquipment,
    BbHolder,
    BbHole,
    BbLine,
    BbPermit,
    BbPort,
    BbReceipt,
    BbRelocOrder,
    BbSite,
    BbSurvey,
    BbTaskItem,
    BbTest,
    BbWorkOrder,
    BbWorkStep,
    Customer,
    PhoneNumber,
    User,
)
from .clock import gen_no, now_sim
from .errors import BadRequestError, ConflictError, NotFoundError, UnprocessableError

PATH_PROFILES = {
    BbPathCode.SHARED_REUSE.value: {
        "code": "P",
        "label": "复用已验收公共入户通道",
        "wait_min": 30,
        "fee": 200,
        "kind": BbChannelKind.SHARED.value,
        "shared_capacity": True,
        "scope": "沿已验收公共竖向通道穿线，仅更换分光箱端口并入户复核",
        "notify": ["楼宇物业前台", "公共通道维护组", "同通道在服邻户"],
        "pros": "等待短、费用低；公共通道已验收，无需新建工程许可",
        "cons": "占用公共通道共享容量；与邻户共用孔位段，需协调相关维护告知",
        "faults": "邻户施工/维护隔离会影响可用性",
    },
    BbPathCode.DEDICATED.value: {
        "code": "Q",
        "label": "新建独立入户通道",
        "wait_min": 120,
        "fee": 600,
        "kind": BbChannelKind.DEDICATED.value,
        "shared_capacity": False,
        "scope": "从外墙开孔、独立竖向通道至户内，新建工程并做物业许可与施工备案",
        "notify": ["楼宇物业工程部", "消防/弱电备案窗口"],
        "pros": "不占公共共享容量；少受邻户施工牵连，验收目标与 P 同等",
        "cons": "新增工程与许可动作多；等待约 2 小时、费用更高",
        "faults": "新建墙孔/竖井可能遇结构限制，需变更",
    },
}

# 两条路径都满足同一新址带宽；显式记录，避免“地址相同即自动可用”。
BANDWIDTH_OK = {BbPathCode.SHARED_REUSE.value: True, BbPathCode.DEDICATED.value: True}

MAX_SPEED = 1000


# ---------------------------------------------------------------- 路径定义

def path_definition(db: Session, order: BbRelocOrder, path_code: str) -> dict:
    """给定移机单与新址，返回该路径的候选通道/孔位/端口与费用、等待。

    可用性必须逐条核对孔位/端口，不能因为“同地址”就认为可用：
    - P 取新址内 kind=shared 且未满、已验收的通道；若容量已满则不可用。
    - Q 取新址内 kind=dedicated 的通道。

    候选资源只统计“能用于本路径新装”的孔位/端口：邻户既有孔/端口、维护占位
    等带 N 后缀或已被其他线路/维护工单占用的资源不计入本单候选，但会单独作为
    “通道内已占资源”在 compare 中展示，避免“地址相同即自动可用”。
    """
    new_site = db.get(BbSite, order.new_site_id)
    prof = PATH_PROFILES[path_code]
    kind = prof["kind"]
    channels = db.execute(
        select(BbChannel).where(BbChannel.site_id == new_site.id, BbChannel.kind == kind)
    ).scalars().all()
    channel = None
    for ch in channels:
        if kind == BbChannelKind.SHARED.value:
            if ch.status == BbChannelStatus.ACCEPTED.value and ch.used_capacity < ch.capacity:
                channel = ch
                break
        else:
            if ch.status in (BbChannelStatus.PLANNED.value, BbChannelStatus.ACCEPTED.value,
                             BbChannelStatus.IN_SERVICE.value):
                channel = ch
                break

    def _candidate(no: str) -> bool:
        # 邻户/维护占位资源使用 "-N1" 等后缀，不计入本单候选
        return "-N" not in no

    holes: list[BbHole] = []
    ports: list[BbPort] = []
    used_holes: list[BbHole] = []
    used_ports: list[BbPort] = []
    if channel is not None:
        all_holes = db.execute(
            select(BbHole).where(BbHole.channel_id == channel.id).order_by(BbHole.id)
        ).scalars().all()
        all_ports = db.execute(
            select(BbPort).where(BbPort.channel_id == channel.id).order_by(BbPort.id)
        ).scalars().all()
        for h in all_holes:
            (holes if _candidate(h.hole_no) else used_holes).append(h)
        for p in all_ports:
            (ports if _candidate(p.port_no) else used_ports).append(p)

    reasons: list[str] = []
    available = channel is not None
    if channel is None:
        reasons.append(f"新址 {new_site.address} 没有满足本路径（{prof['code']}）条件的通道")
        if kind == BbChannelKind.SHARED.value:
            reasons.append("公共通道容量已满/未验收，无法复用；地址相同不代表孔位与端口可用")
    elif kind == BbChannelKind.SHARED.value and channel.used_capacity >= channel.capacity:
        available = False
        reasons.append(
            f"公共通道 {channel.channel_no} 共享容量 {channel.used_capacity}/{channel.capacity} 已满")

    busy_holes = [h.hole_no for h in holes if h.state != BbResourceState.FREE.value]
    busy_ports = [p.port_no for p in ports if p.state != BbResourceState.FREE.value]
    if busy_holes:
        available = False
        reasons.append("孔位被占用/非空闲：" + "、".join(busy_holes))
    if busy_ports:
        available = False
        reasons.append("端口被占用/非空闲：" + "、".join(busy_ports))

    bandwidth_ok = BANDWIDTH_OK.get(path_code, False) and order.desired_speed_mbps <= MAX_SPEED
    if not bandwidth_ok:
        reasons.append(f"路径带宽不满足要求的 {order.desired_speed_mbps}M")

    return {
        "code": path_code,
        "profile": prof,
        "channel": channel,
        "holes": holes,
        "ports": ports,
        "used_holes": used_holes,
        "used_ports": used_ports,
        "available": available,
        "reasons": reasons,
        "busy_holes": busy_holes,
        "busy_ports": busy_ports,
        "bandwidth_ok": bandwidth_ok,
        "wait_min": prof["wait_min"],
        "fee": prof["fee"],
        "shared": prof["shared_capacity"],
        "notify": list(prof["notify"]),
        "scope": prof["scope"],
        "pros": prof["pros"],
        "cons": prof["cons"],
    }


def compare_paths(db: Session, order: BbRelocOrder) -> dict:
    """页面上的 P/Q 并排比较：等待、施工范围、共享资源、需通知对象、费用。"""
    new_site = db.get(BbSite, order.new_site_id)
    out = {}
    for code in (BbPathCode.SHARED_REUSE.value, BbPathCode.DEDICATED.value):
        d = path_definition(db, order, code)
        ch = d["channel"]
        out[code] = {
            "code": code,
            "label": d["profile"]["label"],
            "wait_min": d["wait_min"],
            "fee": d["fee"],
            "scope": d["scope"],
            "shared": d["shared"],
            "bandwidth_ok": d["bandwidth_ok"],
            "available": d["available"],
            "reasons": d["reasons"],
            "pros": d["pros"],
            "cons": d["cons"],
            "channel": ({
                "id": ch.id, "channel_no": ch.channel_no, "name": ch.name, "kind": ch.kind,
                "capacity": ch.capacity, "used_capacity": ch.used_capacity,
                "available_capacity": max(0, ch.capacity - ch.used_capacity),
            } if ch else None),
            "notify": list(ch.notify_parties or d["notify"]) if ch else d["notify"],
            "required_permits": required_permits_for(code),
            "holes": [{"id": h.id, "hole_no": h.hole_no, "position": h.position,
                       "state": h.state, "occupied_by_order_no": h.occupied_by_order_no}
                      for h in d["holes"]],
            "ports": [{"id": p.id, "port_no": p.port_no, "position": p.position,
                       "state": p.state, "occupied_by_order_no": p.occupied_by_order_no}
                      for p in d["ports"]],
            "channel_used_holes": [{"id": h.id, "hole_no": h.hole_no, "state": h.state,
                                    "occupied_by_order_no": h.occupied_by_order_no}
                                   for h in d["used_holes"]],
            "channel_used_ports": [{"id": p.id, "port_no": p.port_no, "state": p.state,
                                    "occupied_by_order_no": p.occupied_by_order_no}
                                   for p in d["used_ports"]],
        }
    return {
        "order_id": order.id,
        "new_site": new_site.address if new_site else None,
        "new_site_code": new_site.code if new_site else None,
        "desired_speed_mbps": order.desired_speed_mbps,
        "paths": out,
        "note": "两条路径均满足同一新址带宽、均有可取得的合法使用条件与同等验收目标；"
                "可用性只表示“试排当下”，施工确认时才原子锁定整条路径。",
    }


def required_permits_for(path_code: str) -> list[dict]:
    if path_code == BbPathCode.SHARED_REUSE.value:
        return [{"kind": BbPermitKind.CHANNEL_AUTHORIZATION.value,
                 "label": "公共通道使用授权", "issuer": "公共通道维护组"}]
    return [
        {"kind": BbPermitKind.PROPERTY_PERMIT.value, "label": "物业许可（新建通道）",
         "issuer": "楼宇物业工程部"},
        {"kind": BbPermitKind.CONSTRUCTION_PERMIT.value, "label": "施工备案（弱电/消防）",
         "issuer": "消防/弱电备案窗口"},
    ]


def _fee_item_name(path_code: str) -> str:
    return "公共通道复用工料费" if path_code == BbPathCode.SHARED_REUSE.value else "独立通道新建工程费"


# ---------------------------------------------------------------- 待办辅助（宽带独立表）

def bb_open_task(db: Session, *, order_id: int, assignee: str, type_: str,
                 title: str, detail: str = "", action_hint: str | None = None) -> BbTaskItem:
    t = BbTaskItem(order_id=order_id, assignee_role=assignee, type=type_, title=title,
                   detail=detail, status="open", action_hint=action_hint, created_at_sim=now_sim(db))
    db.add(t)
    db.flush()
    return t


def bb_complete_tasks(db: Session, *, order_id: int, types: list[str]) -> int:
    rows = db.query(BbTaskItem).filter(
        BbTaskItem.order_id == order_id,
        BbTaskItem.type.in_(types),
        BbTaskItem.status == "open",
    ).all()
    ts = now_sim(db)
    for t in rows:
        t.status = "done"
        t.done_at_sim = ts
    return len(rows)


def bb_cancel_tasks(db: Session, *, order_id: int, types: list[str]) -> int:
    rows = db.query(BbTaskItem).filter(
        BbTaskItem.order_id == order_id,
        BbTaskItem.type.in_(types),
        BbTaskItem.status == "open",
    ).all()
    ts = now_sim(db)
    for t in rows:
        t.status = "cancelled"
        t.done_at_sim = ts
    return len(rows)


# ---------------------------------------------------------------- 创建移机单

def create_reloc_order(db: Session, user: User, body) -> BbRelocOrder:
    order_no = gen_no(db, "BB")
    now = now_sim(db)

    customer = None
    if user is not None and user.role == "customer":
        customer = db.get(Customer, user.customer_id)
    else:
        if getattr(body, "customer_id", None):
            customer = db.get(Customer, body.customer_id)
        elif getattr(body, "old_msisdn", None):
            num = db.execute(
                select(PhoneNumber).where(PhoneNumber.msisdn == body.old_msisdn)
            ).scalar_one_or_none()
            if num:
                customer = db.get(Customer, num.customer_id)
    if customer is None:
        raise NotFoundError("CUSTOMER_NOT_FOUND", "找不到客户（请提供 customer_id 或 old_msisdn）")

    lines = db.execute(
        select(BbLine).where(BbLine.customer_id == customer.id,
                             BbLine.status == BbLineStatus.ACTIVE.value)
    ).scalars().all()
    old_line = None
    if getattr(body, "old_line_no", None):
        old_line = next((l for l in lines if l.line_no == body.old_line_no), None)
    elif lines:
        old_line = next((l for l in lines if l.is_primary), lines[0])
    if old_line is None:
        raise NotFoundError("OLD_LINE_NOT_FOUND", "该客户没有可搬迁的在用宽带线路")

    new_site = None
    if getattr(body, "new_site_code", None):
        new_site = db.execute(
            select(BbSite).where(BbSite.code == body.new_site_code)).scalar_one_or_none()
    elif getattr(body, "new_site_id", None):
        new_site = db.get(BbSite, body.new_site_id)
    if new_site is None or new_site.role != "new":
        raise NotFoundError("NEW_SITE_NOT_FOUND", "新址不存在或不是可迁入的新址（虚构资料）")

    existing = db.execute(
        select(BbRelocOrder).where(
            BbRelocOrder.customer_id == customer.id,
            BbRelocOrder.status.in_([s.value for s in BB_OPEN_ORDER_STATUSES]),
        )
    ).scalars().first()
    if existing is not None:
        raise ConflictError(
            "BB_ORDER_IN_PROGRESS",
            f"客户 {customer.name} 已有在办宽带移机单 {existing.order_no}"
            f"（状态 {existing.status}），请继续原单或等其办结。",
            {"existing_order_id": existing.id, "existing_order_no": existing.order_no},
        )

    order = BbRelocOrder(
        order_no=order_no, customer_id=customer.id,
        old_line_id=old_line.id, old_site_id=old_line.site_id,
        new_site_id=new_site.id, status=BbOrderStatus.SUBMITTED.value,
        desired_speed_mbps=getattr(body, "desired_speed_mbps", None) or old_line.speed_mbps,
        contact_phone=getattr(body, "contact_phone", None) or customer.contact_phone,
        remark=getattr(body, "remark", None),
        fault_flags=getattr(body, "fault_flags", None) or {},
        failure_contact=(
            f"营业：{settings.support_clerk}；装维：{settings.support_broadband}；"
            f"新址物业：{settings.support_property}；热线：{settings.support_hotline}"
        ),
    )
    db.add(order)
    db.flush()

    old_site = db.get(BbSite, order.old_site_id)
    for i, name in enumerate(["旧址光猫（ONU）", "旧址光猫电源适配器"], start=1):
        db.add(BbEquipment(
            order_id=order.id, asset_no=f"EQ-{order_no[-4:]}-{i:02d}",
            name=name, location=f"{old_site.building} 旧居",
            status=BbEquipmentStatus.AT_OLD_SITE.value,
        ))

    bb_open_task(
        db, assignee=BbTaskAssignee.CLERK.value, type_="bb_survey",
        title="新址工勘：选择 P/Q 路径并出勘察草稿",
        detail="草稿只试排不占端口；页面比较等待、施工范围、共享资源与需通知对象后再确认。",
        order_id=order.id, action_hint="bb_survey")
    db.flush()
    return order


# ---------------------------------------------------------------- 工勘草稿

def _default_reason(path_code: str) -> str:
    if path_code == BbPathCode.SHARED_REUSE.value:
        return ("新址公共竖向通道已验收且尚余共享名额，试排可穿通；"
                "复用等待约 30 分钟、费用 200 元，需向物业/通道维护/邻户告知。")
    return ("选择新建独立通道：不占公共共享容量、少受邻户施工牵连；"
            "等待约 120 分钟、费用 600 元，需取得物业许可与施工备案。")


def create_survey(db: Session, order: BbRelocOrder, path_code: str,
                  chosen_reason: str | None = None) -> BbSurvey:
    allowed = (BbOrderStatus.SUBMITTED.value, BbOrderStatus.RESOURCE_CONFLICT.value,
               BbOrderStatus.CHANGE_REQUESTED.value, BbOrderStatus.SURVEY_DRAFT.value)
    if order.status not in allowed:
        raise ConflictError(
            "BB_SURVEY_NOT_ALLOWED",
            f"状态 {order.status} 不允许新建勘察草稿（需已提交/资源冲突/变更后重排）。")
    if path_code not in (BbPathCode.SHARED_REUSE.value, BbPathCode.DEDICATED.value):
        raise BadRequestError("BAD_BB_PATH", f"未知路径 {path_code}（应为 P 或 Q）")
    now = now_sim(db)
    definition = path_definition(db, order, path_code)
    if definition["channel"] is None:
        raise UnprocessableError(
            "BB_PATH_UNAVAILABLE",
            "该路径在新址没有可用通道：" + "；".join(definition["reasons"]))
    # 直接判定整条路径不可用（如 C 区公共通道端口被邻户占）时也拒绝草稿
    if not definition["available"] and not definition["bandwidth_ok"]:
        raise UnprocessableError(
            "BB_PATH_UNAVAILABLE", "该路径试排不可用：" + "；".join(definition["reasons"]))

    for s in db.execute(select(BbSurvey).where(BbSurvey.order_id == order.id)).scalars().all():
        if s.status == BbSurveyStatus.DRAFT.value:
            s.status = BbSurveyStatus.INVALIDATED.value
            s.invalidated_at_sim = now
    for a in db.execute(select(BbAllocation).where(BbAllocation.order_id == order.id)).scalars().all():
        if a.status == BbAllocStatus.TRIAL.value:
            a.status = BbAllocStatus.RELEASED.value
            a.released_at_sim = now

    chosen = chosen_reason or _default_reason(path_code)
    survey = BbSurvey(
        order_id=order.id, path_code=path_code, status=BbSurveyStatus.DRAFT.value,
        chosen_reason=chosen,
        detail={
            "channel_no": definition["channel"].channel_no,
            "channel_name": definition["channel"].name,
            "holes": [h.hole_no for h in definition["holes"]],
            "ports": [p.port_no for p in definition["ports"]],
            "scope": definition["scope"],
            "notify": definition["notify"],
            "shared": definition["shared"],
            "available": definition["available"],
            "reasons": definition["reasons"],
            "bandwidth_ok": definition["bandwidth_ok"],
            "note": "试排记录不占用孔位/端口；施工确认时原子锁定整条路径。",
        },
        planned_duration_min=definition["wait_min"],
        planned_fee=definition["fee"],
        trial_conflict=not definition["available"],
        created_at_sim=now,
    )
    db.add(survey)
    db.flush()

    # 试排记录：status=trial，只写记录，绝不改 BbHole/BbPort 的 state
    alloc = BbAllocation(
        order_id=order.id, survey_id=survey.id, path_code=path_code,
        channel_id=definition["channel"].id,
        holes=[h.id for h in definition["holes"]],
        ports=[p.id for p in definition["ports"]],
        status=BbAllocStatus.TRIAL.value, created_at_sim=now,
        note="勘察试排：不占端口")
    db.add(alloc)
    db.flush()

    charge = BbCharge(
        order_id=order.id, path_code=path_code,
        candidate_amount=definition["fee"], confirmed_amount=0,
        status=BbChargeStatus.CANDIDATE.value,
        items=[{"name": _fee_item_name(path_code), "amount": definition["fee"]}])
    db.add(charge)
    db.flush()
    order.charge_id = charge.id

    _ensure_permits(db, order, path_code)
    order.path_code = path_code
    order.survey_id = survey.id
    order.new_channel_id = definition["channel"].id
    order.status = BbOrderStatus.SURVEY_DRAFT.value
    bb_complete_tasks(db, order_id=order.id, types=["bb_survey", "bb_resurvey"])
    bb_open_task(
        db, assignee=BbTaskAssignee.CLERK.value, type_="bb_permits",
        title="取得通道/许可确认，然后施工确认并锁定资源",
        detail="许可：" + "、".join(r["kind"] for r in required_permits_for(path_code)) +
               "。取得后执行“施工确认”：原子锁定整条路径孔位与端口，再生成施工工单。",
        order_id=order.id, action_hint="bb_permit")
    db.flush()
    return survey


def _ensure_permits(db: Session, order: BbRelocOrder, path_code: str) -> None:
    existing = db.execute(
        select(BbPermit).where(BbPermit.order_id == order.id, BbPermit.path_code == path_code)
    ).scalars().all()
    have = {p.kind for p in existing}
    for req in required_permits_for(path_code):
        if req["kind"] in have:
            continue
        db.add(BbPermit(
            order_id=order.id, path_code=path_code, kind=req["kind"],
            no=gen_no(db, "PM"), status=BbPermitStatus.REQUIRED.value,
            issuer=req["issuer"], scope=req["label"]))
    db.flush()


# ---------------------------------------------------------------- 许可确认

def grant_permit(db: Session, order: BbRelocOrder, permit_id: int | None = None,
                 kind: str | None = None, issuer: str | None = None) -> BbPermit:
    permits = db.execute(
        select(BbPermit).where(BbPermit.order_id == order.id,
                               BbPermit.path_code == (order.path_code or ""))
    ).scalars().all()
    if not permits:
        raise ConflictError("BB_NO_PERMIT", "本单当前路径没有待取得的许可，请先完成工勘草稿")
    target = None
    if permit_id:
        target = next((p for p in permits if p.id == permit_id), None)
    elif kind:
        target = next((p for p in permits if p.kind == kind), None)
    else:
        target = next((p for p in permits if p.status != BbPermitStatus.GRANTED.value), permits[0])
    if target is None:
        raise NotFoundError("BB_PERMIT_NOT_FOUND", "指定的许可不存在")
    if target.status == BbPermitStatus.GRANTED.value:
        return target
    now = now_sim(db)
    if target.requested_at_sim is None:
        target.requested_at_sim = now
    target.status = BbPermitStatus.GRANTED.value
    target.granted_at_sim = now
    if issuer:
        target.issuer = issuer
    db.flush()
    return target


def permits_status(db: Session, order: BbRelocOrder) -> dict:
    ps = db.execute(
        select(BbPermit).where(BbPermit.order_id == order.id,
                               BbPermit.path_code == (order.path_code or ""))
    ).scalars().all()
    return {
        "all_granted": bool(ps) and all(p.status == BbPermitStatus.GRANTED.value for p in ps),
        "permits": [{"id": p.id, "kind": p.kind, "label": p.scope, "status": p.status,
                     "issuer": p.issuer, "no": p.no,
                     "granted_at_sim": p.granted_at_sim.isoformat(sep=" ") if p.granted_at_sim else None}
                    for p in ps],
    }


# ---------------------------------------------------------------- 施工确认：原子锁定完整路径

def confirm_construction(db: Session, order: BbRelocOrder, user: User,
                         survey_id: int | None = None) -> dict:
    """原子锁定整条路径的孔位 + 端口；任一被占则整体回滚（抛错 -> 路由回滚）。"""
    if order.status not in (BbOrderStatus.SURVEY_DRAFT.value,
                            BbOrderStatus.RESOURCE_CONFLICT.value):
        raise ConflictError("BB_CONFIRM_NOT_ALLOWED",
                            f"状态 {order.status} 不允许施工确认（需先出勘察草稿）。")
    survey = db.get(BbSurvey, survey_id or order.survey_id)
    if survey is None or survey.order_id != order.id:
        raise NotFoundError("BB_SURVEY_NOT_FOUND", "勘察草稿不存在")
    if survey.status != BbSurveyStatus.DRAFT.value:
        raise ConflictError("BB_SURVEY_NOT_DRAFT",
                            f"勘察草稿状态 {survey.status} 不可用于施工确认，请重新勘察。")
    path_code = survey.path_code

    ps = permits_status(db, order)
    if not ps["all_granted"]:
        raise UnprocessableError(
            "BB_PERMITS_REQUIRED",
            "尚未取得全部通道/物业/施工许可，不能施工确认：" +
            "、".join(f"{p['label']}({p['status']})" for p in ps["permits"]
                     if p["status"] != "granted"))

    definition = path_definition(db, order, path_code)
    holes, ports = definition["holes"], definition["ports"]
    if not holes or not ports:
        raise UnprocessableError("BB_PATH_DEFINITION_EMPTY", "路径定义缺少孔位或端口，无法锁定")
    channel = definition["channel"]

    now = now_sim(db)
    if channel is not None and path_code == BbPathCode.SHARED_REUSE.value:
        if channel.used_capacity >= channel.capacity:
            _mark_conflict(db, order, survey, "公共通道共享容量已满")
            raise ConflictError(
                "RESOURCE_CONFLICT",
                f"施工确认失败：公共通道 {channel.channel_no} 共享容量 "
                f"{channel.used_capacity}/{channel.capacity} 已满，需等释放后重排。",
                {"channel_no": channel.channel_no})

    # 逐条 SELECT ... FOR UPDATE 整条路径（holes + ports，全或无）
    hole_rows = db.execute(
        select(BbHole).where(BbHole.id.in_([h.id for h in holes])).with_for_update()
    ).scalars().all()
    port_rows = db.execute(
        select(BbPort).where(BbPort.id.in_([p.id for p in ports])).with_for_update()
    ).scalars().all()
    bad_holes = [h.hole_no for h in hole_rows if h.state != BbResourceState.FREE.value]
    bad_ports = [p.port_no for p in port_rows if p.state != BbResourceState.FREE.value]
    missing = (len(hole_rows) != len(holes)) or (len(port_rows) != len(ports))
    if bad_holes or bad_ports or missing:
        detail = "；".join(([f"孔位 {x}" for x in bad_holes] + [f"端口 {x}" for x in bad_ports]
                            + (["路径资源缺失"] if missing else [])))
        _mark_conflict(db, order, survey, detail)
        raise ConflictError(
            "RESOURCE_CONFLICT",
            "施工确认失败：整条路径中至少一处已被占用，退回重排（未锁定半条路径）。",
            {"bad_holes": bad_holes, "bad_ports": bad_ports})

    # 全部可锁定：写 locked allocation + 更新资源状态（同一事务）
    for a in db.execute(select(BbAllocation).where(BbAllocation.order_id == order.id)).scalars().all():
        if a.status == BbAllocStatus.TRIAL.value:
            a.status = BbAllocStatus.RELEASED.value
            a.released_at_sim = now
    alloc = BbAllocation(
        order_id=order.id, survey_id=survey.id, path_code=path_code,
        channel_id=channel.id if channel else None,
        holes=[h.id for h in hole_rows], ports=[p.id for p in port_rows],
        status=BbAllocStatus.LOCKED.value,
        created_at_sim=now, locked_at_sim=now,
        note="施工确认：原子锁定完整路径")
    db.add(alloc)
    db.flush()
    for h in hole_rows:
        h.state = BbResourceState.RESERVED.value
        h.occupied_by_order_no = order.order_no
        h.trial_holder = None
    for p in port_rows:
        p.state = BbResourceState.RESERVED.value
        p.occupied_by_order_no = order.order_no
        p.trial_holder = None
    if channel is not None and path_code == BbPathCode.SHARED_REUSE.value:
        channel.used_capacity += 1

    charge = db.get(BbCharge, order.charge_id) if order.charge_id else None
    if charge is None or charge.path_code != path_code:
        charge = BbCharge(order_id=order.id, path_code=path_code,
                          candidate_amount=definition["fee"],
                          items=[{"name": _fee_item_name(path_code), "amount": definition["fee"]}])
        db.add(charge)
        order.charge_id = charge.id
    charge.confirmed_amount = definition["fee"]
    charge.status = BbChargeStatus.CONFIRMED.value
    charge.confirmed_at_sim = now

    survey.status = BbSurveyStatus.USED.value
    survey.used_at_sim = now
    order.survey_id = survey.id
    order.allocation_id = alloc.id

    work = _create_work_order(db, order, path_code, definition, now)
    order.status = BbOrderStatus.CONSTRUCTING.value
    order.construction_started_at_sim = now
    order.planned_ready_sim = now + timedelta(minutes=work.total_min)
    bb_complete_tasks(db, order_id=order.id, types=["bb_permits"])
    bb_open_task(
        db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_construct",
        title=f"施工工单 {work.work_no}：推进模拟钟完成穿线/成端/装机",
        detail=f"路径 {path_code} 计划 {work.total_min} 分钟；分段完成会落库，"
               f"不可穿通时保留已做工程并申请变更。",
        order_id=order.id, action_hint="bb_construct")
    db.flush()
    return {"allocation_id": alloc.id, "work_order_id": work.id,
            "total_min": work.total_min, "hole_ids": alloc.holes, "port_ids": alloc.ports,
            "charge": {"candidate": charge.candidate_amount,
                       "confirmed": charge.confirmed_amount,
                       "status": charge.status}}


def _mark_conflict(db: Session, order: BbRelocOrder, survey: BbSurvey, detail: str) -> None:
    """施工确认冲突：草稿置 conflicted、订单退回重排；不改资源 state（无半锁）。"""
    now = now_sim(db)
    survey.status = BbSurveyStatus.CONFLICTED.value
    survey.trial_conflict = True
    survey.detail = dict(survey.detail or {})
    survey.detail["conflict"] = detail
    survey.detail["conflict_at_sim"] = now.isoformat(sep=" ")
    order.status = BbOrderStatus.RESOURCE_CONFLICT.value
    bb_open_task(
        db, assignee=BbTaskAssignee.CLERK.value, type_="bb_resurvey",
        title="施工确认冲突：退回重排并重新起草勘察",
        detail=f"{detail}。资源未被半锁；请重新勘察（可选择另一条路径或等占用释放）。",
        order_id=order.id, action_hint="bb_survey")
    db.flush()


def _create_work_order(db: Session, order: BbRelocOrder, path_code: str,
                       definition: dict, now) -> BbWorkOrder:
    work_no = gen_no(db, "WO")
    total = definition["wait_min"]
    if path_code == BbPathCode.SHARED_REUSE.value:
        steps = [
            ("channel_reuse", "复核公共通道并穿线", 0, 12),
            ("splice", "分光箱端口成端/跳纤", 12, 22),
            ("in_home", "入户复核与光猫上电", 22, 30),
        ]
    else:
        steps = [
            ("outer_hole", "外墙开孔与结构复核", 0, 30),
            ("vertical", "独立竖向通道敷设", 30, 80),
            ("in_home", "户内成端与光猫安装", 80, 108),
            ("accept", "段内自检与清理", 108, 120),
        ]
    work = BbWorkOrder(
        work_no=work_no, order_id=order.id, path_code=path_code,
        status=BbWorkOrderStatus.STARTED.value, stage_p1=0, stage_p2=0,
        total_min=total, started_at_sim=now,
        channel_id=definition["channel"].id if definition["channel"] else None,
        progress_note=f"已按路径 {path_code} 原子锁定 {len(definition['holes'])} 孔位 / "
                      f"{len(definition['ports'])} 端口，开工。")
    db.add(work)
    db.flush()
    for i, (key, label, s, e) in enumerate(steps, start=1):
        db.add(BbWorkStep(
            work_order_id=work.id, order_id=order.id, seq=i,
            key=key, label=label, start_min=s, end_min=e,
            status=BbWorkStepStatus.PENDING.value))
    db.flush()
    order.work_order_id = work.id
    return work


# ---------------------------------------------------------------- 施工推进（由 tick 调用）

def advance_works(db: Session, now) -> list[dict]:
    """按模拟时钟推进施工分段；不可穿通时保留已做工程、阻塞并生成变更。"""
    events: list[dict] = []
    works = db.execute(
        select(BbWorkOrder).where(BbWorkOrder.status == BbWorkOrderStatus.STARTED.value)
    ).scalars().all()
    for work in works:
        order = db.get(BbRelocOrder, work.order_id)
        if order is None or order.status != BbOrderStatus.CONSTRUCTING.value:
            continue
        elapsed = int((now - work.started_at_sim).total_seconds() // 60)
        if order.construction_started_at_sim is None:
            order.construction_started_at_sim = work.started_at_sim
            order.planned_ready_sim = work.started_at_sim + timedelta(minutes=work.total_min)

        steps = db.execute(
            select(BbWorkStep).where(BbWorkStep.work_order_id == work.id).order_by(BbWorkStep.seq)
        ).scalars().all()
        blocked = False
        for st in steps:
            if st.status != BbWorkStepStatus.PENDING.value:
                continue
            if elapsed < st.end_min:
                break
            block_key = (order.fault_flags or {}).get("construct_block_step")
            if block_key and block_key == st.key:
                st.status = BbWorkStepStatus.FAILED.value
                st.status_note = "施工发现不可穿通（注入：结构/管线阻挡）"
                st.completed_at_sim = now
                done_min = max([x.end_min for x in steps
                                if x.status == BbWorkStepStatus.DONE.value] or [st.start_min])
                # 进度只保留“已实际完成”的分钟数；失败段本身不算已做工程
                work.stage_p1 = done_min
                work.stage_p2 = done_min
                work.status = BbWorkOrderStatus.BLOCKED.value
                work.blocker_step = st.key
                work.progress_note = (f"分段「{st.label}」不可穿通；已完成 {done_min} 分钟工程，"
                                      f"保留待变更（不回写为未开工）。")
                order.status = BbOrderStatus.CONSTRUCTION_BLOCKED.value
                _create_change_case(db, order, work, st, done_min, now)
                events.append({"type": "bb_construction_blocked", "order_id": order.id,
                               "work_no": work.work_no, "step": st.key, "done_min": done_min})
                blocked = True
                break
            st.status = BbWorkStepStatus.DONE.value
            st.completed_at_sim = now
            work.stage_p1 = st.start_min
            work.stage_p2 = st.end_min
            events.append({"type": "bb_step_done", "order_id": order.id,
                           "work_no": work.work_no, "step": st.key})
        if blocked:
            continue

        if all(s.status in (BbWorkStepStatus.DONE.value, BbWorkStepStatus.CANCELLED.value)
               for s in steps) and work.status == BbWorkOrderStatus.STARTED.value:
            work.status = BbWorkOrderStatus.FINISHED.value
            work.finished_at_sim = now
            work.stage_p1 = work.total_min
            work.stage_p2 = work.total_min
            work.progress_note = f"施工完成（{work.total_min} 分钟），装机就绪，待验收测试"
            order.status = BbOrderStatus.INSTALLED_READY.value
            order.installed_at_sim = now
            bb_complete_tasks(db, order_id=order.id, types=["bb_construct"])
            bb_open_task(
                db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_test",
                title="新线装机完成：运行验收测试（失败不得停旧址服务）",
                detail="测试通过后才可交客户确认切换；测试失败时旧址线路保持服务。",
                order_id=order.id, action_hint="bb_test")
            events.append({"type": "bb_installed", "order_id": order.id, "work_no": work.work_no})
    db.flush()
    return events


def _create_change_case(db: Session, order: BbRelocOrder, work: BbWorkOrder,
                        step: BbWorkStep, done_min: int, now) -> BbChangeCase:
    case = BbChangeCase(
        case_no=gen_no(db, "CHG"), order_id=order.id,
        reason=f"施工至分段「{step.label}」发现不可穿通：{step.status_note}",
        completed_min=done_min, work_order_id=work.id,
        status=BbChangeStatus.REQUESTED.value, created_at_sim=now)
    db.add(case)
    db.flush()
    order.change_case_id = case.id
    bb_open_task(
        db, assignee=BbTaskAssignee.CLERK.value, type_="bb_change",
        title="施工不可穿通：保留已做工程并申请变更",
        detail=f"已完成 {done_min} 分钟实际工程（不回写为未开工）。"
               f"请申请变更后重新勘察（可改走另一条路径）。",
        order_id=order.id, action_hint="bb_change")
    return case


# ---------------------------------------------------------------- 变更重排

def apply_change(db: Session, order: BbRelocOrder, user: User,
                 note_extra: str | None = None) -> dict:
    """施工不可穿通后：已做工程保留（work 保持 blocked、allocation 置 consumed），
    订单进入 change_requested，待重新勘察。"""
    case = db.get(BbChangeCase, order.change_case_id) if order.change_case_id else None
    if case is None or case.status != BbChangeStatus.REQUESTED.value:
        raise ConflictError("BB_CHANGE_NOT_OPEN", "没有待处理的施工变更单")
    if order.status != BbOrderStatus.CONSTRUCTION_BLOCKED.value:
        raise ConflictError("BB_CHANGE_NOT_BLOCKED", f"状态 {order.status} 无施工阻塞可变更")
    now = now_sim(db)
    case.status = BbChangeStatus.APPLIED.value
    case.applied_at_sim = now
    if note_extra:
        case.reason += f"；变更备注：{note_extra}"
    alloc = db.get(BbAllocation, order.allocation_id) if order.allocation_id else None
    if alloc:
        alloc.status = BbAllocStatus.CONSUMED.value
        alloc.note = (f"施工不可穿通：已完成 {case.completed_min} 分钟工程，"
                      f"资源保留（不回写为未开工）")
        # 已实际施工的孔位/端口保留为 consumed，不自动释放
        for hid in (alloc.holes or []):
            h = db.get(BbHole, hid)
            if h and h.occupied_by_order_no == order.order_no:
                h.state = BbResourceState.CONSUMED.value
                h.note = "施工不可穿通，已做工程保留"
        for pid in (alloc.ports or []):
            p = db.get(BbPort, pid)
            if p and p.occupied_by_order_no == order.order_no:
                p.state = BbResourceState.CONSUMED.value
                p.note = "施工不可穿通，已做工程保留"
    order.status = BbOrderStatus.CHANGE_REQUESTED.value
    for s in db.execute(select(BbSurvey).where(BbSurvey.order_id == order.id)).scalars().all():
        if s.status == BbSurveyStatus.DRAFT.value:
            s.status = BbSurveyStatus.INVALIDATED.value
            s.invalidated_at_sim = now
    bb_complete_tasks(db, order_id=order.id, types=["bb_change"])
    bb_open_task(
        db, assignee=BbTaskAssignee.CLERK.value, type_="bb_survey",
        title="变更已应用：重新勘察并选择新路径",
        detail="已施工工程已保留，重新勘察只追加后续分段；不得回写为从未开工。",
        order_id=order.id, action_hint="bb_survey")
    db.flush()
    return {"case_no": case.case_no, "status": case.status,
            "completed_min": case.completed_min, "work_order_id": case.work_order_id,
            "work_status": db.get(BbWorkOrder, case.work_order_id).status}


# ---------------------------------------------------------------- 装机测试

def _ensure_new_line(db: Session, order: BbRelocOrder, now) -> BbLine:
    if order.new_line_id:
        line = db.get(BbLine, order.new_line_id)
        if line:
            return line
    alloc = db.get(BbAllocation, order.allocation_id) if order.allocation_id else None
    holes = alloc.holes if alloc else []
    ports = alloc.ports if alloc else []
    line = BbLine(
        line_no=gen_no(db, "BBN"), customer_id=order.customer_id,
        speed_mbps=order.desired_speed_mbps, product="家庭宽带1000M（迁址新线）",
        site_id=order.new_site_id, status=BbLineStatus.PROVISIONED.value,
        is_primary=False,  # 测试阶段不是主线路
        access_hole_id=holes[0] if holes else None,
        access_port_id=ports[0] if ports else None,
        created_at_sim=now)
    db.add(line)
    db.flush()
    order.new_line_id = line.id
    return line


def run_test(db: Session, order: BbRelocOrder, user: User) -> BbTest:
    if order.status not in (BbOrderStatus.INSTALLED_READY.value, BbOrderStatus.TEST_FAILED.value):
        raise ConflictError("BB_TEST_NOT_ALLOWED",
                            f"状态 {order.status} 不允许验收测试（需已装机就绪）。")
    now = now_sim(db)
    attempt = db.query(BbTest).filter_by(order_id=order.id).count() + 1
    fail = (order.fault_flags or {}).get("test_fail") is True

    if fail:
        test = BbTest(
            order_id=order.id, test_no=gen_no(db, "TST"),
            status=BbTestStatus.FAILED.value, attempt=attempt,
            throughput_mbps=30, latency_ms=48, loss_pct=2,
            checks={"throughput": {"ok": False, "detail": "实测 30M 远低于要求 1000M（虚构：分光箱跳纤错误）"},
                    "latency": {"ok": True, "detail": "48ms（偏高）"},
                    "packet_loss": {"ok": False, "detail": "2% 丢包超过 0.1% 阈值"},
                    "stability": {"ok": False, "detail": "连续 3 次中断"}},
            reason="新线验收未通过：带宽/丢包不达标（注入故障）",
            old_line_still_active=True, tested_at_sim=now)
        db.add(test)
        db.flush()
        order.test_id = test.id
        order.status = BbOrderStatus.TEST_FAILED.value
        new_line = _ensure_new_line(db, order, now)
        new_line.status = BbLineStatus.TEST_FAILED.value
        new_line.is_primary = False
        old_line = db.get(BbLine, order.old_line_id)
        # 未通过测试绝不允许停掉旧址服务
        old_line.status = BbLineStatus.ACTIVE.value
        old_line.is_primary = True
        bb_open_task(
            db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_retest",
            title="新线验收失败：旧址服务保持，修复后可重测",
            detail="旧址主线路仍 active，不得停旧；新线需排查跳纤/成端后重新测试。",
            order_id=order.id, action_hint="bb_test")
        db.flush()
        return test

    test = BbTest(
        order_id=order.id, test_no=gen_no(db, "TST"),
        status=BbTestStatus.PASSED.value, attempt=attempt,
        throughput_mbps=1180, latency_ms=6, loss_pct=0,
        checks={"throughput": {"ok": True, "detail": "实测 1180Mbps ≥ 1000M"},
                "latency": {"ok": True, "detail": "6ms"},
                "packet_loss": {"ok": True, "detail": "0.00%"},
                "stability": {"ok": True, "detail": "连续 24 次无中断"}},
        reason="新线验收通过（P/Q 同等验收目标）",
        old_line_still_active=True, tested_at_sim=now)
    db.add(test)
    db.flush()
    order.test_id = test.id
    order.status = BbOrderStatus.TEST_PASSED.value
    order.test_passed_at_sim = now
    new_line = _ensure_new_line(db, order, now)
    new_line.status = BbLineStatus.TESTING_OK.value
    # 新旧线路允许并存测试；旧址仍 active、仍是正式计费主线路
    old_line = db.get(BbLine, order.old_line_id)
    old_line.status = BbLineStatus.ACTIVE.value
    old_line.is_primary = True
    bb_complete_tasks(db, order_id=order.id, types=["bb_test", "bb_retest"])
    bb_open_task(
        db, assignee=BbTaskAssignee.CUSTOMER.value, type_="bb_cutover",
        title="新线测试通过，请客户确认切换",
        detail="确认前旧址仍是正式计费主线路；确认切换后旧设备/旧端口各留待办。",
        order_id=order.id, action_hint="bb_cutover")
    db.flush()
    return test


# ---------------------------------------------------------------- 客户确认切换（含重复回执幂等）

def _count_cutover_receipts(db: Session, order: BbRelocOrder) -> int:
    return db.query(BbReceipt).filter_by(order_id=order.id, kind=BbReceiptKind.CUTOVER.value).count()


def confirm_cutover(db: Session, order: BbRelocOrder, user: User | None,
                    client_receipt_no: str | None = None, duplicate: bool = False) -> dict:
    if order.status not in (BbOrderStatus.TEST_PASSED.value,
                            BbOrderStatus.CUTOVER_CONFIRMED.value):
        raise ConflictError(
            "BB_CUTOVER_NOT_ALLOWED",
            f"状态 {order.status} 不允许客户确认切换（必须新线测试通过）。")
    now = now_sim(db)
    if order.status == BbOrderStatus.CUTOVER_CONFIRMED.value:
        # 重复到达的切换回执：幂等 —— 只入账一次，后续 applied=false 留痕
        rcp = BbReceipt(
            receipt_no=gen_no(db, "BRCP"), command_no=f"CUT-{order.order_no}",
            order_id=order.id, kind=BbReceiptKind.CUTOVER.value, outcome="succeeded",
            repeat_no=_count_cutover_receipts(db, order) + 1,
            applied=False, ignore_reason="duplicate_cutover_receipt_ignored",
            message="切换回执重复到达：已确认过切换，此处仅留痕不入账",
            raw={"duplicate": True, "client_receipt_no": client_receipt_no},
            received_at_sim=now)
        db.add(rcp)
        db.flush()
        new_line = db.get(BbLine, order.new_line_id) if order.new_line_id else None
        return {"idempotent": True, "receipt_no": rcp.receipt_no,
                "receipt_count": _count_cutover_receipts(db, order),
                "primary_line_no": new_line.line_no if new_line else None,
                "old_line_status": db.get(BbLine, order.old_line_id).status}

    new_line = db.get(BbLine, order.new_line_id) if order.new_line_id else None
    if new_line is None:
        raise ConflictError("BB_NEW_LINE_MISSING", "缺少新线，无法切换")
    old_line = db.get(BbLine, order.old_line_id)

    cmd = BbCommand(
        command_no=gen_no(db, "BCMD"), order_id=order.id,
        work_order_id=order.work_order_id, kind="cutover", status="succeeded",
        path_code=order.path_code or "",
        request_payload={"client_receipt_no": client_receipt_no},
        duration_min=0, sent_at_sim=now, due_at_sim=now, completed_at_sim=now,
        response_code="0", response_message="客户确认切换成功")
    db.add(cmd)
    db.flush()

    new_line.status = BbLineStatus.ACTIVE.value
    new_line.is_primary = True
    old_line.status = BbLineStatus.STOPPED.value
    old_line.is_primary = False
    order.old_service_stopped_at_sim = now
    order.cutover_confirmed_at_sim = now
    order.status = BbOrderStatus.CUTOVER_CONFIRMED.value

    old_port = db.get(BbPort, old_line.access_port_id) if old_line.access_port_id else None
    old_hole = db.get(BbHole, old_line.access_hole_id) if old_line.access_hole_id else None
    if old_port and old_port.state == BbResourceState.IN_SERVICE.value:
        old_port.state = BbResourceState.PENDING_DISMANTLE.value
        old_port.note = "主线路已切换，旧端口待确认拆除"
    if old_hole and old_hole.state == BbResourceState.IN_SERVICE.value:
        old_hole.state = BbResourceState.PENDING_DISMANTLE.value

    db.add(BbReceipt(
        receipt_no=gen_no(db, "BRCP"), command_no=cmd.command_no, order_id=order.id,
        kind=BbReceiptKind.CUTOVER.value, outcome="succeeded", repeat_no=1,
        applied=True, message="切换回执已入账（仅此一次）",
        raw={"client_receipt_no": client_receipt_no}, received_at_sim=now))

    bb_complete_tasks(db, order_id=order.id, types=["bb_cutover"])
    # 旧设备与旧端口分别留待办，不因主线路已切换而一并释放
    bb_open_task(
        db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_recover_equipment",
        title="回收旧址设备并逐件收验",
        detail="主线路已切换，但旧光猫/电源仍需上门回收收验；少一件则留缺件待办。",
        order_id=order.id, action_hint="bb_recover")
    bb_open_task(
        db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_dismantle_port",
        title="确认拆除旧址端口",
        detail="旧端口仍占旧址资源，需现场确认拆除后才能置 retired；不得随切换自动释放。",
        order_id=order.id, action_hint="bb_dismantle")
    db.flush()
    return {"idempotent": False, "receipt_count": 1,
            "primary_line_no": new_line.line_no, "old_line_status": old_line.status}


# ---------------------------------------------------------------- 设备回收 / 端口拆除

def recover_equipment(db: Session, order: BbRelocOrder, user: User,
                      asset_nos: list[str] | None = None,
                      recovered_count: int | None = None,
                      note: str | None = None) -> dict:
    if order.status not in (BbOrderStatus.CUTOVER_CONFIRMED.value, BbOrderStatus.COMPLETED.value):
        raise ConflictError("BB_RECOVER_NOT_ALLOWED",
                            f"状态 {order.status} 不允许设备回收（需客户已确认切换）。")
    eqs = db.execute(select(BbEquipment).where(BbEquipment.order_id == order.id)).scalars().all()
    now = now_sim(db)
    if asset_nos:
        wanted = set(asset_nos)
        targets = [e for e in eqs if e.asset_no in wanted]
    elif recovered_count is not None:
        targets = eqs[:max(0, recovered_count)]
    else:
        targets = [e for e in eqs if e.status == BbEquipmentStatus.AT_OLD_SITE.value]
    for e in targets:
        if e.status == BbEquipmentStatus.RECOVERED.value:
            continue
        e.status = BbEquipmentStatus.RECOVERED.value
        e.recovered_at_sim = now
        if note:
            e.note = note
    missing = [e for e in eqs if e.status != BbEquipmentStatus.RECOVERED.value]
    if missing:
        for e in missing:
            if e.status == BbEquipmentStatus.AT_OLD_SITE.value:
                e.status = BbEquipmentStatus.MISSING.value
                e.note = e.note or "回收时未收到该件（缺件）"
        bb_open_task(
            db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_equipment_shortfall",
            title=f"旧设备少 {len(missing)} 件：留缺件待办继续追缴",
            detail="回收清单缺件：" + "、".join(f"{e.name}({e.asset_no})" for e in missing) +
                   "。缺件不阻塞主线路计费，但必须保留待办。",
            order_id=order.id, action_hint="bb_recover")
    else:
        bb_complete_tasks(db, order_id=order.id,
                          types=["bb_recover_equipment", "bb_equipment_shortfall"])
    db.flush()
    _maybe_complete(db, order, now)
    return {"recovered": [e.asset_no for e in eqs if e.status == BbEquipmentStatus.RECOVERED.value],
            "missing": [{"asset_no": e.asset_no, "name": e.name} for e in missing],
            "equipment": [{"asset_no": e.asset_no, "name": e.name, "status": e.status,
                           "recovered_at_sim": e.recovered_at_sim.isoformat(sep=" ")
                           if e.recovered_at_sim else None} for e in eqs],
            "order_status": order.status}


def dismantle_old_port(db: Session, order: BbRelocOrder, user: User) -> dict:
    if order.status not in (BbOrderStatus.CUTOVER_CONFIRMED.value, BbOrderStatus.COMPLETED.value):
        raise ConflictError("BB_DISMANTLE_NOT_ALLOWED",
                            f"状态 {order.status} 不允许拆除旧端口（需客户已确认切换）。")
    old_line = db.get(BbLine, order.old_line_id)
    now = now_sim(db)
    old_port = db.get(BbPort, old_line.access_port_id) if old_line.access_port_id else None
    old_hole = db.get(BbHole, old_line.access_hole_id) if old_line.access_hole_id else None
    if old_port and old_port.state != BbResourceState.RETIRED.value:
        old_port.state = BbResourceState.RETIRED.value
        old_port.occupied_by_order_no = None
        old_port.note = "旧址端口已现场确认拆除"
    if old_hole and old_hole.state != BbResourceState.RETIRED.value:
        old_hole.state = BbResourceState.RETIRED.value
        old_hole.occupied_by_order_no = None
    old_line.status = BbLineStatus.DISMANTLED.value
    bb_complete_tasks(db, order_id=order.id, types=["bb_dismantle_port"])
    db.flush()
    _maybe_complete(db, order, now)
    return {"old_port_no": old_port.port_no if old_port else None,
            "old_port_state": old_port.state if old_port else None,
            "old_line_status": old_line.status,
            "order_status": order.status}


def _maybe_complete(db: Session, order: BbRelocOrder, now) -> None:
    """旧设备全部收验（或核销）且旧端口已拆才可完成；否则保持 cutover_confirmed。"""
    if order.status != BbOrderStatus.CUTOVER_CONFIRMED.value:
        return
    eqs = db.execute(select(BbEquipment).where(BbEquipment.order_id == order.id)).scalars().all()
    eq_done = all(e.status in (BbEquipmentStatus.RECOVERED.value,
                               BbEquipmentStatus.WRITTEN_OFF.value) for e in eqs)
    open_dismantle = db.query(BbTaskItem).filter_by(
        order_id=order.id, type="bb_dismantle_port", status="open").count()
    if eq_done and open_dismantle == 0:
        order.status = BbOrderStatus.COMPLETED.value
        order.completed_at_sim = now
        db.flush()


# ---------------------------------------------------------------- 取消（已施工保留已做工程）

def _alloc_holds_capacity(alloc: BbAllocation | None) -> bool:
    return alloc is not None and alloc.status == BbAllocStatus.CONSUMED.value and alloc.locked_at_sim is not None


def cancel_reloc(db: Session, order: BbRelocOrder, reason: str | None, user: User) -> dict:
    if order.status in (BbOrderStatus.COMPLETED.value, BbOrderStatus.CANCELLED.value):
        raise ConflictError("BB_CANCEL_NOT_ALLOWED", f"订单状态 {order.status} 已是终态")
    if order.status == BbOrderStatus.CUTOVER_CONFIRMED.value:
        raise ConflictError(
            "BB_CANCEL_AFTER_CUTOVER",
            "客户已确认切换、旧址已停服务：不能再取消移机单。"
            "如需恢复旧址，请走新单并按新址回收/旧资源恢复流程处理。",
        )
    now = now_sim(db)
    started_states = (
        BbOrderStatus.CONSTRUCTING.value, BbOrderStatus.CONSTRUCTION_BLOCKED.value,
        BbOrderStatus.INSTALLED_READY.value, BbOrderStatus.TEST_FAILED.value,
        BbOrderStatus.TEST_PASSED.value, BbOrderStatus.CHANGE_REQUESTED.value,
    )
    was_constructing = order.status in started_states
    work = db.get(BbWorkOrder, order.work_order_id) if order.work_order_id else None
    completed_min = 0
    if work is not None:
        steps = db.execute(select(BbWorkStep).where(BbWorkStep.work_order_id == work.id)).scalars().all()
        completed_min = max([s.end_min for s in steps
                             if s.status == BbWorkStepStatus.DONE.value] or [0])
        if work.status != BbWorkOrderStatus.FINISHED.value:
            work.status = BbWorkOrderStatus.CANCELLED.value
        work.cancel_note = (f"客户取消（{reason or '未说明'}）：已完成 {completed_min} 分钟工程保留，"
                            f"不回写为未开工")
        work.progress_note = work.cancel_note
        for s in steps:
            if s.status == BbWorkStepStatus.PENDING.value:
                s.status = BbWorkStepStatus.CANCELLED.value
                s.status_note = "订单取消：该分段未开工"
            elif s.status == BbWorkStepStatus.DONE.value:
                s.status_note = s.status_note or "已实际完成（取消后保留）"

    alloc = db.get(BbAllocation, order.allocation_id) if order.allocation_id else None
    if alloc is not None:
        # 仅试排（trial）取消：草稿本不占资源 -> released；已锁定则转 consumed（保留已做工程）
        if alloc.status == BbAllocStatus.TRIAL.value:
            alloc.status = BbAllocStatus.RELEASED.value
        elif alloc.status == BbAllocStatus.LOCKED.value:
            alloc.status = BbAllocStatus.CONSUMED.value
        alloc.released_at_sim = now
        alloc.note = (alloc.note + "；" if alloc.note else "") + \
            f"订单取消：已完成 {completed_min} 分钟工程，资源保留待人工处置"

    if was_constructing and completed_min > 0:
        # 已锁定/实际施工的资源置 consumed（保留实际工程痕迹，不自动释放）
        for hid in (alloc.holes if alloc else []):
            h = db.get(BbHole, hid)
            if (h and h.occupied_by_order_no == order.order_no
                    and h.state == BbResourceState.RESERVED.value):
                h.state = BbResourceState.CONSUMED.value
                h.note = "订单取消但已实际施工，保留待恢复/复用评估"
        for pid in (alloc.ports if alloc else []):
            p = db.get(BbPort, pid)
            if (p and p.occupied_by_order_no == order.order_no
                    and p.state == BbResourceState.RESERVED.value):
                p.state = BbResourceState.CONSUMED.value
                p.note = "订单取消但已实际施工，保留待恢复/复用评估"
    else:
        # 未开工（仅草稿/许可阶段）取消：trial 不占资源，锁定的可安全释放
        for hid in (alloc.holes if alloc else []):
            h = db.get(BbHole, hid)
            if h and h.occupied_by_order_no == order.order_no:
                h.state = BbResourceState.FREE.value
                h.occupied_by_order_no = None
        for pid in (alloc.ports if alloc else []):
            p = db.get(BbPort, pid)
            if p and p.occupied_by_order_no == order.order_no:
                p.state = BbResourceState.FREE.value
                p.occupied_by_order_no = None
        if alloc and alloc.status == BbAllocStatus.LOCKED.value:
            alloc.status = BbAllocStatus.RELEASED.value

    # 旧址服务不受取消影响：新线未切换，旧址必须仍是主线路
    old_line = db.get(BbLine, order.old_line_id)
    if old_line.status == BbLineStatus.ACTIVE.value:
        old_line.is_primary = True

    # 共享通道容量回退：仅在锁定额度被保留（consumed 且曾锁定）时不回退
    channel = db.get(BbChannel, order.new_channel_id) if order.new_channel_id else None
    if channel is not None and order.path_code == BbPathCode.SHARED_REUSE.value:
        if channel.used_capacity > 0 and not _alloc_holds_capacity(alloc):
            channel.used_capacity -= 1

    # 费用：未开工取消 -> 候选豁免；已施工 -> 按已发生工程确认部分费用
    charge = db.get(BbCharge, order.charge_id) if order.charge_id else None
    if charge is not None:
        if completed_min > 0:
            ratio = min(1.0, completed_min / max(1, work.total_min if work else completed_min))
            charge.confirmed_amount = int(round(charge.candidate_amount * ratio))
            charge.status = BbChargeStatus.CONFIRMED.value
            charge.confirmed_at_sim = now
            charge.items = list(charge.items or []) + [
                {"name": f"已实际施工 {completed_min} 分钟按比例计费",
                 "amount": charge.confirmed_amount}]
        else:
            charge.status = BbChargeStatus.WAIVED.value
            charge.confirmed_amount = 0

    # 新线（若已建）取消（已切换的 active 新线不允许走到这里：切换后状态不在可取消集合）
    if order.new_line_id:
        new_line = db.get(BbLine, order.new_line_id)
        if new_line and new_line.status != BbLineStatus.ACTIVE.value:
            new_line.status = BbLineStatus.CANCELLED.value

    order.status = BbOrderStatus.CANCELLED.value
    order.cancelled_at_sim = now
    if reason:
        order.remark = (order.remark + "；" if order.remark else "") + f"取消原因：{reason}"
    bb_cancel_tasks(db, order_id=order.id, types=[
        "bb_survey", "bb_permits", "bb_construct", "bb_test", "bb_retest", "bb_cutover",
        "bb_change", "bb_recover_equipment", "bb_dismantle_port", "bb_resurvey",
    ])
    if was_constructing and completed_min > 0:
        bb_open_task(
            db, assignee=BbTaskAssignee.NETWORK.value, type_="bb_recover_partial",
            title="已施工取消：评估已做工程与资源恢复",
            detail=f"已完成 {completed_min} 分钟工程保留；相关孔位/端口置 consumed，"
                   f"需人工评估恢复或复用。",
            order_id=order.id, action_hint="bb_recover")
    db.flush()
    return {"status": order.status, "completed_min": completed_min,
            "charge_status": charge.status if charge else None,
            "charge_amount": charge.confirmed_amount if charge else 0,
            "old_line_status": old_line.status, "old_line_is_primary": old_line.is_primary}


# ---------------------------------------------------------------- 场景注入

def scenario_occupy_path_hole(db: Session, order: BbRelocOrder) -> dict:
    """演示 P 孔位在试排后被另一工单占用（试排草稿不占资源，但确认时整条路径冲突）。"""
    if order.path_code != BbPathCode.SHARED_REUSE.value:
        raise UnprocessableError("BB_SCENARIO_PATH", "该场景仅适用于 P 路径草稿")
    survey = db.get(BbSurvey, order.survey_id) if order.survey_id else None
    if survey is None:
        raise ConflictError("BB_NO_SURVEY", "请先出 P 路径勘察草稿")
    definition = path_definition(db, order, BbPathCode.SHARED_REUSE.value)
    if not definition["holes"]:
        raise ConflictError("BB_PATH_NO_HOLE", "P 路径没有孔位")
    target = definition["holes"][0]
    now = now_sim(db)
    holder_no = gen_no(db, "MT")
    db.add(BbHolder(
        kind="maintenance", holder_type="maintenance", order_no=holder_no,
        site_id=order.new_site_id, channel_id=order.new_channel_id,
        holes=[target.id], ports=[],
        reason=f"另一个工单 {holder_no} 占用孔位 {target.hole_no}（试排之后到达）",
        state="active", occupies_capacity=False, created_at_sim=now))
    target.state = BbResourceState.RESERVED.value
    target.occupied_by_order_no = holder_no
    target.note = f"试排后被另一个工单 {holder_no} 占用"
    db.flush()
    return {"holder_no": holder_no, "occupied_hole": target.hole_no,
            "note": "试排草稿不变（草稿不占资源），但施工确认会整条路径冲突退回重排"}


def scenario_release_holder(db: Session, order_no: str) -> dict:
    holders = db.execute(
        select(BbHolder).where(BbHolder.order_no == order_no, BbHolder.state == "active")
    ).scalars().all()
    if not holders:
        raise NotFoundError("BB_HOLDER_NOT_FOUND", f"找不到在占用的维护/其他工单 {order_no}")
    now = now_sim(db)
    for h in holders:
        h.state = "released"
        h.released_at_sim = now
        for hid in h.holes:
            hole = db.get(BbHole, hid)
            if hole and hole.occupied_by_order_no == h.order_no:
                hole.state = BbResourceState.FREE.value
                hole.occupied_by_order_no = None
                hole.note = "占用已释放"
    db.flush()
    return {"released": order_no}


def scenario_test_fail(db: Session, order: BbRelocOrder, fail: bool = True) -> dict:
    flags = dict(order.fault_flags or {})
    if fail:
        flags["test_fail"] = True
    else:
        flags.pop("test_fail", None)
    order.fault_flags = flags
    db.flush()
    return {"test_fail": bool(flags.get("test_fail")), "fault_flags": flags}


def scenario_block_step(db: Session, order: BbRelocOrder, step_key: str | None) -> dict:
    flags = dict(order.fault_flags or {})
    if step_key:
        flags["construct_block_step"] = step_key
    else:
        flags.pop("construct_block_step", None)
    order.fault_flags = flags
    db.flush()
    return {"construct_block_step": flags.get("construct_block_step"), "fault_flags": flags}


def scenario_duplicate_cutover_receipt(db: Session, order: BbRelocOrder) -> dict:
    if order.status != BbOrderStatus.CUTOVER_CONFIRMED.value:
        raise ConflictError("BB_CUTOVER_DUP_NEEDS_CONFIRM", "请先客户确认切换，再演示重复回执")
    return confirm_cutover(db, order, None, client_receipt_no="RCP-DUP-DEMO", duplicate=True)
