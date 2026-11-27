import React, { useState } from 'react'
import { get } from '../api'
import {
  Badge, Empty, runAction, usePoll,
} from '../ui'
import {
  BB_CHARGE_STATUS, BB_EQUIP_STATUS, BB_HOLE_STATE, BB_LINE_STATUS, BB_PATH_LABEL,
  BB_PERMIT_STATUS, BB_STATUS_META, BB_WORK_STEP, fmtDT, fmtFull, bbMoney,
} from '../labels'
import { post } from '../api'

function StateBars({ o }: { o: any }) {
  const t = o.timeline || {}
  const w = o.work_order
  const items = [
    ['开工', t.construction_started_at_sim, 'blue'],
    ['计划就绪', t.planned_ready_sim, 'gray'],
    ['装机完成', t.installed_at_sim, 'blue'],
    ['验收通过', t.test_passed_at_sim, 'teal'],
    ['客户确认切换', t.cutover_confirmed_at_sim, 'green'],
    ['旧服务停止', t.old_service_stopped_at_sim, 'amber'],
    ['办结', t.completed_at_sim, 'green'],
  ]
  return (
    <div className="chips">
      {items.map(([label, ts, tone]) => (
        <span key={label as string} className={`badge ${ts ? tone : 'gray'}`}>
          {label as string}：{ts ? fmtDT(ts as string) : '—'}
        </span>
      ))}
      {w && <span className="chip">施工工单 {w.work_no} · 已做 {w.stage_p2}/{w.total_min} 分</span>}
    </div>
  )
}

function PathCard({ p, selected, onSelect, disabled }: {
  p: any; selected: boolean; onSelect: () => void; disabled?: boolean
}) {
  return (
    <div className="list-item" style={{
      cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? .55 : 1,
      outline: selected ? '2px solid var(--brand)' : undefined,
    }} onClick={() => !disabled && onSelect()}>
      <div className="row1">
        <b style={{ fontSize: 15 }}>{p.code} · {p.label}</b>
        <span style={{ marginLeft: 'auto' }} className={`badge ${p.available ? 'green' : 'red'}`}>
          {p.available ? '试排可穿通' : '试排不可用'}
        </span>
      </div>
      <div className="grid cols-2" style={{ gap: 8, marginTop: 6 }}>
        <div className="tiny">等待 <b>{p.wait_min} 分钟</b> · 费用 <b>{bbMoney(p.fee)}</b></div>
        <div className="tiny">{p.shared ? '占用共享容量' : '独立通道·不占共享容量'}</div>
      </div>
      <div className="tiny" style={{ marginTop: 4 }}>施工范围：{p.scope}</div>
      <div className="tiny" style={{ marginTop: 4 }}>
        需通知：{p.notify.join('、')}
      </div>
      {p.channel && (
        <div className="tiny" style={{ marginTop: 4 }}>
          通道 {p.channel.channel_no} · 容量 {p.channel.used_capacity}/{p.channel.capacity}（余 {p.channel.available_capacity}）
        </div>
      )}
      <div className="chips" style={{ marginTop: 6 }}>
        {(p.holes || []).map((h: any) => (
          <span key={h.id} className="chip">孔 {h.hole_no} <b style={{ color: h.state === 'free' ? 'var(--green)' : 'var(--red)' }}>{h.state}</b></span>
        ))}
        {(p.ports || []).map((pp: any) => (
          <span key={pp.id} className="chip">口 {pp.port_no} <b style={{ color: pp.state === 'free' ? 'var(--green)' : 'var(--red)' }}>{pp.state}</b></span>
        ))}
      </div>
      <div className="tiny" style={{ marginTop: 6 }}>
        优点：{p.pros}；代价：{p.cons}
      </div>
      {!p.available && p.reasons?.length > 0 && (
        <div className="alert red" style={{ margin: '6px 0 0' }}>{p.reasons.join('；')}</div>
      )}
      <div className="tiny" style={{ marginTop: 6 }}>
        所需许可：{(p.required_permits || []).map((x: any) => x.label).join('、')}
      </div>
    </div>
  )
}

function BbTaskList({ o }: { o: any }) {
  const open = (o.tasks || []).filter((t: any) => t.status === 'open')
  if (!open.length) return <Empty text="暂无未完成待办" />
  return (
    <>
      {open.map((t: any) => (
        <div key={t.id} style={{ padding: '8px 0', borderBottom: '1px dashed var(--line)' }}>
          <div style={{ display: 'flex', gap: 8 }}>
            <span className="badge amber">待办</span>
            <b style={{ fontSize: 13 }}>{t.title}</b>
            <span className="tiny" style={{ marginLeft: 'auto' }}>{t.assignee_role}</span>
          </div>
          <div className="tiny" style={{ marginTop: 3 }}>{t.detail}</div>
        </div>
      ))}
    </>
  )
}

export default function BbOrderDetail({ id, me }: { id: number; me: any }) {
  const { data: o, reload } = usePoll<any>(() => get(`/broadband/orders/${id}`), [id], 1800)
  const [path, setPath] = useState<string>('')
  const [reason, setReason] = useState('')
  if (!o) return <div className="panel"><Empty text="加载宽带移机单中…" /></div>

  const can = (...roles: string[]) => me?.role === 'admin' || roles.includes(me?.role)
  const act = (p: Promise<any>, msg?: string) => runAction(p, msg).then(() => reload()).catch(() => {})

  const compare = o.compare?.paths || {}
  const selPath = path || o.path_code || ''
  const survey = o.survey
  const permits = o.permits || []
  const work = o.work_order
  const charge = o.charge
  const equipment = o.equipment || []

  const canSurvey = ['submitted', 'resource_conflict', 'change_requested', 'survey_draft'].includes(o.status)
  const allPermitsGranted = o.permits_summary?.all_granted
  const canConfirm = survey && survey.status === 'draft'
  const canTest = ['installed_ready', 'test_failed'].includes(o.status)
  const canCutover = o.status === 'test_passed'
  const canRecover = ['cutover_confirmed', 'completed'].includes(o.status)
  const canCancel = !['completed', 'cancelled', 'cutover_confirmed'].includes(o.status)

  async function doSurvey() {
    const target = path || o.path_code
    if (!target) return
    await act(post(`/broadband/orders/${id}/survey`, { path_code: target, chosen_reason: reason || null }),
      `已生成 ${target} 路径勘察草稿（未占用端口）`)
  }

  return (
    <div>
      <div className="panel">
        <div className="panel-title">
          <h3 className="mono">{o.order_no}</h3>
          <Badge meta={BB_STATUS_META} code={o.status} />
          <span className="tiny">{o.customer_name} · {BB_PATH_LABEL[o.path_code] || '未选路径'}</span>
          <div className="right">
            {canCancel && can('customer', 'clerk') && (
              <button className="btn sm red"
                onClick={() => {
                  const r = prompt('取消原因（已施工部分会保留已做工程，不回写为未开工）：',
                    o.status === 'construction_blocked' ? '客户改期' : '客户放弃迁址')
                  if (r !== null) act(post(`/broadband/orders/${id}/cancel`, { reason: r }), '已取消')
                }}>
                取消移机
              </button>
            )}
          </div>
        </div>
        <div className="hero-note">
          旧址 <b>{o.old_site?.address}</b> → 新址 <b>{o.new_site?.address}</b>；
          要求带宽 {o.desired_speed_mbps}M。失败联系人：{o.failure_contact}
        </div>
        <StateBars o={o} />

        <div className="grid cols-2 section-gap" style={{ gap: 12 }}>
          <div className="alert blue" style={{ margin: 0 }}>
            <b>旧址服务真相</b>：{o.old_line?.line_no}
            {' '}<Badge meta={BB_LINE_STATUS} code={o.old_line?.status || 'stopped'} />
            {o.old_line?.is_primary && <span className="badge green" style={{ marginLeft: 6 }}>当前计费主线路</span>}
            <div className="tiny">旧端口 {o.old_port?.port_no || '—'} · <Badge meta={BB_HOLE_STATE} code={o.old_port?.state || 'free'} /></div>
            <div className="tiny">旧设备待收验 {o.service_truth?.equipment_pending ?? 0} 件（切换不会自动释放）</div>
          </div>
          <div className="alert teal" style={{ margin: 0, background: '#e3f7f5', borderColor: '#b9e7e2', color: '#0d5b57' }}>
            <b>新线</b>：{o.new_line ? o.new_line.line_no : '尚未开通'}
            {o.new_line && <> <Badge meta={BB_LINE_STATUS} code={o.new_line.status} /></>}
            {o.new_line?.is_primary && <span className="badge green" style={{ marginLeft: 6 }}>正式计费主线路</span>}
            <div className="tiny">当前计费主线路：<b>{o.service_truth?.billing_primary_line_no || '—'}</b></div>
            <div className="tiny">新旧线路允许并存测试，仅客户确认后的那条成为正式主线路。</div>
          </div>
        </div>
      </div>

      {/* 工勘：P/Q 比较与选择 */}
      <div className="panel">
        <div className="panel-title"><h3>工勘：比较 P / Q 并选择路径</h3>
          <span className="sub">两条路径均满足同一新址带宽；草稿只试排不占端口，施工确认时原子锁定整条路径</span></div>
        <div className="note tiny" style={{ marginBottom: 8 }}>{o.compare?.note}</div>
        <div className="grid cols-2" style={{ gap: 12 }}>
          {Object.values(compare).map((p: any) => (
            <PathCard key={p.code} p={p} selected={selPath === p.code}
              disabled={!canSurvey} onSelect={() => setPath(p.code)} />
          ))}
        </div>
        {!compare[selPath]?.available && selPath && (
          <div className="alert red">该路径试排不可用：{compare[selPath]?.reasons?.join('；')}。请选另一条路径。</div>
        )}
        {canSurvey && can('clerk', 'network') && (
          <div className="right-actions" style={{ marginTop: 10 }}>
            <input style={{ width: 360 }} placeholder="工勘选择理由（可选，写入草稿）"
              value={reason} onChange={(e) => setReason(e.target.value)} />
            <button className="btn primary" disabled={!selPath || !compare[selPath]?.available}
              onClick={doSurvey}>
              生成 {selPath || '所选路径'} 勘察草稿
            </button>
          </div>
        )}
        {survey && (
          <div className="alert blue" style={{ marginTop: 10 }}>
            当前草稿：路径 <b>{survey.path_code}</b> · 状态 <b>{survey.status}</b>
            （试排 {survey.planned_duration_min} 分钟 / {bbMoney(survey.planned_fee)}）
            <div className="tiny">选择理由：{survey.chosen_reason}</div>
            {survey.detail?.conflict && <div className="tiny" style={{ color: 'var(--red)' }}>冲突：{survey.detail.conflict}</div>}
          </div>
        )}
        {o.surveys?.length > 1 && (
          <div className="tiny" style={{ marginTop: 6 }}>
            历史草稿：{o.surveys.map((s: any) => `${s.path_code}:${s.status}`).join(' / ')}
          </div>
        )}
      </div>

      {/* 许可 */}
      <div className="panel">
        <div className="panel-title"><h3>许可确认</h3>
          <span className="sub">P 需公共通道授权；Q 需物业许可 + 施工备案</span></div>
        {permits.length === 0 && <Empty text="尚未出工勘草稿，无许可事项" />}
        {permits.map((p: any) => (
          <div key={p.id} className="step-row">
            <div><b>{p.scope}</b><div className="tiny">{p.issuer} · {p.no}</div></div>
            <div><Badge meta={BB_PERMIT_STATUS} code={p.status} /></div>
            <div className="state-line">
              {p.status !== 'granted' && canSurvey && can('clerk', 'network') && (
                <button className="btn sm" onClick={() => act(
                  post(`/broadband/orders/${id}/permits/grant`, { permit_id: p.id }), '许可已取得')}>
                  标记已取得
                </button>
              )}
            </div>
          </div>
        ))}
        {survey && canSurvey && can('clerk', 'network') && (
          <div className="right-actions" style={{ marginTop: 8 }}>
            <button className="btn green" disabled={!allPermitsGranted}
              title={allPermitsGranted ? '原子锁定完整路径并生成施工工单' : '请先取得全部许可'}
              onClick={() => act(post(`/broadband/orders/${id}/confirm-construction`, {}),
                '施工确认：已原子锁定整条路径并生成施工工单')}>
              施工确认（原子锁定完整路径）
            </button>
            {!allPermitsGranted && <span className="tiny">还有许可未取得，施工确认会被拒绝（BB_PERMITS_REQUIRED）</span>}
          </div>
        )}
      </div>

      {/* 施工 */}
      {work && (
        <div className="panel">
          <div className="panel-title"><h3>施工工单 {work.work_no}</h3>
            <Badge meta={{ started: { label: '施工中', tone: 'blue' }, finished: { label: '已完成', tone: 'green' }, blocked: { label: '不可穿通', tone: 'red' }, cancelled: { label: '已取消', tone: 'gray' } }} code={work.status} />
            <span className="sub">计划 {work.total_min} 分钟；已做 {work.stage_p2} 分钟</span></div>
          {work.steps.map((s: any) => (
            <div key={s.id} className="step-row">
              <div><b>{s.label}</b><div className="tiny">T+{s.start_min}~T+{s.end_min} 分</div></div>
              <div><Badge meta={BB_WORK_STEP} code={s.status} />
                {s.status_note && <div className="tiny">{s.status_note}</div>}</div>
              <div className="tiny num">{s.completed_at_sim ? fmtDT(s.completed_at_sim) : ''}</div>
            </div>
          ))}
          {work.cancel_note && <div className="alert amber">{work.cancel_note}</div>}
          {work.progress_note && work.status === 'blocked' && <div className="alert red">{work.progress_note}</div>}
          {o.path_holes?.length > 0 && (
            <div className="tiny" style={{ marginTop: 8 }}>
              本单锁定资源：孔位 {o.path_holes.map((h: any) => `${h.hole_no}(${h.state})`).join('、')}
              ；端口 {o.path_ports.map((p: any) => `${p.port_no}(${p.state})`).join('、')}
            </div>
          )}
        </div>
      )}

      {/* 变更 */}
      {o.change && (
        <div className="panel">
          <div className="panel-title"><h3>施工变更 {o.change.case_no}</h3>
            <span className="sub">已做 {o.change.completed_min} 分钟工程保留，不回写为从未开工</span></div>
          <div className="alert amber">{o.change.reason}</div>
          {o.change.status === 'requested' && can('clerk', 'network') && (
            <button className="btn primary" onClick={() => act(
              post(`/broadband/orders/${id}/change/apply`, { note: '改走另一条路径' }),
              '变更已应用：保留已做工程，进入重新勘察')}>
              应用变更 → 重新勘察
            </button>
          )}
        </div>
      )}

      {/* 验收测试 */}
      <div className="panel">
        <div className="panel-title"><h3>装机验收测试</h3>
          <span className="sub">P/Q 同等验收目标；测试失败时旧址线路保持服务，不得停旧</span></div>
        {o.tests?.length ? (
          <table className="tbl">
            <thead><tr><th>测试号</th><th>第几次</th><th>结果</th><th>带宽/时延/丢包</th><th>旧址仍服务</th><th>说明</th></tr></thead>
            <tbody>
              {o.tests.map((t: any) => (
                <tr key={t.id}>
                  <td className="mono tiny">{t.order_no}</td>
                  <td>#{t.attempt}</td>
                  <td><Badge meta={{ passed: { label: '通过', tone: 'green' }, failed: { label: '未通过', tone: 'red' } }} code={t.status} /></td>
                  <td className="tiny">{t.throughput_mbps}Mbps / {t.latency_ms}ms / {t.loss_pct}%</td>
                  <td>{t.old_line_still_active ? <span className="badge green">是</span> : <span className="badge red">否</span>}</td>
                  <td className="tiny">{t.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty text="尚未测试" />}
        {(canTest && can('network')) && (
          <div className="right-actions" style={{ marginTop: 8 }}>
            <button className="btn primary" onClick={() => act(post(`/broadband/orders/${id}/test`, {}),
              '验收测试完成')}>运行验收测试</button>
          </div>
        )}
      </div>

      {/* 切换与回收 */}
      <div className="panel">
        <div className="panel-title"><h3>客户确认切换与回收</h3>
          <span className="sub">确认后仅该线成为正式计费主线路；旧设备/旧端口分别留待办</span></div>
        {canCutover && can('customer', 'clerk') && (
          <button className="btn green" style={{ marginBottom: 8 }} onClick={() => act(
            post(`/broadband/orders/${id}/cutover/confirm`, {}), '客户已确认切换：新线成为正式主线路')}>
            我确认切换到新址线路
          </button>
        )}
        {o.status === 'cutover_confirmed' && (
          <div className="alert amber">
            已确认切换。旧址服务已停（{fmtFull(o.timeline?.old_service_stopped_at_sim)}），
            但旧设备与旧端口尚未收尾，分别保留待办，不因主线路切换而一并释放。
          </div>
        )}
        <table className="tbl">
          <thead><tr><th>资产号</th><th>名称</th><th>位置</th><th>状态</th><th>回收时刻</th></tr></thead>
          <tbody>
            {equipment.map((e: any) => (
              <tr key={e.id}>
                <td className="mono tiny">{e.asset_no}</td><td>{e.name}</td><td className="tiny">{e.location}</td>
                <td><Badge meta={BB_EQUIP_STATUS} code={e.status} /></td>
                <td className="tiny num">{e.recovered_at_sim ? fmtDT(e.recovered_at_sim) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {canRecover && can('network') && (
          <div className="right-actions" style={{ marginTop: 8 }}>
            <button className="btn" onClick={() => act(
              post(`/broadband/orders/${id}/recover-equipment`, {}), '旧设备已全部回收收验')}>
              回收全部旧设备
            </button>
            <button className="btn amber" onClick={() => act(
              post(`/broadband/orders/${id}/recover-equipment`, { recovered_count: Math.max(0, equipment.length - 1) }),
              '演示：少一件 → 留缺件待办')}>
              演示少一件（只回收 N-1）
            </button>
            <button className="btn" onClick={() => act(
              post(`/broadband/orders/${id}/dismantle-port`, {}), '旧址端口已确认拆除')}>
              确认拆除旧址端口
            </button>
          </div>
        )}
      </div>

      {/* 费用候选 / 待办 */}
      <div className="grid cols-2 section-gap" style={{ alignItems: 'start' }}>
        <div className="panel" style={{ margin: 0 }}>
          <div className="panel-title"><h3>施工费用候选</h3></div>
          {charge ? (
            <dl className="kv">
              <dt>路径</dt><dd>{BB_PATH_LABEL[charge.path_code] || charge.path_code}</dd>
              <dt>候选金额</dt><dd><b>{bbMoney(charge.candidate_amount)}</b></dd>
              <dt>确认应收</dt><dd><b>{bbMoney(charge.confirmed_amount)}</b> <Badge meta={BB_CHARGE_STATUS} code={charge.status} /></dd>
              <dt>项目</dt><dd className="tiny">{(charge.items || []).map((i: any) => `${i.name} ${bbMoney(i.amount)}`).join('；')}</dd>
            </dl>
          ) : <Empty text="尚未出工勘草稿，无费用候选" />}
          <div className="tiny" style={{ marginTop: 8 }}>
            对比：P 候选 {bbMoney(compare.P?.fee)} / Q 候选 {bbMoney(compare.Q?.fee)}；
            未开工取消则豁免，已施工取消按已发生工程确认。
          </div>
        </div>
        <div className="panel" style={{ margin: 0 }}>
          <div className="panel-title"><h3>仍需办理的任务</h3></div>
          <BbTaskList o={o} />
        </div>
      </div>

      {/* 回执与场景注入 */}
      <div className="panel">
        <div className="panel-title"><h3>切换回执（含重复到达幂等）</h3></div>
        {o.receipts?.length ? (
          <table className="tbl">
            <thead><tr><th>回执号</th><th>类型</th><th>第几次</th><th>是否入账</th><th>说明</th><th>时刻</th></tr></thead>
            <tbody>
              {o.receipts.map((r: any) => (
                <tr key={r.id}>
                  <td className="mono tiny">{r.receipt_no}</td>
                  <td>{r.kind}</td>
                  <td>#{r.repeat_no}</td>
                  <td>{r.applied ? <span className="badge green">已入账</span> : <span className="badge gray">忽略</span>}</td>
                  <td className="tiny">{r.ignore_reason || r.message}</td>
                  <td className="tiny num">{fmtDT(r.received_at_sim)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty text="暂无回执" />}
      </div>

      {can('clerk', 'network') && (
        <div className="panel">
          <div className="panel-title"><h3>演练场景注入</h3>
            <span className="sub">P 孔位试排后被占 / 新线测试失败 / 施工不可穿通 / 重复切换回执</span></div>
          <div className="right-actions">
            {canSurvey && (
              <button className="btn" title="只适用于 P 草稿" onClick={() => act(
                post(`/broadband/orders/${id}/scenario/occupy-path-hole`, {}),
                '另一个工单已占用 P 路径第一个孔位（试排草稿仍不占资源）')}>
                P 孔位试排后被另一工单占用
              </button>
            )}
            {canTest && (
              <button className="btn" onClick={() => act(
                post(`/broadband/orders/${id}/scenario/test-fail`, { fail: !(o.fault_flags?.test_fail) }),
                o.fault_flags?.test_fail ? '已取消测试失败注入' : '已注入新线测试失败')}>
                {o.fault_flags?.test_fail ? '取消测试失败注入' : '注入新线测试失败'}
              </button>
            )}
            {o.status === 'cutover_confirmed' && (
              <button className="btn amber" onClick={() => act(
                post(`/broadband/orders/${id}/cutover/repeat-receipt`, {}),
                '重复到达的切换回执仅留痕不入账')}>
                演示重复切换回执
              </button>
            )}
          </div>
          {o.fault_flags && Object.keys(o.fault_flags).length > 0 && (
            <div className="tiny" style={{ marginTop: 8 }}>本单故障注入：{JSON.stringify(o.fault_flags)}</div>
          )}
        </div>
      )}
    </div>
  )
}
