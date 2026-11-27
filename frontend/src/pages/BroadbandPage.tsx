import React, { useMemo, useState } from 'react'
import { get, post } from '../api'
import { Badge, Empty, runAction, usePoll } from '../ui'
import { BB_HOLE_STATE, BB_LINE_STATUS, BB_STATUS_META, BB_PATH_LABEL, bbMoney } from '../labels'
import BbOrderDetail from '../components/BbOrderDetail'

export default function BroadbandPage({ me }: { me: any }) {
  const { data: meta } = usePoll<any>(() => get('/broadband/meta'), [], 30000)
  const { data: wb } = usePoll<any>(() => get('/broadband/workbench'), [], 3000)
  const newSites = (meta?.sites || []).filter((s: any) => s.role === 'new')
  const customers = meta?.customers || []
  const myLines = (meta?.lines || []).filter((l: any) => l.status === 'active' && l.is_primary)

  const [target, setTarget] = useState('')
  const [siteCode, setSiteCode] = useState('')
  const [speed, setSpeed] = useState(1000)
  const [remark, setRemark] = useState('')
  const [focusId, setFocusId] = useState<number | null>(null)
  const [selected, setSelected] = useState<number | null>(null)

  const isCustomer = me?.role === 'customer'
  const customerLine = myLines.find((l: any) => l.customer_id === me?.customer_id)
  const effectiveTarget = isCustomer ? (myLines[0]?.line_no || '') : target

  const orders = wb?.orders || []
  const tasks = (wb?.tasks || []).filter((t: any) => t.status === 'open')
  const counts = wb?.resource_counts || {}

  useMemo(() => {
    if (selected === null && orders.length) setSelected(orders[0].id)
  }, [orders.length]) // eslint-disable-line

  React.useEffect(() => {
    if (focusId != null) setSelected(focusId)
  }, [focusId])

  async function submit() {
    const body: any = {
      new_site_code: siteCode,
      desired_speed_mbps: speed,
      remark: remark || null,
    }
    if (isCustomer) {
      // 客户用自己的线路；服务端按登录客户定位
    } else if (target) {
      const line = (meta?.lines || []).find((l: any) => l.line_no === target)
      if (line) body.customer_id = line.customer_id
      body.old_line_no = target
    }
    try {
      const o = await runAction(post('/broadband/orders', body), '宽带移机申请已提交：请新址工勘')
      setFocusId(o.id)
      setSelected(o.id)
    } catch { /* toast 已处理 */ }
  }

  return (
    <div>
      <div className="panel">
        <div className="panel-title">
          <h2 style={{ fontSize: 18 }}>家庭宽带迁址：工勘 → 通道许可 → 施工 → 装机测试 → 确认切换 → 回收</h2>
          <span className="sub">独立宽带移机业务模型；全部旧址/新址/孔位/端口/授权均为虚构，不依赖真实地图或运营商网络</span>
        </div>

        <div className="grid cols-4" style={{ marginBottom: 14 }}>
          <div className="stat"><div className="v">{orders.length}</div><div className="l">移机单</div></div>
          <div className="stat"><div className="v" style={{ color: 'var(--amber)' }}>{tasks.length}</div><div className="l">在办待办</div></div>
          <div className="stat"><div className="v" style={{ color: 'var(--green)' }}>{counts.holes?.free ?? 0}</div><div className="l">空闲孔位</div></div>
          <div className="stat"><div className="v" style={{ color: 'var(--teal)' }}>{counts.ports?.free ?? 0}</div><div className="l">空闲端口</div></div>
        </div>

        <div className="form-row">
          <label className="field"><span>{isCustomer ? '我的旧址线路' : '选择旧址客户线路'}</span>
            {isCustomer ? (
              <input readOnly value={customerLine ? `${customerLine.line_no} · ${customerLine.product}` : '无在用线路'} />
            ) : (
              <select value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">选择旧址在用线路…</option>
                {myLines.map((l: any) => (
                  <option key={l.id} value={l.line_no}>
                    {l.line_no} · 客户#{l.customer_id} · {l.product}
                  </option>
                ))}
              </select>
            )}
          </label>
          <label className="field"><span>迁往新址（虚构楼宇）</span>
            <select value={siteCode} onChange={(e) => setSiteCode(e.target.value)}>
              <option value="">选择新址…</option>
              {newSites.map((s: any) => (
                <option key={s.id} value={s.code}>{s.address}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="form-row">
          <label className="field"><span>目标带宽 (Mbps)</span>
            <input type="number" value={speed} min={100} max={1000} step={100}
              onChange={(e) => setSpeed(+e.target.value)} />
          </label>
          <label className="field"><span>备注（可选）</span>
            <input value={remark} onChange={(e) => setRemark(e.target.value)} placeholder="如：希望周末上门" />
          </label>
        </div>
        <button className="btn primary" style={{ padding: '10px 22px' }}
          disabled={!siteCode || (!isCustomer && !target)} onClick={submit}>
          提交宽带移机申请（不自动修改账户地址即完事）
        </button>
        <div className="tiny" style={{ marginTop: 8 }}>
          提交后进入工勘：页面并排比较 P（复用公共通道，30 分钟/200 元）与 Q（独立通道，120 分钟/600 元）的
          等待、施工范围、共享资源与需通知对象；<b>地址相同不代表孔位/端口可用</b>。
        </div>
      </div>

      {wb?.customer_actions?.length > 0 && (
        <div className="panel">
          <div className="panel-title"><h3>客户可继续办理的动作</h3><span className="sub">按真实状态给出</span></div>
          {wb.customer_actions.map((a: any) => (
            <div key={a.order_id} className="list-item" onClick={() => setSelected(a.order_id)}>
              <div className="row1">
                <span className="mono tiny">{a.order_no}</span>
                <Badge meta={BB_STATUS_META} code={a.status} />
                <b style={{ marginLeft: 8, fontSize: 13 }}>{a.action}</b>
              </div>
              <div className="tiny">{a.hint}</div>
            </div>
          ))}
        </div>
      )}

      <div className="panel">
        <div className="panel-title"><h3>新址楼宇资源（孔位 / 端口）</h3>
          <span className="sub">地址相同 ≠ 资源可用；逐条核对孔位与端口状态</span></div>
        <div className="grid cols-2" style={{ gap: 12 }}>
          {newSites.map((s: any) => (
            <div key={s.id} className="list-item" style={{ cursor: 'default' }}>
              <b>{s.code} · {s.address}</b>
              <div className="tiny">{s.access_note}</div>
              <div className="chips" style={{ marginTop: 6 }}>
                {(s.holes || []).map((h: any) => (
                  <span key={h.id} className="chip" title={`${h.position} ${h.occupied_by_order_no || ''}`}>
                    {h.hole_no} <Badge meta={BB_HOLE_STATE} code={h.state} />
                  </span>
                ))}
              </div>
              <div className="chips" style={{ marginTop: 4 }}>
                {(s.ports || []).map((p: any) => (
                  <span key={p.id} className="chip" title={`${p.position} ${p.occupied_by_order_no || ''}`}>
                    {p.port_no} <Badge meta={BB_HOLE_STATE} code={p.state} />
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="panel">
        <div className="panel-title"><h3>宽带办理待办</h3><span className="sub">切换后旧设备与旧端口各留待办</span></div>
        {tasks.length === 0 && <Empty text="暂无宽带待办" />}
        {tasks.slice(0, 8).map((t: any) => (
          <div key={t.id} className="list-item" onClick={() => t.order_id && setSelected(t.order_id)}>
            <div className="row1">
              <span className="badge amber">待办</span>
              <b style={{ fontSize: 13.5 }}>{t.title}</b>
              {t.order_id && <span className="tiny" style={{ marginLeft: 'auto' }}>单 #{t.order_id}</span>}
            </div>
            <div className="tiny">{t.detail}</div>
          </div>
        ))}
      </div>

      <div className="order-layout" style={{ marginTop: 16 }}>
        <div className="panel" style={{ margin: 0, padding: 12, maxHeight: 'calc(100vh - 150px)', overflowY: 'auto' }}>
          {orders.length === 0 && <Empty text="暂无宽带移机单" />}
          {orders.map((o: any) => (
            <div key={o.id} className={`list-item ${selected === o.id ? 'active' : ''}`}
              onClick={() => setSelected(o.id)}>
              <div className="row1">
                <span className="no">{o.new_site?.address || o.order_no}</span>
                <Badge meta={BB_STATUS_META} code={o.status} />
              </div>
              <div className="tiny mono">{o.order_no}</div>
              <div className="tiny">{o.customer_name} · {o.old_line_no} → {o.path_code ? BB_PATH_LABEL[o.path_code] : '未选路径'}</div>
            </div>
          ))}
        </div>
        <div>
          {selected
            ? <BbOrderDetail id={selected} me={me} />
            : <div className="panel"><Empty text="请选择左侧移机单" /></div>}
        </div>
      </div>
    </div>
  )
}
