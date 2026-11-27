"""宽带移机 HTTP API（独立业务模型，复用同一认证与模拟时钟）。"""
from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import (
    BbAllocation,
    BbChangeCase,
    BbChannel,
    BbCharge,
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
    Customer,
    User,
)
from ..schemas import (
    BbBlockStepIn,
    BbCancelIn,
    BbChangeIn,
    BbConfirmConstructionIn,
    BbCutoverIn,
    BbPermitIn,
    BbRecoverIn,
    BbRelocCreateIn,
    BbScenarioOccupyIn,
    BbScenarioReleaseIn,
    BbSurveyIn,
    BbTestFailIn,
)
from ..serializers import (
    bb_channel_dict,
    bb_hole_dict,
    bb_line_dict,
    bb_order_brief,
    bb_order_detail,
    bb_port_dict,
    bb_site_dict,
    bb_task_dict,
)
from ..services import broadband as bb
from ..services.auth import current_user, require_roles
from ..services.clock import get_clock
from ..services.errors import ApiError, NotFoundError

router = APIRouter(prefix="/api/broadband")


def _order(db: Session, order_id: int) -> BbRelocOrder:
    o = db.get(BbRelocOrder, order_id)
    if o is None:
        raise NotFoundError("BB_ORDER_NOT_FOUND", f"宽带移机单 {order_id} 不存在")
    return o


def _detail(db: Session, order: BbRelocOrder) -> dict:
    return bb_order_detail(order, db)


# ---------------------------------------------------------------- 元数据 / 新址资源

@router.get("/meta")
def meta(db: Session = Depends(get_db), user: User = Depends(current_user)):
    sites = db.execute(select(BbSite).order_by(BbSite.id)).scalars().all()
    channels = db.execute(select(BbChannel).order_by(BbChannel.id)).scalars().all()
    lines = db.execute(select(BbLine).order_by(BbLine.id)).scalars().all()
    customers = db.execute(select(Customer).order_by(Customer.id)).scalars().all()
    return {
        "sites": [bb_site_dict(s) for s in sites],
        "channels": [bb_channel_dict(c) for c in channels],
        "lines": [bb_line_dict(l) for l in lines],
        "customers": [{"id": c.id, "name": c.name, "contact_phone": c.contact_phone}
                      for c in customers],
        "paths": {
            code: {k: v for k, v in prof.items() if k in
                   ("code", "label", "wait_min", "fee", "scope", "notify", "pros", "cons", "faults")}
            for code, prof in bb.PATH_PROFILES.items()
        },
        "note": "P 复用公共通道 30 分钟/200 元，Q 独立通道 120 分钟/600 元；"
                "两者均满足同一新址带宽与同等验收目标。",
    }


@router.get("/sites")
def list_sites(db: Session = Depends(get_db), user: User = Depends(current_user)):
    sites = db.execute(select(BbSite).order_by(BbSite.id)).scalars().all()
    out = []
    for s in sites:
        channels = db.execute(select(BbChannel).where(BbChannel.site_id == s.id)).scalars().all()
        holes = db.execute(select(BbHole).where(BbHole.site_id == s.id)).scalars().all()
        ports = db.execute(select(BbPort).where(BbPort.site_id == s.id)).scalars().all()
        out.append({**bb_site_dict(s),
                    "channels": [bb_channel_dict(c) for c in channels],
                    "holes": [bb_hole_dict(h) for h in holes],
                    "ports": [bb_port_dict(p) for p in ports],
                    "hole_counts": dict(Counter(h.state for h in holes)),
                    "port_counts": dict(Counter(p.state for p in ports))})
    return {"items": out}


# ---------------------------------------------------------------- 客户/营业：移机单

@router.post("/orders")
def create_order(body: BbRelocCreateIn, db: Session = Depends(get_db),
                 user: User = Depends(require_roles("customer", "clerk", "admin"))):
    o = bb.create_reloc_order(db, user, body)
    db.commit()
    return _detail(db, db.get(BbRelocOrder, o.id))


@router.get("/orders")
def list_orders(status: str | None = None, db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    stmt = select(BbRelocOrder)
    if user.role == "customer":
        stmt = stmt.where(BbRelocOrder.customer_id == user.customer_id)
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        if len(statuses) == 1:
            stmt = stmt.where(BbRelocOrder.status == statuses[0])
        elif statuses:
            stmt = stmt.where(BbRelocOrder.status.in_(statuses))
    orders = db.execute(stmt.order_by(BbRelocOrder.id.desc())).scalars().all()
    return {"items": [bb_order_brief(o, db) for o in orders]}


@router.get("/orders/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db),
              user: User = Depends(current_user)):
    return _detail(db, _order(db, order_id))


# ---------------------------------------------------------------- 工勘 / 许可

@router.get("/orders/{order_id}/compare")
def compare(order_id: int, db: Session = Depends(get_db),
            user: User = Depends(current_user)):
    return bb.compare_paths(db, _order(db, order_id))


@router.post("/orders/{order_id}/survey")
def survey(order_id: int, body: BbSurveyIn, db: Session = Depends(get_db),
           user: User = Depends(require_roles("clerk", "network", "admin"))):
    o = _order(db, order_id)
    s = bb.create_survey(db, o, body.path_code, body.chosen_reason)
    db.commit()
    d = _detail(db, db.get(BbRelocOrder, order_id))
    d["new_survey_id"] = s.id
    return d


@router.post("/orders/{order_id}/permits/grant")
def grant_permit(order_id: int, body: BbPermitIn | None = None,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_roles("clerk", "network", "admin"))):
    o = _order(db, order_id)
    body = body or BbPermitIn()
    p = bb.grant_permit(db, o, body.permit_id, body.kind, body.issuer)
    db.commit()
    return {"permit": {"id": p.id, "kind": p.kind, "status": p.status, "no": p.no},
            "permits_summary": bb.permits_status(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/confirm-construction")
def confirm_construction(order_id: int, body: BbConfirmConstructionIn | None = None,
                         db: Session = Depends(get_db),
                         user: User = Depends(require_roles("clerk", "network", "admin"))):
    o = _order(db, order_id)
    body = body or BbConfirmConstructionIn()
    try:
        result = bb.confirm_construction(db, o, user, body.survey_id)
    except ApiError as exc:
        # 资源冲突时不锁定任何孔位/端口，但要把“退回重排”的草稿/订单/待办落库，
        # 以便下一次提交时能看到真实的冲突状态（不是把半条路径留在 reserved）。
        if exc.code == "RESOURCE_CONFLICT":
            db.commit()
        else:
            db.rollback()
        raise
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


# ---------------------------------------------------------------- 施工 / 变更 / 测试

@router.post("/orders/{order_id}/test")
def run_test(order_id: int, db: Session = Depends(get_db),
             user: User = Depends(require_roles("network", "admin"))):
    o = _order(db, order_id)
    t = bb.run_test(db, o, user)
    db.commit()
    return {"test": t and {"id": t.id, "status": t.status, "attempt": t.attempt,
                           "throughput_mbps": t.throughput_mbps, "latency_ms": t.latency_ms,
                           "loss_pct": t.loss_pct, "reason": t.reason},
            "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/change/apply")
def apply_change(order_id: int, body: BbChangeIn | None = None,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_roles("clerk", "network", "admin"))):
    o = _order(db, order_id)
    body = body or BbChangeIn()
    result = bb.apply_change(db, o, user, body.note)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


# ---------------------------------------------------------------- 切换 / 回收 / 拆除 / 取消

@router.post("/orders/{order_id}/cutover/confirm")
def confirm_cutover(order_id: int, body: BbCutoverIn | None = None,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_roles("customer", "clerk", "admin"))):
    o = _order(db, order_id)
    body = body or BbCutoverIn()
    result = bb.confirm_cutover(db, o, user, body.client_receipt_no, duplicate=False)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/cutover/repeat-receipt")
def repeat_cutover(order_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("customer", "clerk", "admin"))):
    o = _order(db, order_id)
    result = bb.confirm_cutover(db, o, user, client_receipt_no="RCP-DUP-DEMO", duplicate=True)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/recover-equipment")
def recover_equipment(order_id: int, body: BbRecoverIn | None = None,
                      db: Session = Depends(get_db),
                      user: User = Depends(require_roles("network", "admin"))):
    o = _order(db, order_id)
    body = body or BbRecoverIn()
    result = bb.recover_equipment(db, o, user, body.asset_nos, body.recovered_count, body.note)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/dismantle-port")
def dismantle_port(order_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("network", "admin"))):
    o = _order(db, order_id)
    result = bb.dismantle_old_port(db, o, user)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: int, body: BbCancelIn | None = None, db: Session = Depends(get_db),
           user: User = Depends(require_roles("customer", "clerk", "admin"))):
    o = _order(db, order_id)
    body = body or BbCancelIn()
    result = bb.cancel_reloc(db, o, body.reason, user)
    db.commit()
    return {"result": result, "order": _detail(db, db.get(BbRelocOrder, order_id))}


# ---------------------------------------------------------------- 场景注入

@router.post("/orders/{order_id}/scenario/occupy-path-hole")
def sc_occupy(order_id: int, db: Session = Depends(get_db),
              user: User = Depends(require_roles("clerk", "network", "admin"))):
    o = _order(db, order_id)
    r = bb.scenario_occupy_path_hole(db, o)
    db.commit()
    return {"result": r, "order": _detail(db, db.get(BbRelocOrder, order_id))}


@router.post("/scenario/release-holder")
def sc_release(body: BbScenarioReleaseIn, db: Session = Depends(get_db),
               user: User = Depends(require_roles("clerk", "network", "admin"))):
    r = bb.scenario_release_holder(db, body.order_no)
    db.commit()
    return {"result": r}


@router.post("/orders/{order_id}/scenario/test-fail")
def sc_test_fail(order_id: int, body: BbTestFailIn | None = None,
                 db: Session = Depends(get_db),
                 user: User = Depends(require_roles("network", "clerk", "admin"))):
    o = _order(db, order_id)
    body = body or BbTestFailIn()
    r = bb.scenario_test_fail(db, o, body.fail)
    db.commit()
    return {"result": r}


@router.post("/orders/{order_id}/scenario/block-step")
def sc_block(order_id: int, body: BbBlockStepIn | None = None,
             db: Session = Depends(get_db),
             user: User = Depends(require_roles("network", "clerk", "admin"))):
    o = _order(db, order_id)
    body = body or BbBlockStepIn()
    r = bb.scenario_block_step(db, o, body.step_key)
    db.commit()
    return {"result": r}


# ---------------------------------------------------------------- 工作台 / 待办

@router.get("/workbench")
def workbench(db: Session = Depends(get_db), user: User = Depends(current_user)):
    orders = db.execute(select(BbRelocOrder).order_by(BbRelocOrder.id.desc())).scalars().all()
    tasks = db.execute(
        select(BbTaskItem).where(BbTaskItem.assignee_role == user.role
                                 if user.role in ("clerk", "network", "customer")
                                 else BbTaskItem.status == "open")
        .order_by(BbTaskItem.status.desc(), BbTaskItem.id.desc())
    ).scalars().all()
    holes = db.execute(select(BbHole)).scalars().all()
    ports = db.execute(select(BbPort)).scalars().all()
    lines = db.execute(select(BbLine)).scalars().all()
    receipts = db.execute(select(BbReceipt).order_by(BbReceipt.id.desc()).limit(30)).scalars().all()
    from ..serializers import bb_receipt_dict
    return {
        "orders": [bb_order_brief(o, db) for o in orders],
        "tasks": [bb_task_dict(t) for t in tasks],
        "receipts": [bb_receipt_dict(r) for r in receipts],
        "resource_counts": {
            "holes": dict(Counter(h.state for h in holes)),
            "ports": dict(Counter(p.state for p in ports)),
            "lines": dict(Counter(l.status for l in lines)),
        },
        "order_counts": dict(Counter(o.status for o in orders)),
        "customer_actions": _customer_actions(orders),
    }


def _customer_actions(orders) -> list[dict]:
    acts = []
    for o in orders:
        if o.status == "test_passed":
            acts.append({"order_id": o.id, "order_no": o.order_no, "status": o.status,
                         "action": "确认切换（新线测试已通过）",
                         "hint": "仅确认那条成为正式计费主线路；旧址仍保持服务直到确认。"})
        elif o.status == "cutover_confirmed":
            acts.append({"order_id": o.id, "order_no": o.order_no, "status": o.status,
                         "action": "已切换完成；等待旧设备收验与旧端口拆除",
                         "hint": "旧设备未收验、旧端口未拆除时分别留待办。"})
        elif o.status == "test_failed":
            acts.append({"order_id": o.id, "order_no": o.order_no, "status": o.status,
                         "action": "新线验收失败：旧址服务保持，等待重测",
                         "hint": "未通过测试不得停掉旧址服务。"})
        elif o.status == "installed_ready":
            acts.append({"order_id": o.id, "order_no": o.order_no, "status": o.status,
                         "action": "装机就绪，等待验收测试",
                         "hint": "测试通过后才可由客户确认切换。"})
        elif o.status in ("survey_draft", "resource_conflict"):
            acts.append({"order_id": o.id, "order_no": o.order_no, "status": o.status,
                         "action": "等待营业完成工勘/许可与施工确认",
                         "hint": "草稿不占端口；施工确认时才原子锁定整条路径。"})
    return acts


@router.get("/tasks")
def tasks(assignee: str | None = None, status: str | None = None,
          db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = select(BbTaskItem)
    if assignee:
        stmt = stmt.where(BbTaskItem.assignee_role == assignee)
    if status:
        stmt = stmt.where(BbTaskItem.status == status)
    rows = db.execute(stmt.order_by(BbTaskItem.status.desc(), BbTaskItem.id.desc())).scalars().all()
    return {"items": [bb_task_dict(t) for t in rows]}


# ---------------------------------------------------------------- 测试/核对快照

@router.get("/snapshot")
def snapshot(db: Session = Depends(get_db)):
    """验证脚本用的宽带侧不变量快照（不依赖真实地图/运营商网络）。"""
    orders = db.execute(select(BbRelocOrder).order_by(BbRelocOrder.id)).scalars().all()
    lines = db.execute(select(BbLine).order_by(BbLine.id)).scalars().all()
    holes = db.execute(select(BbHole).order_by(BbHole.id)).scalars().all()
    ports = db.execute(select(BbPort).order_by(BbPort.id)).scalars().all()
    allocs = db.execute(select(BbAllocation).order_by(BbAllocation.id)).scalars().all()
    eqs = db.execute(select(BbEquipment).order_by(BbEquipment.id)).scalars().all()
    receipts = db.execute(select(BbReceipt).order_by(BbReceipt.id)).scalars().all()
    works = db.execute(select(BbWorkOrder).order_by(BbWorkOrder.id)).scalars().all()
    tasks = db.execute(select(BbTaskItem).order_by(BbTaskItem.id)).scalars().all()
    changes = db.execute(select(BbChangeCase).order_by(BbChangeCase.id)).scalars().all()
    tests = db.execute(select(BbTest).order_by(BbTest.id)).scalars().all()
    charges = db.execute(select(BbCharge).order_by(BbCharge.id)).scalars().all()
    holders = db.execute(select(BbHolder).order_by(BbHolder.id)).scalars().all()
    return {
        "now": get_clock(db).now_sim.isoformat(sep=" "),
        "orders": [{
            "id": o.id, "order_no": o.order_no, "status": o.status, "path_code": o.path_code,
            "customer_id": o.customer_id, "old_line_id": o.old_line_id,
            "new_line_id": o.new_line_id, "allocation_id": o.allocation_id,
            "work_order_id": o.work_order_id, "survey_id": o.survey_id,
            "charge_id": o.charge_id, "test_id": o.test_id, "change_case_id": o.change_case_id,
            "construction_started_at_sim": o.construction_started_at_sim.isoformat(sep=" ") if o.construction_started_at_sim else None,
            "installed_at_sim": o.installed_at_sim.isoformat(sep=" ") if o.installed_at_sim else None,
            "cutover_confirmed_at_sim": o.cutover_confirmed_at_sim.isoformat(sep=" ") if o.cutover_confirmed_at_sim else None,
            "completed_at_sim": o.completed_at_sim.isoformat(sep=" ") if o.completed_at_sim else None,
            "cancelled_at_sim": o.cancelled_at_sim.isoformat(sep=" ") if o.cancelled_at_sim else None,
            "fault_flags": o.fault_flags or {},
        } for o in orders],
        "lines": [bb_line_dict(l) for l in lines],
        "holes": [bb_hole_dict(h) for h in holes],
        "ports": [bb_port_dict(p) for p in ports],
        "allocations": [{
            "id": a.id, "order_id": a.order_id, "status": a.status, "path_code": a.path_code,
            "holes": a.holes or [], "ports": a.ports or [],
            "locked_at_sim": a.locked_at_sim.isoformat(sep=" ") if a.locked_at_sim else None,
            "note": a.note,
        } for a in allocs],
        "equipment": [{"id": e.id, "order_id": e.order_id, "asset_no": e.asset_no,
                       "name": e.name, "status": e.status} for e in eqs],
        "receipts": [{"id": r.id, "order_id": r.order_id, "kind": r.kind,
                      "applied": r.applied, "ignore_reason": r.ignore_reason,
                      "repeat_no": r.repeat_no} for r in receipts],
        "work_orders": [{"id": w.id, "order_id": w.order_id, "status": w.status,
                         "total_min": w.total_min, "stage_p1": w.stage_p1,
                         "stage_p2": w.stage_p2, "blocker_step": w.blocker_step,
                         "cancel_note": w.cancel_note} for w in works],
        "open_tasks": [bb_task_dict(t) for t in tasks if t.status == "open"],
        "changes": [{"id": c.id, "order_id": c.order_id, "status": c.status,
                     "completed_min": c.completed_min} for c in changes],
        "tests": [{"id": t.id, "order_id": t.order_id, "status": t.status,
                   "attempt": t.attempt,
                   "old_line_still_active": t.old_line_still_active} for t in tests],
        "charges": [{"id": c.id, "order_id": c.order_id, "path_code": c.path_code,
                     "candidate_amount": c.candidate_amount,
                     "confirmed_amount": c.confirmed_amount, "status": c.status} for c in charges],
        "holders": [{"id": h.id, "order_no": h.order_no, "state": h.state,
                     "holes": h.holes or [], "root": h.holder_type} for h in holders],
        "primary_line_total": db.scalar(
            select(func.count()).select_from(BbLine).where(BbLine.is_primary.is_(True)
                                                          & (BbLine.status == "active"))),
        "setting": {"support_broadband": settings.support_broadband},
    }
