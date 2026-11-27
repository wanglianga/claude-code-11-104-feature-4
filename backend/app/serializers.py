"""ORM -> API dict。前端直接消费这些结构。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from .models import (
    CommandReceipt,
    Credential,
    NetworkCommand,
    PhoneNumber,
    ReplaceOrder,
    SimCard,
    TaskItem,
)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(sep=" ") if dt else None


def user_brief(u) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name,
            "role": u.role, "contact": u.contact, "customer_id": u.customer_id}


def _customer_brief(db: Session, customer_id: int) -> dict | None:
    from .models import Customer
    c = db.get(Customer, customer_id)
    if c is None:
        return None
    return {"id": c.id, "name": c.name, "id_type": c.id_type, "id_number": c.id_number}


def plan_dict(p) -> dict:
    return {"id": p.id, "code": p.code, "name": p.name, "data_mb": p.data_mb,
            "voice_min": p.voice_min, "permissions": p.permissions or [],
            "monthly_fee": p.monthly_fee, "version": p.version}


def number_dict(n: PhoneNumber, db: Session | None = None) -> dict:
    return {
        "id": n.id, "msisdn": n.msisdn, "customer_id": n.customer_id,
        "plan_id": n.plan_id, "plan": plan_dict(n.plan) if n.plan else None,
        "plan_version": n.plan_version, "billing_cycle_day": n.billing_cycle_day,
        "service_status": n.service_status,
        "cycle_data_used_mb": n.cycle_data_used_mb,
        "cycle_voice_used_min": n.cycle_voice_used_min,
        "benefits_used_count": n.benefits_used_count,
    }


def card_dict(c: SimCard) -> dict:
    return {"id": c.id, "iccid": c.iccid, "card_no": c.card_no,
            "form_factor": c.form_factor, "network_gen": c.network_gen,
            "profile_type": c.profile_type, "status": c.status,
            "reserved_order_id": c.reserved_order_id, "stock_batch": c.stock_batch}


def credential_dict(c: Credential | None) -> dict | None:
    if c is None:
        return None
    return {
        "id": c.id, "credential_code": c.credential_code, "number_id": c.number_id,
        "card_id": c.card_id, "order_id": c.order_id, "status": c.status,
        "profile_snapshot": c.profile_snapshot or {},
        "profile_plan_version": c.profile_plan_version, "profile_stale": c.profile_stale,
        "original_enable_command_id": c.original_enable_command_id,
        "created_at_sim": iso(c.created_at_sim), "prepared_at_sim": iso(c.prepared_at_sim),
        "activated_at_sim": iso(c.activated_at_sim), "stopped_at_sim": iso(c.stopped_at_sim),
    }


def command_dict(c: NetworkCommand) -> dict:
    return {
        "id": c.id, "command_no": c.command_no, "order_id": c.order_id,
        "number_id": c.number_id, "credential_id": c.credential_id,
        "relates_to_id": c.relates_to_id, "kind": c.kind, "status": c.status,
        "request_payload": c.request_payload or {},
        "response_code": c.response_code, "response_message": c.response_message,
        "fault_mode": c.fault_mode, "duration_min": c.duration_min, "attempt": c.attempt,
        "queued_at_sim": iso(c.queued_at_sim), "sent_at_sim": iso(c.sent_at_sim),
        "estimated_complete_at_sim": iso(c.estimated_complete_at_sim),
        "due_at_sim": iso(c.due_at_sim), "unknown_at_sim": iso(c.unknown_at_sim),
        "completed_at_sim": iso(c.completed_at_sim),
        "adapter_executed_at_sim": iso(c.adapter_executed_at_sim),
        "adapter_outcome": c.adapter_outcome,
    }


def receipt_dict(r: CommandReceipt) -> dict:
    return {"id": r.id, "receipt_no": r.receipt_no, "command_no": r.command_no,
            "original_command_no": r.original_command_no, "outcome": r.outcome,
            "code": r.code, "message": r.message, "raw": r.raw or {},
            "received_at_sim": iso(r.received_at_sim), "applied": r.applied,
            "ignore_reason": r.ignore_reason}


def task_dict(t: TaskItem) -> dict:
    return {"id": t.id, "order_id": t.order_id, "assignee_role": t.assignee_role,
            "type": t.type, "title": t.title, "detail": t.detail, "status": t.status,
            "action_hint": t.action_hint, "created_at_sim": iso(t.created_at_sim),
            "done_at_sim": iso(t.done_at_sim)}


def order_brief(o: ReplaceOrder, db: Session) -> dict:
    n = db.get(PhoneNumber, o.number_id)
    return {
        "id": o.id, "order_no": o.order_no, "number_id": o.number_id,
        "msisdn": n.msisdn if n else None, "customer_id": o.customer_id,
        "reason": o.reason, "strategy": o.strategy, "status": o.status,
        "old_card_in_hand": o.old_card_in_hand,
        "assigned_card_id": o.assigned_card_id,
        "created_at": o.created_at.isoformat(sep=" ") if o.created_at else None,
        "t0_sim": iso(o.t0_sim),
        "outage_start_planned_sim": iso(o.outage_start_planned_sim),
        "outage_end_planned_sim": iso(o.outage_end_planned_sim),
        "outage_start_actual_sim": iso(o.outage_start_actual_sim),
        "outage_end_actual_sim": iso(o.outage_end_actual_sim),
    }


def order_detail(o: ReplaceOrder, db: Session) -> dict:
    base = order_brief(o, db)
    number = db.get(PhoneNumber, o.number_id)
    card = db.get(SimCard, o.assigned_card_id) if o.assigned_card_id else None
    terminal = None
    if o.terminal_id:
        from .models import Terminal
        terminal = db.get(Terminal, o.terminal_id)
    old_cred = db.get(Credential, o.old_credential_id) if o.old_credential_id else None
    new_cred = db.get(Credential, o.new_credential_id) if o.new_credential_id else None
    from .models import IdentityVerification, Settlement, ExchangeCase
    identities = db.query(IdentityVerification).filter_by(order_id=o.id).all()
    commands = (db.query(NetworkCommand).filter_by(order_id=o.id)
                .order_by(NetworkCommand.id).all())
    cmd_nos = [c.command_no for c in commands]
    receipts = []
    if cmd_nos:
        receipts = (db.query(CommandReceipt)
                    .filter(CommandReceipt.command_no.in_(cmd_nos)
                            | CommandReceipt.original_command_no.in_(cmd_nos))
                    .order_by(CommandReceipt.id).all())
    tasks = db.query(TaskItem).filter_by(order_id=o.id).order_by(TaskItem.id).all()
    settlement = db.query(Settlement).filter_by(order_id=o.id).first()
    exchange = db.query(ExchangeCase).filter_by(order_id=o.id).order_by(ExchangeCase.id.desc()).first()

    base.update({
        "old_credential_id": o.old_credential_id,
        "new_credential_id": o.new_credential_id,
        "terminal_id": o.terminal_id,
        "clerk_id": o.clerk_id,
        "network_operator_id": o.network_operator_id,
        "customer_brief": _customer_brief(db, o.customer_id),
        "remark": o.remark, "fault_flags": o.fault_flags or {},
        "planned": o.planned or {}, "failure_contact": o.failure_contact,
        "activation_checks": o.activation_checks or {},
        "confirmed_at_sim": iso(o.confirmed_at_sim),
        "number": number_dict(number, db) if number else None,
        "card": card_dict(card) if card else None,
        "terminal": {"id": terminal.id, "model": terminal.model, "brand": terminal.brand,
                     "required_form_factor": terminal.required_form_factor,
                     "requires_5g": terminal.requires_5g,
                     "required_profile_type": terminal.required_profile_type} if terminal else None,
        "old_credential": credential_dict(old_cred),
        "new_credential": credential_dict(new_cred),
        "identities": [{"id": i.id, "channel": i.channel, "result": i.result,
                        "score": i.score, "raw": i.raw or {},
                        "verified_at_sim": iso(i.verified_at_sim)} for i in identities],
        "commands": [command_dict(c) for c in commands],
        "receipts": [receipt_dict(r) for r in receipts],
        "tasks": [task_dict(t) for t in tasks],
        "settlement": {"id": settlement.id, "amount": settlement.amount,
                       "currency": settlement.currency, "items": settlement.items or [],
                       "status": settlement.status,
                       "created_at_sim": iso(settlement.created_at_sim),
                       "paid_at_sim": iso(settlement.paid_at_sim)} if settlement else None,
        "exchange": {"id": exchange.id, "case_no": exchange.case_no, "reason": exchange.reason,
                     "status": exchange.status,
                     "old_credential_restorable": exchange.old_credential_restorable,
                     "note": exchange.note, "created_at_sim": iso(exchange.created_at_sim),
                     "completed_at_sim": iso(exchange.completed_at_sim)} if exchange else None,
    })
    return base


# ============================================================ 宽带移机序列化

def _bb_brief_models(db: Session):
    from .models import (
        BbAllocation, BbChangeCase, BbChannel, BbCharge, BbCommand, BbEquipment,
        BbHolder, BbHole, BbLine, BbPermit, BbPort, BbReceipt, BbRelocOrder,
        BbSite, BbSurvey, BbTaskItem, BbTest, BbWorkOrder, BbWorkStep,
    )
    return dict(locals())


def bb_site_dict(s) -> dict | None:
    if s is None:
        return None
    return {"id": s.id, "code": s.code, "role": s.role, "address": s.address,
            "building": s.building, "unit": s.unit, "access_note": s.access_note}


def bb_channel_dict(c) -> dict | None:
    if c is None:
        return None
    return {"id": c.id, "channel_no": c.channel_no, "site_id": c.site_id, "name": c.name,
            "kind": c.kind, "status": c.status, "capacity": c.capacity,
            "used_capacity": c.used_capacity,
            "available_capacity": max(0, c.capacity - c.used_capacity),
            "scope_note": c.scope_note, "notify_parties": list(c.notify_parties or []),
            "requires_property_permit": c.requires_property_permit,
            "acceptance_at_sim": iso(c.acceptance_at_sim)}


def bb_hole_dict(h) -> dict:
    return {"id": h.id, "hole_no": h.hole_no, "site_id": h.site_id, "channel_id": h.channel_id,
            "floor_from": h.floor_from, "floor_to": h.floor_to, "position": h.position,
            "state": h.state, "occupied_by_order_no": h.occupied_by_order_no, "note": h.note}


def bb_port_dict(p) -> dict:
    return {"id": p.id, "port_no": p.port_no, "site_id": p.site_id, "channel_id": p.channel_id,
            "splitter": p.splitter, "position": p.position, "state": p.state,
            "occupied_by_order_no": p.occupied_by_order_no, "note": p.note}


def bb_line_dict(l) -> dict | None:
    if l is None:
        return None
    return {"id": l.id, "line_no": l.line_no, "customer_id": l.customer_id,
            "speed_mbps": l.speed_mbps, "product": l.product, "site_id": l.site_id,
            "status": l.status, "is_primary": l.is_primary,
            "access_hole_id": l.access_hole_id, "access_port_id": l.access_port_id,
            "created_at_sim": iso(l.created_at_sim)}


def bb_alloc_dict(a) -> dict | None:
    if a is None:
        return None
    return {"id": a.id, "order_id": a.order_id, "survey_id": a.survey_id, "path_code": a.path_code,
            "channel_id": a.channel_id, "holes": a.holes or [], "ports": a.ports or [],
            "status": a.status, "locked_at_sim": iso(a.locked_at_sim),
            "released_at_sim": iso(a.released_at_sim), "note": a.note,
            "created_at_sim": iso(a.created_at_sim)}


def bb_survey_dict(s: BbSurvey, db: Session) -> dict:
    return {"id": s.id, "order_id": s.order_id, "path_code": s.path_code, "status": s.status,
            "chosen_reason": s.chosen_reason, "detail": s.detail or {},
            "planned_duration_min": s.planned_duration_min, "planned_fee": s.planned_fee,
            "trial_conflict": s.trial_conflict,
            "created_at_sim": iso(s.created_at_sim), "used_at_sim": iso(s.used_at_sim),
            "invalidated_at_sim": iso(s.invalidated_at_sim)}


def bb_permit_dict(p) -> dict:
    return {"id": p.id, "order_id": p.order_id, "path_code": p.path_code, "kind": p.kind,
            "no": p.no, "status": p.status, "issuer": p.issuer, "scope": p.scope,
            "requested_at_sim": iso(p.requested_at_sim), "granted_at_sim": iso(p.granted_at_sim)}


def bb_work_order_dict(w, db: Session) -> dict | None:
    if w is None:
        return None
    from .models import BbWorkStep
    steps = db.query(BbWorkStep).filter_by(work_order_id=w.id).order_by(BbWorkStep.seq).all()
    return {"id": w.id, "work_no": w.work_no, "order_id": w.order_id, "path_code": w.path_code,
            "status": w.status, "stage_p1": w.stage_p1, "stage_p2": w.stage_p2,
            "total_min": w.total_min, "started_at_sim": iso(w.started_at_sim),
            "finished_at_sim": iso(w.finished_at_sim), "blocker_step": w.blocker_step,
            "progress_note": w.progress_note, "channel_id": w.channel_id,
            "cancel_note": w.cancel_note,
            "steps": [{"id": s.id, "seq": s.seq, "key": s.key, "label": s.label,
                       "start_min": s.start_min, "end_min": s.end_min,
                       "status": s.status, "status_note": s.status_note,
                       "completed_at_sim": iso(s.completed_at_sim)} for s in steps]}


def bb_charge_dict(c) -> dict | None:
    if c is None:
        return None
    return {"id": c.id, "order_id": c.order_id, "path_code": c.path_code,
            "candidate_amount": c.candidate_amount, "confirmed_amount": c.confirmed_amount,
            "status": c.status, "items": c.items or [],
            "confirmed_at_sim": iso(c.confirmed_at_sim)}


def bb_test_dict(t) -> dict | None:
    if t is None:
        return None
    return {"id": t.id, "order_no": t.test_no, "order_id": t.order_id, "status": t.status,
            "attempt": t.attempt, "throughput_mbps": t.throughput_mbps,
            "latency_ms": t.latency_ms, "loss_pct": t.loss_pct, "checks": t.checks or {},
            "reason": t.reason, "old_line_still_active": t.old_line_still_active,
            "tested_at_sim": iso(t.tested_at_sim)}


def bb_change_dict(c) -> dict | None:
    if c is None:
        return None
    return {"id": c.id, "case_no": c.case_no, "order_id": c.order_id, "reason": c.reason,
            "completed_min": c.completed_min, "work_order_id": c.work_order_id,
            "status": c.status, "created_at_sim": iso(c.created_at_sim),
            "applied_at_sim": iso(c.applied_at_sim)}


def bb_equipment_dict(e) -> dict:
    return {"id": e.id, "asset_no": e.asset_no, "name": e.name, "location": e.location,
            "status": e.status, "recovered_at_sim": iso(e.recovered_at_sim), "note": e.note}


def bb_receipt_dict(r) -> dict:
    return {"id": r.id, "receipt_no": r.receipt_no, "command_no": r.command_no,
            "kind": r.kind, "outcome": r.outcome, "repeat_no": r.repeat_no,
            "applied": r.applied, "ignore_reason": r.ignore_reason, "message": r.message,
            "received_at_sim": iso(r.received_at_sim)}


def bb_command_dict(c) -> dict:
    return {"id": c.id, "command_no": c.command_no, "order_id": c.order_id,
            "kind": c.kind, "status": c.status, "path_code": c.path_code,
            "request_payload": c.request_payload or {},
            "response_code": c.response_code, "response_message": c.response_message,
            "sent_at_sim": iso(c.sent_at_sim), "completed_at_sim": iso(c.completed_at_sim)}


def bb_task_dict(t) -> dict:
    return {"id": t.id, "order_id": t.order_id, "assignee_role": t.assignee_role,
            "type": t.type, "title": t.title, "detail": t.detail, "status": t.status,
            "action_hint": t.action_hint, "created_at_sim": iso(t.created_at_sim),
            "done_at_sim": iso(t.done_at_sim)}


def bb_order_brief(o, db: Session) -> dict:
    from .models import BbLine, BbSite, Customer
    old_site = db.get(BbSite, o.old_site_id)
    new_site = db.get(BbSite, o.new_site_id)
    old_line = db.get(BbLine, o.old_line_id)
    cust = db.get(Customer, o.customer_id)
    return {"id": o.id, "order_no": o.order_no, "customer_id": o.customer_id,
            "customer_name": cust.name if cust else None,
            "old_line_no": old_line.line_no if old_line else None,
            "old_line_status": old_line.status if old_line else None,
            "old_site": bb_site_dict(old_site), "new_site": bb_site_dict(new_site),
            "path_code": o.path_code, "status": o.status,
            "desired_speed_mbps": o.desired_speed_mbps,
            "created_at": o.created_at.isoformat(sep=" ") if o.created_at else None,
            "planned_ready_sim": iso(o.planned_ready_sim)}


def bb_order_detail(o, db: Session) -> dict:
    """宽带移机单全量：旧址/新址/资源/PQ 比较/勘察/许可/施工/测试/切换/回收/费用/待办。"""
    from .services.broadband import compare_paths, permits_status
    from .models import (
        BbAllocation, BbChangeCase, BbChannel, BbCharge, BbCommand, BbEquipment,
        BbHole, BbLine, BbPermit, BbPort, BbReceipt, BbSite, BbSurvey, BbTaskItem,
        BbTest, BbWorkOrder,
    )
    base = bb_order_brief(o, db)
    old_line = db.get(BbLine, o.old_line_id)
    new_line = db.get(BbLine, o.new_line_id) if o.new_line_id else None
    channel = db.get(BbChannel, o.new_channel_id) if o.new_channel_id else None
    survey = db.get(BbSurvey, o.survey_id) if o.survey_id else None
    work = db.get(BbWorkOrder, o.work_order_id) if o.work_order_id else None
    alloc = db.get(BbAllocation, o.allocation_id) if o.allocation_id else None
    charge = db.get(BbCharge, o.charge_id) if o.charge_id else None
    test = db.get(BbTest, o.test_id) if o.test_id else None
    change = db.get(BbChangeCase, o.change_case_id) if o.change_case_id else None

    permits = db.query(BbPermit).filter_by(order_id=o.id).order_by(BbPermit.id).all()
    surveys = db.query(BbSurvey).filter_by(order_id=o.id).order_by(BbSurvey.id).all()
    works = db.query(BbWorkOrder).filter_by(order_id=o.id).order_by(BbWorkOrder.id).all()
    equipment = db.query(BbEquipment).filter_by(order_id=o.id).order_by(BbEquipment.id).all()
    receipts = db.query(BbReceipt).filter_by(order_id=o.id).order_by(BbReceipt.id).all()
    commands = db.query(BbCommand).filter_by(order_id=o.id).order_by(BbCommand.id).all()
    tasks = db.query(BbTaskItem).filter_by(order_id=o.id).order_by(BbTaskItem.id).all()
    tests = db.query(BbTest).filter_by(order_id=o.id).order_by(BbTest.id).all()

    # 当前路径的资源占用（从 allocation 展开为可核对对象）
    path_holes, path_ports = [], []
    if alloc is not None:
        for hid in (alloc.holes or []):
            h = db.get(BbHole, hid)
            if h:
                path_holes.append(bb_hole_dict(h))
        for pid in (alloc.ports or []):
            p = db.get(BbPort, pid)
            if p:
                path_ports.append(bb_port_dict(p))

    old_port = db.get(BbPort, old_line.access_port_id) if old_line and old_line.access_port_id else None
    old_hole = db.get(BbHole, old_line.access_hole_id) if old_line and old_line.access_hole_id else None

    base.update({
        "customer_brief": _customer_brief(db, o.customer_id),
        "remark": o.remark, "fault_flags": o.fault_flags or {},
        "failure_contact": o.failure_contact,
        "old_line": bb_line_dict(old_line),
        "new_line": bb_line_dict(new_line),
        "old_port": bb_port_dict(old_port) if old_port else None,
        "old_hole": bb_hole_dict(old_hole) if old_hole else None,
        "new_channel": bb_channel_dict(channel),
        "survey": bb_survey_dict(survey, db) if survey else None,
        "surveys": [bb_survey_dict(s, db) for s in surveys],
        "permits": [bb_permit_dict(p) for p in permits],
        "permits_summary": permits_status(db, o),
        "work_order": bb_work_order_dict(work, db) if work else None,
        "work_orders": [bb_work_order_dict(w, db) for w in works],
        "allocation": bb_alloc_dict(alloc),
        "path_holes": path_holes,
        "path_ports": path_ports,
        "charge": bb_charge_dict(charge),
        "test": bb_test_dict(test) if test else None,
        "tests": [bb_test_dict(t) for t in tests],
        "change": bb_change_dict(change) if change else None,
        "equipment": [bb_equipment_dict(e) for e in equipment],
        "receipts": [bb_receipt_dict(r) for r in receipts],
        "commands": [bb_command_dict(c) for c in commands],
        "tasks": [bb_task_dict(t) for t in tasks],
        "compare": compare_paths(db, o),
        "timeline": {
            "construction_started_at_sim": iso(o.construction_started_at_sim),
            "planned_ready_sim": iso(o.planned_ready_sim),
            "installed_at_sim": iso(o.installed_at_sim),
            "test_passed_at_sim": iso(o.test_passed_at_sim),
            "old_service_stopped_at_sim": iso(o.old_service_stopped_at_sim),
            "cutover_confirmed_at_sim": iso(o.cutover_confirmed_at_sim),
            "completed_at_sim": iso(o.completed_at_sim),
            "cancelled_at_sim": iso(o.cancelled_at_sim),
        },
        "service_truth": {
            "old_line_status": old_line.status if old_line else None,
            "old_line_is_primary": old_line.is_primary if old_line else None,
            "new_line_status": new_line.status if new_line else None,
            "new_line_is_primary": new_line.is_primary if new_line else None,
            "billing_primary_line_no": (
                new_line.line_no if new_line and new_line.is_primary
                else old_line.line_no if old_line and old_line.is_primary else None),
            "old_port_state": old_port.state if old_port else None,
            "equipment_pending": sum(1 for e in equipment if e.status != "recovered"),
        },
    })
    return base
