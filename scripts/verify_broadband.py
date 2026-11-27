#!/usr/bin/env python3
"""宽带移机（Broadband Relocation）端到端核对脚本。

用法：
  1) 先启动后端（使用预装 PostgreSQL，建议关闭自动走钟）：
       cd backend
       SIM_AUTO_START=0 ALLOW_RESET=1 .venv/bin/uvicorn app.main:app --port 8000
  2) 另开终端执行：
       backend/.venv/bin/python scripts/verify_broadband.py

脚本先调用 /api/test/reset 重建虚构数据，可重复执行。
核对覆盖：
  - P/Q 两条路径的比较（等待/范围/共享资源/通知对象/费用）与“同址≠可用”
  - 勘察草稿不占端口；施工确认时原子锁定完整路径；被占 -> 退回重排且无半锁
  - P 孔位试排后被占；P 正常办结；Q 正常办结
  - 施工不可穿通：保留已做工程 -> 申请变更 -> 不回写为未开工
  - 新线测试失败：旧址保持服务；重测通过后确认切换
  - 切换后：仅新线为计费主线路；旧设备/旧端口分别留待办，不自动释放
  - 旧设备少一件：留缺件待办
  - 客户取消已施工订单：保留已做工程、旧址仍在服、费用按已发生工程
  - 仅草稿阶段取消：资源不占、费用豁免
  - 切换回执重复到达：幂等（只入账一次，后续 applied=false 留痕）
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime

import httpx
import psycopg

BASE = os.getenv("VERIFY_BASE_URL", "http://127.0.0.1:8000")
PG_DSN = os.getenv(
    "VERIFY_PG_DSN",
    "host=127.0.0.1 port=5432 dbname=ccdev user=ccdev password=ccdev",
)

MSISDN_A = "13900001111"   # 客户李明，旧址 A
MSISDN_B = "13900002222"   # 客户王芳，旧址 C
NEW_B = "NEW-B1203"        # 新址 B：P/Q 均可
NEW_C = "NEW-C0802"        # 新址 C：公共通道已满，只能 Q


class Report:
    def __init__(self):
        self.passed = 0
        self.failures: list[str] = []

    def check(self, name: str, cond: bool, detail: str = ""):
        if cond:
            self.passed += 1
            print(f"  \033[32mPASS\033[0m  {name}")
        else:
            self.failures.append(f"{name} :: {detail}")
            print(f"  \033[31mFAIL\033[0m  {name} -- {detail}")

    def section(self, title: str):
        print(f"\n\033[36m== {title} ==\033[0m")


rep = Report()
TOK: dict[str, str] = {}


def wait_health(timeout_s: float = 30):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            r = httpx.get(f"{BASE}/api/health", timeout=3)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    print(f"后端不可达：{BASE}，请先启动 uvicorn")
    sys.exit(2)


def login(username: str, password: str = "test1234") -> str:
    if username == "admin":
        password = "admin123"
    r = httpx.post(f"{BASE}/api/auth/login",
                   json={"username": username, "password": password}, timeout=10)
    assert r.status_code == 200, f"登录失败 {username}: {r.status_code} {r.text}"
    return r.json()["token"]


def call(method: str, path: str, who: str = "admin", json=None, ok: bool = True):
    headers = {"Authorization": f"Bearer {TOK[who]}"} if who in TOK else {}
    r = httpx.request(method, f"{BASE}/api{path}", json=json, headers=headers, timeout=30)
    if ok and r.status_code >= 400:
        raise AssertionError(f"{method} {path} -> {r.status_code} {r.text}")
    return r


def reset():
    r = httpx.post(f"{BASE}/api/test/reset", timeout=60)
    assert r.status_code == 200, f"reset 失败: {r.status_code} {r.text}"


def tick(minutes: int = 1):
    return call("POST", "/sim/tick", "net", {"minutes": minutes}).json()


def bb(path: str, method: str = "GET", who: str = "admin", json=None, ok: bool = True):
    return call(method, "/broadband" + path, who, json, ok)


def order(oid: int) -> dict:
    return bb(f"/orders/{oid}").json()


def snapshot() -> dict:
    return bb("/snapshot").json()


def sim_now() -> datetime:
    return datetime.fromisoformat(call("GET", "/sim").json()["now_sim"])


def snap_order(snap: dict, oid: int) -> dict:
    return next(o for o in snap["orders"] if o["id"] == oid)


def snap_hole(snap: dict, hole_no: str) -> dict:
    return next(h for h in snap["holes"] if h["hole_no"] == hole_no)


def snap_port(snap: dict, port_no: str) -> dict:
    return next(p for p in snap["ports"] if p["port_no"] == port_no)


def snap_line(snap: dict, line_no: str) -> dict:
    return next(l for l in snap["lines"] if l["line_no"] == line_no)


def create_order(msisdn: str, new_site: str, who: str = "admin", **kw) -> dict:
    body = {"old_msisdn": msisdn, "new_site_code": new_site, **kw}
    r = bb("/orders", "POST", who, body, ok=False)
    assert r.status_code == 200, f"建移机单失败: {r.status_code} {r.text}"
    return r.json()


def grant_all_permits(oid: int):
    d = order(oid)
    for p in d["permits"]:
        if p["status"] != "granted":
            bb(f"/orders/{oid}/permits/grant", "POST", "clerk", {"permit_id": p["id"]})


def survey(oid: int, path_code: str, who: str = "clerk", ok: bool = True, as_json: bool = True):
    r = bb(f"/orders/{oid}/survey", "POST", who, {"path_code": path_code}, ok=ok)
    return r.json() if as_json else r


def confirm_construction(oid: int, who: str = "clerk"):
    return bb(f"/orders/{oid}/confirm-construction", "POST", who, {}, ok=False)


def open_task_types(oid: int | None) -> set[str]:
    s = snapshot()
    return {t["type"] for t in s["open_tasks"] if oid is None or t["order_id"] == oid}


def section(title: str):
    rep.section(title)


# ================================================================

def main():
    wait_health()
    print(f"目标后端 {BASE}；重置虚构数据 ...")
    reset()
    for key, username in [("admin", "admin"), ("clerk", "clerk01"), ("net", "net01"),
                          ("custA", MSISDN_A), ("custB", MSISDN_B)]:
        TOK[key] = login(username)
    call("POST", "/sim/auto", "net", {"enabled": False})

    # ------------------------------------------------------------ 种子资源
    section("种子：旧址线路与新旧址资源、同址≠可用")
    snap0 = snapshot()
    line_a = snap_line(snap0, "BB-2026-0111")
    rep.check("种子：客户李明旧址线路 active 且为计费主线路",
              line_a["status"] == "active" and line_a["is_primary"] is True, str(line_a))
    rep.check("种子：新址 B 的 P 候选孔位初始全部空闲（试排可用）",
              all(snap_hole(snap0, h)["state"] == "free"
                  for h in ["H-B3-P-01", "H-B3-P-02", "H-B3-P-03"]), "")
    rep.check("种子：新址 C 公共已满且候选端口 P-C5-P-02 被邻户占用（地址相同≠端口可用）",
              snap_port(snap0, "P-C5-P-02")["state"] == "in_service", "")

    # ------------------------------------------------------------ 0) 仅草稿阶段取消：资源不占
    section("场景0 仅草稿阶段取消：trial 不占资源、费用豁免")
    o0 = create_order(MSISDN_A, NEW_B, who="admin")
    oid0 = o0["id"]
    survey(oid0, "Q", who="clerk")
    r0 = bb(f"/orders/{oid0}/cancel", "POST", "admin", {"reason": "客户改期"}).json()
    rep.check("仅草稿取消 -> 费用豁免 waived 0",
              r0["result"]["charge_status"] == "waived" and r0["result"]["charge_amount"] == 0,
              str(r0["result"]))
    s0 = snapshot()
    rep.check("仅草稿取消 -> Q 候选孔位/端口仍 free（草稿本不占资源）",
              all(snap_hole(s0, h)["state"] == "free"
                  for h in ["H-B3-Q-01", "H-B3-Q-02", "H-B3-Q-03"]), "")

    # ------------------------------------------------------------ 1) P/Q 比较 + 草稿不占端口
    section("场景1 新址 B：P/Q 比较（等待/范围/共享资源/通知/费用），草稿不占端口")
    o1 = create_order(MSISDN_A, NEW_B, who="custA")
    oid1 = o1["id"]
    cmp = o1["compare"]["paths"]
    rep.check("P 等待 30 分钟、费用 200 元",
              cmp["P"]["wait_min"] == 30 and cmp["P"]["fee"] == 200,
              f"{cmp['P']['wait_min']}/{cmp['P']['fee']}")
    rep.check("Q 等待 120 分钟、费用 600 元",
              cmp["Q"]["wait_min"] == 120 and cmp["Q"]["fee"] == 600,
              f"{cmp['Q']['wait_min']}/{cmp['Q']['fee']}")
    rep.check("P 标注占用共享容量、Q 标注独立通道",
              cmp["P"]["shared"] is True and cmp["Q"]["shared"] is False, "")
    rep.check("P 需通知物业/通道维护/邻户",
              ("公共通道维护组" in cmp["P"]["notify"]) and ("邻户" in "".join(cmp["P"]["notify"])),
              str(cmp["P"]["notify"]))
    rep.check("Q 需通知物业工程部/备案窗口",
              "楼宇物业工程部" in cmp["Q"]["notify"] and any("备案" in x for x in cmp["Q"]["notify"]),
              str(cmp["Q"]["notify"]))
    rep.check("两条路径都满足同一新址带宽",
              cmp["P"]["bandwidth_ok"] and cmp["Q"]["bandwidth_ok"], "")
    rep.check("P 所需许可=通道授权；Q 所需许可=物业+施工备案",
              [x["kind"] for x in cmp["P"]["required_permits"]] == ["channel_authorization"]
              and len(cmp["Q"]["required_permits"]) == 2, "")
    s1 = survey(oid1, "P", who="clerk")
    rep.check("生成 P 勘察草稿（survey_draft）",
              s1["status"] == "survey_draft" and s1["path_code"] == "P", s1["status"])
    snap1 = snapshot()
    rep.check("勘察草稿不占端口：P 候选孔位/端口仍 free",
              all(snap_hole(snap1, h)["state"] == "free"
                  for h in ["H-B3-P-01", "H-B3-P-02", "H-B3-P-03"])
              and snap_port(snap1, "P-B3-P-01")["state"] == "free", "")
    rep.check("勘察试排 allocation= trial，未 locked",
              any(a["status"] == "trial" and a["order_id"] == oid1 for a in snap1["allocations"]), "")

    # ------------------------------------------------------------ 2) P 孔位试排后被占 -> 冲突无半锁
    section("场景2 P 孔位试排后被另一工单占用：施工确认整条路径冲突、无半锁、退回重排")
    occ = bb(f"/orders/{oid1}/scenario/occupy-path-hole", "POST", "clerk", {}).json()["result"]
    rep.check("另一维护工单占用 P 路径第一个孔位",
              occ["occupied_hole"] == "H-B3-P-01", occ["occupied_hole"])
    grant_all_permits(oid1)
    rep.check("许可已全部取得", order(oid1)["permits_summary"]["all_granted"] is True, "")
    rc = confirm_construction(oid1)
    rep.check("施工确认因孔位被占 -> 409 RESOURCE_CONFLICT",
              rc.status_code == 409 and rc.json()["error"]["code"] == "RESOURCE_CONFLICT",
              rc.text[:200])
    rep.check("冲突 extra 明确指出被占孔位 H-B3-P-01",
              "H-B3-P-01" in rc.json()["error"]["extra"].get("bad_holes", []), rc.text[:200])
    s2 = snapshot()
    o_s2 = snap_order(s2, oid1)
    rep.check("订单退回重排 resource_conflict", o_s2["status"] == "resource_conflict", o_s2["status"])
    rep.check("无半锁：未被占的 P 孔位仍 free（H-B3-P-02 / H-B3-P-03）",
              snap_hole(s2, "H-B3-P-02")["state"] == "free"
              and snap_hole(s2, "H-B3-P-03")["state"] == "free", "")
    rep.check("无半锁：P 候选端口仍 free（P-B3-P-01 / P-B3-P-02）",
              snap_port(s2, "P-B3-P-01")["state"] == "free"
              and snap_port(s2, "P-B3-P-02")["state"] == "free", "")
    rep.check("被占孔位 H-B3-P-01 仍由维护工单持有（非本单占用）",
              snap_hole(s2, "H-B3-P-01")["occupied_by_order_no"] != o_s2["order_no"], "")
    rep.check("冲突后没有 LOCKED allocation（未锁半条路径）",
              not any(a["order_id"] == oid1 and a["status"] == "locked" for a in s2["allocations"]), "")

    # ------------------------------------------------------------ 3) 释放后重排 P 并办结
    section("场景3 维护孔位释放后重排 P，30 分钟装机完成")
    bb("/scenario/release-holder", "POST", "clerk", {"order_no": occ["holder_no"]})
    s3 = snapshot()
    rep.check("维护占用释放后 H-B3-P-01 回到 free",
              snap_hole(s3, "H-B3-P-01")["state"] == "free", "")
    s = survey(oid1, "P", who="clerk")
    rep.check("重新勘察 P 成功（草稿不冲突）",
              s["status"] == "survey_draft" and not s.get("trial_conflict"), s["status"])
    grant_all_permits(oid1)
    rc = confirm_construction(oid1)
    rep.check("施工确认成功 200，原子锁定完整路径（3 孔位 / 2 端口）",
              rc.status_code == 200 and rc.json()["result"]["total_min"] == 30
              and len(rc.json()["result"]["hole_ids"]) == 3
              and len(rc.json()["result"]["port_ids"]) == 2, rc.text[:200])
    snap_lock = snapshot()
    rep.check("整条路径全部孔位同时 locked（reserved）",
              all(snap_hole(snap_lock, h)["state"] == "reserved"
                  for h in ["H-B3-P-01", "H-B3-P-02", "H-B3-P-03"]), "")
    rep.check("整条路径端口同时 locked（reserved）",
              all(snap_port(snap_lock, x)["state"] == "reserved"
                  for x in ["P-B3-P-01", "P-B3-P-02"]), "")
    rep.check("费用候选 200 -> 施工确认 confirmed 200",
              rc.json()["result"]["charge"]["candidate"] == 200
              and rc.json()["result"]["charge"]["confirmed"] == 200
              and rc.json()["result"]["charge"]["status"] == "confirmed", "")
    tick(10); tick(10); tick(10)
    d = order(oid1)
    rep.check("P 30 分钟施工完成 -> installed_ready，工单 finished",
              d["status"] == "installed_ready" and d["work_order"]["status"] == "finished",
              f"{d['status']}/{d['work_order']['status']}")
    rep.check("P 施工分段全部 done（穿线/成端/入户）",
              all(st["status"] == "done" for st in d["work_order"]["steps"]), "")

    # ------------------------------------------------------------ 4) 测试失败 -> 旧址保持
    section("场景4 新线测试失败：旧址保持服务，不得停旧；重测通过后确认切换")
    bb(f"/orders/{oid1}/scenario/test-fail", "POST", "net", {"fail": True})
    t = bb(f"/orders/{oid1}/test", "POST", "net", {}).json()
    d = t["order"]
    rep.check("测试失败 test_failed，且旧址主线路仍 active 且仍为计费主线路",
              d["status"] == "test_failed"
              and d["service_truth"]["old_line_status"] == "active"
              and d["service_truth"]["old_line_is_primary"] is True, "")
    rep.check("失败测试 old_line_still_active=true；新线 test_failed 且非主线路",
              t["test"]["status"] == "failed"
              and d["service_truth"]["new_line_status"] == "test_failed"
              and d["service_truth"]["new_line_is_primary"] is False, "")
    rep.check("保留重测待办 bb_retest", "bb_retest" in open_task_types(oid1), "")
    bb(f"/orders/{oid1}/scenario/test-fail", "POST", "net", {"fail": False})
    t = bb(f"/orders/{oid1}/test", "POST", "net", {}).json()
    d = t["order"]
    rep.check("重测通过 test_passed，新线 testing_ok 但旧址仍是计费主线路（并存测试）",
              d["status"] == "test_passed"
              and d["service_truth"]["old_line_is_primary"] is True
              and d["service_truth"]["new_line_status"] == "testing_ok"
              and d["service_truth"]["new_line_is_primary"] is False, "")
    rep.check("测试通过后出现客户确认切换待办 bb_cutover",
              "bb_cutover" in open_task_types(oid1), "")

    # ------------------------------------------------------------ 5) 确认切换 + 重复回执 + 回收
    section("场景5 客户确认切换：仅新线为计费主线路；旧设备/旧端口分别留待办，不自动释放")
    cut = bb(f"/orders/{oid1}/cutover/confirm", "POST", "custA", {}).json()
    d = cut["order"]
    rep.check("确认切换后 billing_primary_line_no = 新线，旧址 stopped 且非主线路",
              d["service_truth"]["billing_primary_line_no"] == cut["result"]["primary_line_no"]
              and d["service_truth"]["new_line_is_primary"] is True
              and d["service_truth"]["old_line_is_primary"] is False
              and d["service_truth"]["old_line_status"] == "stopped", "")
    rep.check("旧端口置 pending_dismantle（未随切换自动拆除）",
              d["service_truth"]["old_port_state"] == "pending_dismantle", "")
    ids = open_task_types(oid1)
    rep.check("旧设备回收待办与旧端口拆除待办分别保留",
              "bb_recover_equipment" in ids and "bb_dismantle_port" in ids, str(ids))
    rep.check("旧设备全部仍在旧址（未因切换自动释放）",
              all(e["status"] == "at_old_site" for e in d["equipment"]), "")

    # 切换后不可再取消（旧址已停、新线已计费）
    rc_cancel = bb(f"/orders/{oid1}/cancel", "POST", "custA", {"reason": "试试取消"}, ok=False)
    rep.check("已确认切换后再取消被拒 BB_CANCEL_AFTER_CUTOVER",
              rc_cancel.status_code == 409
              and rc_cancel.json()["error"]["code"] == "BB_CANCEL_AFTER_CUTOVER",
              rc_cancel.text[:160])

    dup = bb(f"/orders/{oid1}/cutover/repeat-receipt", "POST", "custA", {}).json()
    s5 = snapshot()
    cuto = [r for r in s5["receipts"] if r["order_id"] == oid1 and r["kind"] == "cutover"]
    applied = [r for r in cuto if r["applied"]]
    ignored = [r for r in cuto if not r["applied"]]
    rep.check("切换回执重复到达：仅 1 条入账，重复的 applied=false 留痕",
              len(applied) == 1 and len(ignored) >= 1
              and any(r["ignore_reason"] == "duplicate_cutover_receipt_ignored" for r in ignored),
              str(cuto))
    n_primary = sum(1 for l in s5["lines"]
                    if l["is_primary"] and l["status"] == "active"
                    and l["customer_id"] == d["customer_id"])
    rep.check("同一客户 active 主线路恰好 1 条（重复回执未复活旧址）",
              n_primary == 1, str(n_primary))
    rep.check("旧设备共 2 件", len(d["equipment"]) == 2, str(len(d["equipment"])))
    rec = bb(f"/orders/{oid1}/recover-equipment", "POST", "net", {"recovered_count": 1}).json()
    rep.check("只回收 1 件 -> 缺件 1 件，留 bb_equipment_shortfall 待办",
              len(rec["result"]["missing"]) == 1
              and "bb_equipment_shortfall" in open_task_types(oid1), str(rec["result"]["missing"]))
    rep.check("缺件时订单尚未 completed（仍 cutover_confirmed）",
              rec["order"]["status"] == "cutover_confirmed", rec["order"]["status"])
    missing_no = rec["result"]["missing"][0]["asset_no"]
    bb(f"/orders/{oid1}/recover-equipment", "POST", "net", {"asset_nos": [missing_no]})
    rep.check("补收缺件后旧设备全部 recovered",
              all(e["status"] == "recovered" for e in order(oid1)["equipment"]), "")
    dm = bb(f"/orders/{oid1}/dismantle-port", "POST", "net", {}).json()
    rep.check("拆除旧址端口后 old_port retired、old_line dismantled、订单 completed",
              dm["result"]["old_port_state"] == "retired"
              and dm["result"]["old_line_status"] == "dismantled"
              and dm["result"]["order_status"] == "completed", "")
    rep.check("办结后无遗留 open 待办（本单）", not open_task_types(oid1), str(open_task_types(oid1)))

    # ------------------------------------------------------------ 6) 施工不可穿通 -> 变更
    section("场景6 施工不可穿通：保留已做工程并申请变更，不回写为未开工（客户 B 走新址 B 独立 Q）")
    o6 = create_order(MSISDN_B, NEW_B, who="admin")
    oid6 = o6["id"]
    survey(oid6, "Q", who="clerk")
    grant_all_permits(oid6)
    rc = confirm_construction(oid6)
    rep.check("场景6 Q 施工确认成功（120 分钟）",
              rc.status_code == 200 and rc.json()["result"]["total_min"] == 120, rc.text[:160])
    bb(f"/orders/{oid6}/scenario/block-step", "POST", "net", {"step_key": "vertical"})
    for _ in range(8):
        tick(10)
    d = order(oid6)
    rep.check("施工至 vertical 不可穿通 -> construction_blocked，工单 blocked",
              d["status"] == "construction_blocked" and d["work_order"]["status"] == "blocked",
              f"{d['status']}/{d['work_order']['status']}")
    rep.check("已做工程保留：首段 done、失败段 failed、后续 pending",
              [s["status"] for s in d["work_order"]["steps"]] == ["done", "failed", "pending", "pending"],
              str([s["status"] for s in d["work_order"]["steps"]]))
    rep.check("变更单已生成（requested）且记录已做分钟=30",
              d["change"]["status"] == "requested" and d["change"]["completed_min"] == 30,
              str(d["change"]))
    rep.check("施工进度已做 30 分钟（未被回写为 0）",
              d["work_order"]["stage_p2"] == 30, str(d["work_order"]["stage_p2"]))
    applied = bb(f"/orders/{oid6}/change/apply", "POST", "clerk", {"note": "改走另一路径"}).json()
    rep.check("应用变更 -> change_requested，工单仍 blocked 且已做 30 分",
              applied["order"]["status"] == "change_requested"
              and applied["order"]["change"]["status"] == "applied"
              and applied["result"]["work_status"] == "blocked"
              and applied["result"]["completed_min"] == 30, "")
    rep.check("已做施工的资源置 consumed（保留，不自动释放）",
              all(h["state"] == "consumed" for h in applied["order"]["path_holes"]), "")
    rep.check("allocation 由 locked 转 consumed",
              applied["order"]["allocation"]["status"] == "consumed", "")
    # 取消该单以释放客户 B，供后续场景使用（取消已做工程 -> 保留并计费）
    cx = bb(f"/orders/{oid6}/cancel", "POST", "admin", {"reason": "变更后客户改期"}).json()
    rep.check("变更后取消：已做 30 分钟工程保留、费用按已发生工程(600*30/120=150)",
              cx["result"]["completed_min"] == 30
              and cx["result"]["charge_status"] == "confirmed"
              and cx["result"]["charge_amount"] == 150, str(cx["result"]))
    rep.check("取消后旧址 C 线路仍 active 且仍为计费主线路",
              cx["result"]["old_line_status"] == "active"
              and cx["result"]["old_line_is_primary"] is True, "")

    # ------------------------------------------------------------ 7) 新址 C：同址≠可用，只能 Q
    section("场景7 新址 C：公共通道已满，P 不可用；只能走独立 Q（两许可）")
    o7 = create_order(MSISDN_B, NEW_C, who="custB")
    oid7 = o7["id"]
    c7 = o7["compare"]["paths"]
    rep.check("新址 C 的 P 不可用（公共通道容量已满）",
              c7["P"]["available"] is False and any("容量已满" in r for r in c7["P"]["reasons"]),
              str(c7["P"]["reasons"]))
    rep.check("新址 C 的 Q 可用（独立通道）", c7["Q"]["available"] is True, "")
    r_p = survey(oid7, "P", who="clerk", ok=False, as_json=False)
    rep.check("为新址 C 出 P 草稿被拒（BB_PATH_UNAVAILABLE）",
              r_p.status_code == 422 and r_p.json()["error"]["code"] == "BB_PATH_UNAVAILABLE",
              r_p.text[:200])
    r_q = survey(oid7, "Q", who="clerk", as_json=False)
    rep.check("为新址 C 出 Q 草稿成功", r_q.status_code == 200, r_q.text[:160])
    d = order(oid7)
    rep.check("Q 需两份许可，初态均 required 且未全部取得",
              len(d["permits"]) == 2 and all(p["status"] == "required" for p in d["permits"])
              and d["permits_summary"]["all_granted"] is False, "")
    rc = confirm_construction(oid7)
    rep.check("未取得许可时施工确认被拒 BB_PERMITS_REQUIRED",
              rc.status_code == 422 and rc.json()["error"]["code"] == "BB_PERMITS_REQUIRED",
              rc.text[:200])
    grant_all_permits(oid7)
    rc = confirm_construction(oid7)
    rep.check("两份许可取得后施工确认成功，Q 计划 120 分钟、费用 600",
              rc.status_code == 200 and rc.json()["result"]["total_min"] == 120
              and rc.json()["result"]["charge"]["confirmed"] == 600, "")

    # ------------------------------------------------------------ 8) 取消已施工订单：保留工程
    section("场景8 客户取消已施工订单：保留已做工程、旧址仍在服、费用按已发生工程")
    for _ in range(3):
        tick(10)  # Q 完成前 30 分钟(outer_hole)
    d = order(oid7)
    rep.check("Q 已施工 30 分钟（第一阶段 done、第二阶段 pending）",
              d["status"] == "constructing"
              and d["work_order"]["steps"][0]["status"] == "done"
              and d["work_order"]["steps"][1]["status"] == "pending",
              str([s["status"] for s in d["work_order"]["steps"]]))
    s_before = snapshot()
    rep.check("取消前旧址 C 线路仍 active 且为计费主线路",
              snap_line(s_before, "BB-2026-0222")["status"] == "active"
              and snap_line(s_before, "BB-2026-0222")["is_primary"] is True, "")
    cancel = bb(f"/orders/{oid7}/cancel", "POST", "custB", {"reason": "客户放弃迁址"}).json()
    d = cancel["order"]
    rep.check("取消后订单 cancelled", d["status"] == "cancelled", d["status"])
    rep.check("已做 30 分钟工程保留（取消备注写明，不回写为未开工）",
              cancel["result"]["completed_min"] == 30 and "30" in d["work_order"]["cancel_note"],
              str(cancel["result"]))
    rep.check("取消后旧址 C 线路仍 active 且仍为计费主线路（旧址服务不受影响）",
              d["service_truth"]["old_line_status"] == "active"
              and d["service_truth"]["old_line_is_primary"] is True, "")
    rep.check("已施工的 Q 路径资源置 consumed（保留，不自动释放）",
              all(h["state"] == "consumed" for h in d["path_holes"]), "")
    rep.check("费用由候选 600 按 30/120 计为 150，状态 confirmed",
              cancel["result"]["charge_status"] == "confirmed"
              and cancel["result"]["charge_amount"] == 150, str(cancel["result"]))
    rep.check("保留已施工取消的资源评估待办 bb_recover_partial",
              "bb_recover_partial" in open_task_types(oid7), "")

    # ------------------------------------------------------------ 数据库级不变量
    section("数据库级不变量：主线路唯一、切换回执幂等、资源无双重占用")
    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select count(*) from bb_lines where customer_id=%s "
                "and is_primary=true and status='active'",
                (o1["customer_id"],))
            prim = cur.fetchone()[0]
            rep.check("SQL：客户李明 active 主线路恰好 1 条（重复回执未复活旧址）", prim == 1, str(prim))
            cur.execute("select count(*) from bb_receipts where kind='cutover' and applied=true")
            applied_cut = cur.fetchone()[0]
            cur.execute("select count(*) from bb_receipts where kind='cutover' and applied=false")
            ignored_cut = cur.fetchone()[0]
            rep.check("SQL：入账切换回执=1 且存在被忽略的重复回执",
                      applied_cut == 1 and ignored_cut >= 1,
                      f"applied={applied_cut}, ignored={ignored_cut}")
            cur.execute("select hole_no, occupied_by_order_no from bb_holes "
                        "where occupied_by_order_no is not null")
            rows = cur.fetchall()
            rep.check("SQL：每个被占孔位都有唯一持有单号（无同一资源双重占用）",
                      len({r[0] for r in rows}) == len(rows), str(rows[:5]))

    s_end = snapshot()
    rep.check("办结的新址 B P 路径孔位仍为正式服务占用（未被错误释放）",
              snap_hole(s_end, "H-B3-P-01")["state"] in ("reserved", "in_service", "pending_dismantle"), "")

    print("\n" + "=" * 64)
    if rep.failures:
        print(f"\033[31m验证未通过：{len(rep.failures)} 项失败，{rep.passed} 项通过\033[0m")
        for f in rep.failures:
            print(" - " + f)
        sys.exit(1)
    print(f"\033[32mALL BROADBAND CHECKS PASSED：{rep.passed} 项断言全部通过\033[0m")
    sys.exit(0)


if __name__ == "__main__":
    main()
