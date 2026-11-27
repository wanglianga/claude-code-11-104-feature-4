"""重建并写入全套虚构演练数据。

所有号码、证件、ICCID、回执均为虚构，不接触任何真实通信账户。
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import Base, SessionLocal, engine
from .enums import CardStatus, CommandKind, CommandStatus, CredentialStatus, Role, TaskAssignee, TaskStatus
from .models import (
    BenefitLedger,
    CommandReceipt,
    Credential,
    Customer,
    NetworkCommand,
    PhoneNumber,
    Plan,
    SimCard,
    SimClock,
    Terminal,
    TaskItem,
    User,
    # 宽带移机
    BbChannel,
    BbHolder,
    BbHole,
    BbLine,
    BbPort,
    BbSite,
)
from .services.clock import SEED_NOW


def reset_and_seed() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        _seed(db)
        db.commit()
    finally:
        db.close()


def seed_if_empty() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(SimClock).count() == 0:
            _seed(db)
            db.commit()
    finally:
        db.close()


def _seed(db: Session) -> None:
    clock = SimClock(id=1, now_sim=SEED_NOW, auto=settings.sim_auto_start, seq=100)
    db.add(clock)

    # ---------------- 账号 ----------------
    clerk = User(
        username="clerk01", password="test1234", display_name="王岚",
        role=Role.CLERK, contact=settings.support_clerk,
    )
    netop = User(
        username="net01", password="test1234", display_name="陈工",
        role=Role.NETWORK, contact=settings.support_network,
    )
    admin = User(username="admin", password="admin123", display_name="系统管理员", role=Role.ADMIN)
    db.add_all([clerk, netop, admin])

    # ---------------- 套餐（虚构） ----------------
    plan4g = Plan(
        code="PLAN_4G_99", name="惠享4G套餐99元", data_mb=20480, voice_min=300,
        permissions=["VoLTE", "基础客服"], monthly_fee=99, version=1,
    )
    plan5g = Plan(
        code="PLAN_5G_199", name="畅享5G套餐199元", data_mb=61440, voice_min=1000,
        permissions=["5G", "VoLTE", "高清通话", "国际漫游", "云盘100G"], monthly_fee=199, version=1,
    )
    plan5gplus = Plan(
        code="PLAN_5G_299", name="尊享5G套餐299元", data_mb=122880, voice_min=2000,
        permissions=["5G", "VoLTE", "高清通话", "国际漫游", "机场贵宾厅", "云盘1T"],
        monthly_fee=299, version=1,
    )
    db.add_all([plan4g, plan5g, plan5gplus])
    db.flush()

    # ---------------- 终端（虚构机型库） ----------------
    t_huawei = Terminal(model="Mate70-X", brand="华为", required_form_factor="nano",
                        requires_5g=True, required_profile_type="universal_v2")
    t_iphone = Terminal(model="iPhone-16", brand="苹果", required_form_factor="nano",
                        requires_5g=True, required_profile_type="universal_v2")
    t_old = Terminal(model="Nokia-105", brand="诺基亚", required_form_factor="standard",
                     requires_5g=False, required_profile_type="universal_v2")
    t_watch = Terminal(model="KidsWatch-S3", brand="小星", required_form_factor="micro",
                       requires_5g=False, required_profile_type="universal_v2")
    db.add_all([t_huawei, t_iphone, t_old, t_watch])

    # ---------------- 客户 + 号码 + 在用卡/凭据 ----------------
    people = [
        # msisdn, 姓名, 证件号, 账期日, 已用流量MB, 已用通话, 已用权益次数
        ("13900001111", "李明", "110101199203154321", 6, 12345, 88, 2),
        ("13900002222", "王芳", "310104198811200042", 10, 30500, 210, 1),
        ("13900003333", "赵强", "440305199507077718", 15, 8888, 45, 3),
        ("13900004444", "孙丽", "330106199001256624", 20, 51200, 600, 5),
        ("13900005555", "周杰", "51010719871212331X", 28, 2048, 12, 0),
        ("13900006666", "吴敏", "420106199606068844", 8, 15000, 320, 2),
        ("13900007777", "郑浩", "120103199909091234", 18, 777, 9, 0),
    ]

    stock_cards: list[SimCard] = []
    old_cards: list[tuple[SimCard, Credential, NetworkCommand]] = []
    customers_by_msisdn: dict[str, Customer] = {}

    for idx, (msisdn, name, idno, bill_day, used_data, used_voice, used_benefits) in enumerate(people, start=1):
        customer = Customer(name=name, id_number=idno, verified=True,
                            contact_phone=msisdn, id_type="居民身份证(虚构)")
        db.add(customer)
        db.flush()
        customers_by_msisdn[msisdn] = customer
        user = User(username=msisdn, password="test1234", display_name=name,
                    role=Role.CUSTOMER, customer_id=customer.id,
                    contact=settings.support_hotline)
        db.add(user)

        number = PhoneNumber(
            msisdn=msisdn, customer_id=customer.id, plan_id=plan5g.id, plan_version=1,
            billing_cycle_day=bill_day, cycle_data_used_mb=used_data,
            cycle_voice_used_min=used_voice, benefits_used_count=used_benefits,
        )
        db.add(number)
        db.flush()

        # 已使用权益流水
        for k in range(used_benefits):
            db.add(BenefitLedger(
                number_id=number.id,
                benefit=["机场贵宾厅券", "云盘扩容包", "视频会员月卡"][k % 3],
                amount=1, memo="换卡前本账期已领取/使用",
                used_at_sim=SEED_NOW - timedelta(days=10 + k),
            ))

        iccid = f"898600{idx:04d}000000{idx:06d}"
        old_card = SimCard(
            iccid=iccid, card_no=f"OLD{idx:04d}", form_factor="nano",
            network_gen="5G", profile_type="universal_v2",
            status=CardStatus.IN_USE, stock_batch="BATCH-OLD",
        )
        db.add(old_card)
        db.flush()

        snapshot = {
            "msisdn": msisdn,
            "plan_code": plan5g.code,
            "plan_name": plan5g.name,
            "plan_version": 1,
            "data_mb": plan5g.data_mb,
            "voice_min": plan5g.voice_min,
            "permissions": plan5g.permissions,
            "billing_cycle_day": bill_day,
            "ki_ref": f"KI-FICTION-{idx:04d}",
            "profile_type": "universal_v2",
        }
        cred = Credential(
            credential_code=f"IMSI-FIC-{msisdn[-4:]}00",
            number_id=number.id, card_id=old_card.id, status=CredentialStatus.ACTIVE,
            profile_snapshot=snapshot, profile_plan_version=1,
            created_at_sim=SEED_NOW - timedelta(days=400),
            prepared_at_sim=SEED_NOW - timedelta(days=400, minutes=2),
            activated_at_sim=SEED_NOW - timedelta(days=400),
        )
        db.add(cred)
        db.flush()

        # 历史原始启用指令（“旧启用回执晚到”场景会重放它的迟到回执）
        enable_cmd = NetworkCommand(
            command_no=f"CMD-SEED-EN-{idx:02d}",
            idempotency_key=f"seed-enable-{idx:02d}",
            number_id=number.id, credential_id=cred.id,
            kind=CommandKind.ENABLE_CREDENTIAL, status=CommandStatus.SUCCEEDED,
            request_payload={"msisdn": msisdn, "credential": cred.credential_code, "seed": True},
            response_code="0", response_message="启用成功（历史）",
            fault_mode="normal", duration_min=1, attempt=1,
            queued_at_sim=SEED_NOW - timedelta(days=400, minutes=2),
            sent_at_sim=SEED_NOW - timedelta(days=400, minutes=2),
            estimated_complete_at_sim=SEED_NOW - timedelta(days=400, minutes=1),
            due_at_sim=SEED_NOW - timedelta(days=400, minutes=1),
            completed_at_sim=SEED_NOW - timedelta(days=400, minutes=1),
            adapter_outcome={"outcome": "succeeded", "code": "0"},
            adapter_executed_at_sim=SEED_NOW - timedelta(days=400, minutes=1),
        )
        db.add(enable_cmd)
        db.flush()
        cred.original_enable_command_id = enable_cmd.id

        db.add(CommandReceipt(
            receipt_no=f"RCP-SEED-EN-{idx:02d}",
            command_no=enable_cmd.command_no,
            outcome="succeeded", code="0", message="启用成功（历史回执）",
            raw={"seed": True}, received_at_sim=enable_cmd.completed_at_sim,
            applied=True,
        ))
        old_cards.append((old_card, cred, enable_cmd))

    # ---------------- 虚构新卡库 ----------------
    def add_card(card_no: str, iccid_tail: str, ff: str, gen: str, ptype: str, batch: str):
        c = SimCard(
            iccid=f"8986042026{iccid_tail}", card_no=card_no, form_factor=ff,
            network_gen=gen, profile_type=ptype, status=CardStatus.IN_STOCK, stock_batch=batch,
        )
        db.add(c)
        stock_cards.append(c)
        return c

    # 1 张“深层 profile 不兼容”卡：外形能分配，但网络准备配置会被拒
    add_card("K0001", "0000000001", "nano", "5G", "legacy_v1", "BATCH-2026-A")
    # 充足的通用兼容卡
    for i in range(2, 10):
        add_card(f"K{i:04d}", f"{i:010d}", "nano", "5G", "universal_v2", "BATCH-2026-A")
    add_card("K9001", "9000000001", "nano", "4G", "universal_v2", "BATCH-2026-B")
    add_card("K8001", "8000000001", "micro", "4G", "universal_v2", "BATCH-2026-C")
    add_card("K7001", "7000000001", "standard", "4G", "universal_v2", "BATCH-2026-D")
    add_card("K6001", "6000000001", "esim", "5G", "universal_v2", "BATCH-E")

    # 初始公共待办（让任务中心非空，演示“仍需办理的任务”）
    db.add(TaskItem(
        assignee_role=TaskAssignee.CLERK, type="morning_check",
        title="核对今日预约换卡名单", detail="虚构营业厅：每日开店核对预约与卡库数量。",
        status=TaskStatus.OPEN, created_at_sim=SEED_NOW, action_hint="在营业办理台受理申请",
    ))

    # ---------------- 宽带移机：虚构旧址/新址资源 ----------------
    _seed_broadband(db, customers_by_msisdn)

    # 让外键顺序在 flush 时没问题
    db.flush()

    # 终端变量在上面创建但未使用引用，保留以便 seed 扩展
    _ = (t_huawei, t_iphone, t_old, t_watch, plan4g)


def _seed_broadband(db: Session, customers: dict[str, Customer]) -> None:
    """虚构宽带移机资料：两处旧址、两处新址、公共/独立通道、孔位、端口、邻户在用。

    - 新址【B 区 3 号楼 1203】：可选
        P 复用已验收公共入户通道 SH-CH-A03-01（共享容量 4，已用 3 -> 仅余 1）
        Q 新建独立通道 DE-CH-A03-01（需物业许可 + 施工备案）
    - 新址【C 区 5 号楼 0802】：P 公共通道 SH-CH-B05-01 已满（容量 2/已用 2），
        仅 Q 独立通道可满足带宽；用于“地址相同不代表孔位可用”的演示。

    注意：孔位与端口是逐条可核对的物理资源；同一通道内邻户线路占用的是
    各自的孔位/端口，不能因此推断“本单孔位/端口可用”。P 路径的候选端口
    故意让 P-B3-P-02 被邻户占用，勘察必须在 P-B3-P-01 / P-B3-P-02 中做
    可解释的选择，而不是按地址自动认为可用。
    """
    old_a = BbSite(code="OLD-A1201", role="old", address="虚构·A 区 1 号楼 1201",
                   building="A 区 1 号楼", unit="1201",
                   access_note="旧址：既有入户皮线 + 光猫，搬迁后需拆旧端口并回收设备。")
    old_c = BbSite(code="OLD-C2201", role="old", address="虚构·C 区 2 号楼 2201",
                   building="C 区 2 号楼", unit="2201",
                   access_note="旧址：同楼宇公共通道，光猫与电源适配器待回收。")
    new_b = BbSite(code="NEW-B1203", role="new", address="虚构·B 区 3 号楼 1203",
                   building="B 区 3 号楼", unit="1203",
                   access_note="新址：楼宇有已验收公共入户通道，也可申请独立通道。")
    new_c = BbSite(code="NEW-C0802", role="new", address="虚构·C 区 5 号楼 0802",
                   building="C 区 5 号楼", unit="0802",
                   access_note="新址：公共通道已满，独立通道需物业许可与施工备案。")
    db.add_all([old_a, old_c, new_b, new_c])
    db.flush()

    # 新址 B 公共通道：容量 4，已用 3（邻户在用），仅余 1 个共享名额
    ch_b_shared = BbChannel(
        channel_no="SH-CH-A03-01", site_id=new_b.id, name="B3 号楼公共入户通道（已验收）",
        kind="shared", status="accepted", capacity=4, used_capacity=3,
        scope_note="公共竖向通道，可复用；与邻户共用，占用共享容量并向相关维护告知。",
        notify_parties=["楼宇物业前台", "公共通道维护组", "同通道在服邻户"],
        requires_property_permit=False, acceptance_at_sim=SEED_NOW - timedelta(days=200),
    )
    # 新址 B 独立通道：需物业许可 + 施工备案，不占公共容量
    ch_b_ded = BbChannel(
        channel_no="DE-CH-A03-01", site_id=new_b.id, name="B3 号楼独立入户通道（新建）",
        kind="dedicated", status="planned", capacity=1, used_capacity=0,
        scope_note="按本单新建独立通道，不占公共共享容量；少受邻户施工牵连，但工程与许可更多。",
        notify_parties=["楼宇物业工程部", "消防/弱电备案窗口"],
        requires_property_permit=True,
    )
    # 新址 C 公共通道：容量 2 已满，无法再接入（地址相同≠孔位可用）
    ch_c_shared = BbChannel(
        channel_no="SH-CH-B05-01", site_id=new_c.id, name="C5 号楼公共入户通道（已验收·已满）",
        kind="shared", status="accepted", capacity=2, used_capacity=2,
        scope_note="公共通道容量已满，本单无法复用，必须走独立通道。",
        notify_parties=["楼宇物业前台", "公共通道维护组"],
        requires_property_permit=False, acceptance_at_sim=SEED_NOW - timedelta(days=300),
    )
    ch_c_ded = BbChannel(
        channel_no="DE-CH-B05-01", site_id=new_c.id, name="C5 号楼独立入户通道（新建）",
        kind="dedicated", status="planned", capacity=1, used_capacity=0,
        scope_note="独立通道，需物业许可与施工备案；不受公共通道容量限制。",
        notify_parties=["楼宇物业工程部", "消防/弱电备案窗口"],
        requires_property_permit=True,
    )
    db.add_all([ch_b_shared, ch_b_ded, ch_c_shared, ch_c_ded])
    db.flush()

    def hole(no, site, channel, ffrom, fto, pos, state="free", note=""):
        h = BbHole(hole_no=no, site_id=site.id, channel_id=channel.id if channel else None,
                   floor_from=ffrom, floor_to=fto, position=pos, state=state, note=note)
        db.add(h)
        return h

    def port(no, site, channel, splitter, pos, state="free"):
        p = BbPort(port_no=no, site_id=site.id, channel_id=channel.id if channel else None,
                   splitter=splitter, position=pos, state=state)
        db.add(p)
        return p

    # ------------- 旧址 A：既有资源（主线路在用） -------------
    h_old_a = hole("H-OLD-A-01", old_a, None, "1F 楼道", "12F 弱电井", "旧址既有皮线孔",
                   state="in_service", note="旧址主线路正在使用")
    p_old_a = port("P-OLD-A-07", old_a, None, "OLD-A-SPLT-07", "旧址弱电井 7 号端口",
                   state="in_service")
    # ------------- 旧址 C -------------
    h_old_c = hole("H-OLD-C-01", old_c, None, "1F 楼道", "22F 弱电井", "旧址既有皮线孔",
                   state="in_service", note="旧址主线路正在使用")
    p_old_c = port("P-OLD-C-03", old_c, None, "OLD-C-SPLT-03", "旧址弱电井 3 号端口",
                   state="in_service")
    db.flush()

    # ------------- 新址 B：公共通道（P）路径候选（全部空闲） -------------
    hb1 = hole("H-B3-P-01", new_b, ch_b_shared, "1F 楼道", "3F 弱电井", "公共竖向孔 01",
               note="已验收公共通道，可复用；本单候选")
    hb2 = hole("H-B3-P-02", new_b, ch_b_shared, "3F 弱电井", "12F 弱电井", "公共竖向孔 02",
               note="已验收公共通道，可复用；本单候选")
    hb3 = hole("H-B3-P-03", new_b, ch_b_shared, "12F 弱电井", "1203 户内", "入户口孔 03",
               note="入户口孔，需入户协调；本单候选")
    pb1 = port("P-B3-P-01", new_b, ch_b_shared, "B3-SPLT-A", "12F 分光箱 A 01 口",
               state="free")
    pb2 = port("P-B3-P-02", new_b, ch_b_shared, "B3-SPLT-A", "12F 分光箱 A 02 口",
               state="free")
    # ------------- 新址 B：独立通道（Q）路径候选 -------------
    hb4 = hole("H-B3-Q-01", new_b, ch_b_ded, "1F 外墙", "1F 弱电井", "新建外墙孔 01",
               note="独立通道新建，需物业许可")
    hb5 = hole("H-B3-Q-02", new_b, ch_b_ded, "1F 弱电井", "12F 弱电井", "独立竖向孔 02",
               note="独立通道新建，与邻户无共用")
    hb6 = hole("H-B3-Q-03", new_b, ch_b_ded, "12F 弱电井", "1203 户内", "独立入户孔 03",
               note="独立入户孔，需物业许可")
    pb3 = port("P-B3-Q-01", new_b, ch_b_ded, "B3-SPLT-B", "12F 独立分光箱 B 01 口")
    pb4 = port("P-B3-Q-02", new_b, ch_b_ded, "B3-SPLT-B", "12F 独立分光箱 B 02 口")

    # ------------- 新址 C：公共通道候选（容量已满，仅作“不可用”展示） -------------
    hc1 = hole("H-C5-P-01", new_c, ch_c_shared, "1F 楼道", "8F 弱电井", "公共竖向孔 01")
    hc2 = hole("H-C5-P-02", new_c, ch_c_shared, "8F 弱电井", "6F 弱电井", "公共中段孔 02")
    hc3 = hole("H-C5-P-03", new_c, ch_c_shared, "6F 弱电井", "802 户内", "公共入户口孔 03")
    pc1 = port("P-C5-P-01", new_c, ch_c_shared, "C5-SPLT-A", "8F 分光箱 A 01 口")
    pc0 = port("P-C5-P-02", new_c, ch_c_shared, "C5-SPLT-A", "8F 分光箱 A 02 口",
               state="in_service")  # 邻户已占用：地址相同≠端口可用
    pc0.occupied_by_order_no = "BB-OTHER-C5-01"

    # ------------- 新址 C：独立通道（Q） -------------
    hc4 = hole("H-C5-Q-01", new_c, ch_c_ded, "1F 外墙", "1F 弱电井", "新建外墙孔 01")
    hc5 = hole("H-C5-Q-02", new_c, ch_c_ded, "1F 弱电井", "8F 弱电井", "独立竖向孔 02")
    hc6 = hole("H-C5-Q-03", new_c, ch_c_ded, "8F 弱电井", "802 户内", "独立入户孔 03")
    pc2 = port("P-C5-Q-01", new_c, ch_c_ded, "C5-SPLT-B", "8F 独立分光箱 B 01 口")
    pc3 = port("P-C5-Q-02", new_c, ch_c_ded, "C5-SPLT-B", "8F 独立分光箱 B 02 口")
    # 邻户在建独立通道，Q 施工需与其维护窗口错开（告知对象）
    hc7 = hole("H-C5-Q-N1", new_c, ch_c_ded, "1F 弱电井", "8F 弱电井", "邻户独立孔 01",
               note="邻户在建，独立通道施工需与其维护窗口错开")
    db.flush()

    # 邻户线路（不属于本演练客户）：占用各自的孔位/端口。
    # 注意：B 公共通道候选孔位/端口初始全部空闲——P 路径“可用”是可解释的试排结果；
    # “P 孔位在试排后被另一工单占用”由场景接口显式构造，而不是种子默认冲突。
    other_b = BbLine(
        line_no="BB-OTHER-B3-01", customer_id=list(customers.values())[1].id,
        speed_mbps=1000, product="家庭宽带1000M", site_id=new_b.id,
        status="active", is_primary=True,
        access_hole_id=hole("H-B3-P-N1", new_b, ch_b_shared, "1F 楼道", "12F 弱电井",
                            "邻户既有孔 01", state="in_service").id,
        access_port_id=port("P-B3-P-N1", new_b, ch_b_shared, "B3-SPLT-A",
                            "邻户既有 12F 分光箱口", state="in_service").id,
        created_at_sim=SEED_NOW - timedelta(days=90),
    )
    db.add(other_b)
    # 新址 C 公共通道邻户在用线路（含候选端口 P-C5-P-02 已被邻户占用）
    other_c = BbLine(
        line_no="BB-OTHER-C5-01", customer_id=list(customers.values())[1].id,
        speed_mbps=1000, product="家庭宽带1000M", site_id=new_c.id,
        status="active", is_primary=True,
        access_hole_id=hole("H-C5-P-N1", new_c, ch_c_shared, "1F 楼道", "8F 弱电井",
                            "邻户既有孔 01", state="in_service").id,
        access_port_id=pc0.id,
        created_at_sim=SEED_NOW - timedelta(days=100),
    )
    db.add(other_c)
    db.flush()

    # 维护工单占位：C 区独立通道的邻户在建孔位（Q 施工需错开维护窗口的告知对象）。
    # B 区 P 路径不预先占用，保持“试排可用、施工确认时才可能冲突”的可演示状态。
    maint = BbHolder(
        kind="maintenance", holder_type="maintenance", order_no="MT-2026-0011",
        site_id=new_c.id, channel_id=ch_c_ded.id,
        holes=[hc7.id], ports=[], reason="C 区独立通道邻户在建，维护窗口隔离",
        state="active", occupies_capacity=False, created_at_sim=SEED_NOW - timedelta(hours=2),
    )
    db.add(maint)
    hc7.occupied_by_order_no = maint.order_no
    db.flush()

    # ------------- 客户宽带旧线路 -------------
    line_a = BbLine(
        line_no="BB-2026-0111", customer_id=customers["13900001111"].id,
        speed_mbps=1000, product="家庭宽带1000M", site_id=old_a.id,
        status="active", is_primary=True, access_hole_id=h_old_a.id,
        access_port_id=p_old_a.id, created_at_sim=SEED_NOW - timedelta(days=400),
    )
    line_c = BbLine(
        line_no="BB-2026-0222", customer_id=customers["13900002222"].id,
        speed_mbps=1000, product="家庭宽带1000M", site_id=old_c.id,
        status="active", is_primary=True, access_hole_id=h_old_c.id,
        access_port_id=p_old_c.id, created_at_sim=SEED_NOW - timedelta(days=300),
    )
    db.add_all([line_a, line_c])
    db.flush()
    h_old_a.occupied_by_order_no = line_a.line_no
    p_old_a.occupied_by_order_no = line_a.line_no
    h_old_c.occupied_by_order_no = line_c.line_no
    p_old_c.occupied_by_order_no = line_c.line_no
    _ = (hb4, hb5, hb6, pb3, pb4, hc1, hc2, hc3, pc1, hc4, hc5, hc6, pc2, pc3)
