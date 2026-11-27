// 状态/类型 -> 中文文案与语义色
export const STATUS_META: Record<string, { label: string; tone: string }> = {
  submitted: { label: '已提交', tone: 'gray' },
  identity_failed: { label: '身份核验失败', tone: 'red' },
  pending_assignment: { label: '待分配新卡', tone: 'amber' },
  card_assigned: { label: '已分配卡', tone: 'blue' },
  preparing: { label: '配置准备中', tone: 'blue' },
  prepare_failed: { label: '准备失败/不兼容', tone: 'red' },
  prepared: { label: '新配置就绪(未激活)', tone: 'teal' },
  loss_reporting: { label: '挂失处理中', tone: 'amber' },
  loss_reported: { label: '已挂失', tone: 'amber' },
  stopping_old: { label: '停旧处理中', tone: 'blue' },
  stop_old_unknown: { label: '停旧结果未知', tone: 'red' },
  old_stopped: { label: '旧卡已停用', tone: 'amber' },
  enabling_new: { label: '启新处理中', tone: 'blue' },
  enable_rejected: { label: '启用被拒·待刷新配置', tone: 'red' },
  active_pending_confirm: { label: '新卡已激活·待客户确认', tone: 'teal' },
  confirmed: { label: '客户已确认可用', tone: 'teal' },
  settled: { label: '已结清办结', tone: 'green' },
  cancelled: { label: '已取消', tone: 'gray' },
  exchange_requested: { label: '受控退换中', tone: 'amber' },
  exchanged: { label: '已受控退换', tone: 'gray' },
}

export const CMD_STATUS_META: Record<string, { label: string; tone: string }> = {
  queued: { label: '排队中', tone: 'gray' },
  sent: { label: '已发·待回执', tone: 'blue' },
  succeeded: { label: '成功', tone: 'green' },
  rejected: { label: '拒绝', tone: 'red' },
  unknown: { label: '结果未知', tone: 'red' },
}

export const KIND_LABEL: Record<string, string> = {
  report_loss: '挂失',
  prepare_profile: '准备配置(2分钟)',
  stop_credential: '停旧凭据(1分钟)',
  enable_credential: '启用新凭据(1分钟)',
  query_command: '查询原指令',
  refresh_profile: '刷新配置',
}

export const REASON_LABEL: Record<string, string> = {
  normal_upgrade: '正常升级换卡（旧卡在手）',
  terminal_change: '更换终端/不兼容',
  damaged: '卡片损坏',
  lost: '客户报失（必须先挂失）',
}

export const STRATEGY_LABEL: Record<string, string> = {
  prepare_first: '先备新后停旧（中断 T+3~T+4）',
  stop_first: '先停旧后备新（中断 T+1~T+4）',
}

export const CARD_STATUS_META: Record<string, { label: string; tone: string }> = {
  in_stock: { label: '在库', tone: 'green' },
  reserved: { label: '已预留', tone: 'blue' },
  in_use: { label: '在用', tone: 'teal' },
  retired: { label: '旧卡已退役', tone: 'gray' },
  released: { label: '已释放', tone: 'gray' },
  quarantine: { label: '隔离/退换', tone: 'red' },
}

export const CRED_STATUS_META: Record<string, { label: string; tone: string }> = {
  active: { label: '当前有效', tone: 'green' },
  preparing: { label: '制作中', tone: 'blue' },
  prepared: { label: '未激活就绪', tone: 'teal' },
  prepare_rejected: { label: '制作被拒', tone: 'red' },
  stopped: { label: '已停用', tone: 'gray' },
  loss_blocked: { label: '挂失停用', tone: 'red' },
  returned: { label: '退换退回', tone: 'gray' },
}

export const TASK_ASSIGNEE_LABEL: Record<string, string> = {
  clerk: '营业员',
  network: '网络办理员',
  customer: '客户',
}

export function fmtDT(s?: string | null): string {
  if (!s) return '—'
  return s.replace('T', ' ').slice(5, 16)
}
export function fmtFull(s?: string | null): string {
  if (!s) return '—'
  return s.replace('T', ' ').slice(0, 16)
}

// ---------------------------------------------------------------- 宽带移机

export const BB_STATUS_META: Record<string, { label: string; tone: string }> = {
  submitted: { label: '已提交·待工勘', tone: 'gray' },
  survey_draft: { label: '勘察草稿(未占资源)', tone: 'blue' },
  resource_conflict: { label: '施工确认冲突·退回重排', tone: 'red' },
  change_requested: { label: '变更已申请·待重排', tone: 'amber' },
  constructing: { label: '施工中', tone: 'blue' },
  construction_blocked: { label: '施工不可穿通·已保留工程', tone: 'red' },
  installed_ready: { label: '装机就绪·待验收', tone: 'teal' },
  test_failed: { label: '新线验收失败', tone: 'red' },
  test_passed: { label: '新线通过·待客户确认切换', tone: 'teal' },
  cutover_confirmed: { label: '已确认切换·旧设备/端口待办', tone: 'amber' },
  completed: { label: '已办结', tone: 'green' },
  cancelled: { label: '已取消', tone: 'gray' },
}

export const BB_PATH_LABEL: Record<string, string> = {
  P: 'P 复用已验收公共通道',
  Q: 'Q 新建独立通道',
}

export const BB_HOLE_STATE: Record<string, { label: string; tone: string }> = {
  free: { label: '空闲', tone: 'green' },
  reserved: { label: '已锁定/维护占用', tone: 'blue' },
  in_service: { label: '在服占用', tone: 'teal' },
  pending_dismantle: { label: '待拆除', tone: 'amber' },
  consumed: { label: '已施工保留', tone: 'purple' },
  retired: { label: '已拆除', tone: 'gray' },
  faulty: { label: '故障', tone: 'red' },
}

export const BB_WORK_STEP: Record<string, { label: string; tone: string }> = {
  pending: { label: '待施工', tone: 'gray' },
  done: { label: '已完成', tone: 'green' },
  failed: { label: '不可穿通', tone: 'red' },
  cancelled: { label: '已取消', tone: 'gray' },
}

export const BB_LINE_STATUS: Record<string, { label: string; tone: string }> = {
  active: { label: '在服', tone: 'green' },
  provisioned: { label: '已装·未验收', tone: 'blue' },
  testing_ok: { label: '测试通过·并存', tone: 'teal' },
  test_failed: { label: '测试失败', tone: 'red' },
  stopped: { label: '已停服务', tone: 'amber' },
  cancelled: { label: '已取消', tone: 'gray' },
  dismantled: { label: '已拆除', tone: 'gray' },
}

export const BB_PERMIT_STATUS: Record<string, { label: string; tone: string }> = {
  required: { label: '待取得', tone: 'amber' },
  requested: { label: '已申请', tone: 'blue' },
  granted: { label: '已取得', tone: 'green' },
}

export const BB_EQUIP_STATUS: Record<string, { label: string; tone: string }> = {
  at_old_site: { label: '待在旧址', tone: 'amber' },
  recovered: { label: '已回收收验', tone: 'green' },
  missing: { label: '缺件待追缴', tone: 'red' },
  written_off: { label: '已核销', tone: 'gray' },
}

export const BB_CHARGE_STATUS: Record<string, { label: string; tone: string }> = {
  candidate: { label: '候选费用', tone: 'gray' },
  confirmed: { label: '已确认应收', tone: 'green' },
  waived: { label: '已豁免', tone: 'gray' },
}

export function bbMoney(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  return `¥${v}`
}
