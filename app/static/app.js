const ADMIN_KEY_NAME = 'pushhub_admin_key'
const TYPE_LABEL = { record: '记录', alert: '提醒', action: '待办' }
const PUSH_LABEL = {
  none: '仅记录',
  pending: '等待推送',
  sending: '正在推送',
  accepted: '推送已受理',
  failed: '推送失败',
  aggregated: '已聚合'
}
const AGGREGATED_NOTE = '聚合窗口内已有相同提醒，本次未重复推送。'
const PAGE_SIZE = 50
let adminKey = sessionStorage.getItem(ADMIN_KEY_NAME) || ''
let pendingEvents = []
let historyEvents = []
let historyCursor = null
let historyHasMore = false
const pendingRows = document.getElementById('pending-rows')
const days = document.getElementById('days')

function el(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text) node.textContent = text
  return node
}

function showError(message) {
  document.getElementById('error').textContent = message
}

function showInbox(connected) {
  document.getElementById('inbox').hidden = !connected
  document.getElementById('gate').hidden = connected
  document.getElementById('auth').hidden = connected
  document.getElementById('session').hidden = !connected
}

function isPending(event) {
  return event.type === 'action' && !event.handled
}

function dayLabel(iso) {
  const time = new Date(iso)
  if (Number.isNaN(time.getTime())) return ''
  const today = new Date()
  const startOfDay = date => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const diff = Math.round((startOfDay(today) - startOfDay(time)) / 86400000)
  if (diff === 0) return '今天'
  if (diff === 1) return '昨天'
  return `${time.getMonth() + 1}月${time.getDate()}日`
}

function formatTime(iso) {
  const time = new Date(iso)
  if (Number.isNaN(time.getTime())) return iso
  const pad = n => String(n).padStart(2, '0')
  return `${pad(time.getHours())}:${pad(time.getMinutes())}`
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { Authorization: 'Bearer ' + adminKey, ...options.headers }
  })
  if (response.status === 401) {
    throw new Error('管理密钥无效，请重新连接。')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || '请求失败')
  }
  return response.json()
}

// 行内的小操作链接：撤销、重试推送
function linkButton(text, hint, path, failPrefix) {
  const button = el('button', 'link', text)
  button.type = 'button'
  button.title = hint
  button.addEventListener('click', async () => {
    button.disabled = true
    showError('')
    try {
      await request(path, { method: 'POST' })
    } catch (error) {
      showError(failPrefix + '：' + error.message)
      button.disabled = false
      return
    }
    await load()
  })
  return button
}

// 一条事件：标题、摘要、辅助信息和投递详情都在正文里，操作按钮单独放
function eventItem(event, withAction, open) {
  const item = el('li', 'event' + (withAction ? ' has-action' : ''))
  item.dataset.id = event.id

  const body = el('div', 'event-body')
  body.append(el('h3', 'event-title', event.title))
  if (event.summary) body.append(el('p', 'event-summary', event.summary))

  const meta = el('p', 'event-meta')
  const source = el('span', 'event-source', event.source)
  // 待处理区不在日期分组里，时间带上“今天/昨天”
  const timeText = withAction
    ? dayLabel(event.created_at) + ' ' + formatTime(event.created_at)
    : formatTime(event.created_at)
  const time = el('time', null, timeText)
  time.dateTime = event.created_at
  meta.append(source, document.createTextNode(' · '), time)
  // 待处理区本身就是状态，历史区才需要“已处理 / 提醒 / 记录”标签
  if (!withAction) {
    meta.append(document.createTextNode(' · ' + historyLabel(event)))
    if (event.type === 'action' && event.handled) {
      meta.append(' ', linkButton('撤销', '撤销已处理，恢复为待处理', '/api/events/' + event.id + '/unhandle', '没能撤销'))
    }
  }
  if (event.push_status !== 'none') {
    meta.append(document.createTextNode(' · '), el('span', 'event-push push-' + event.push_status, PUSH_LABEL[event.push_status] || event.push_status))
  }
  if (event.push_status === 'failed') {
    meta.append(' ', linkButton('重试推送', '重新排队推送这条提醒', '/api/events/' + event.id + '/retry-push', '没能重试推送'))
  }
  body.append(meta)

  const note = event.last_error || (event.push_status === 'aggregated' ? AGGREGATED_NOTE : '')
  if (note) {
    const detail = el('p', 'event-detail', note)
    detail.hidden = !open
    const toggle = el('button', 'link detail-toggle', open ? '收起' : '详情')
    toggle.type = 'button'
    toggle.setAttribute('aria-expanded', String(Boolean(open)))
    toggle.addEventListener('click', () => {
      detail.hidden = !detail.hidden
      toggle.textContent = detail.hidden ? '详情' : '收起'
      toggle.setAttribute('aria-expanded', String(!detail.hidden))
    })
    meta.append(' ', toggle)
    body.append(detail)
  }

  item.append(body)
  if (withAction) item.append(handleButton(event))
  return item
}

function historyLabel(event) {
  if (event.type === 'action') return '已处理'
  return TYPE_LABEL[event.type]
}

function handleButton(event) {
  const button = el('button', 'handle', '标记已处理')
  button.type = 'button'
  button.addEventListener('click', async () => {
    button.disabled = true
    showError('')
    try {
      await request('/api/events/' + event.id + '/handle', { method: 'POST' })
    } catch (error) {
      // 失败时保持未处理状态，让用户可以重试
      showError('没能标记为已处理：' + error.message)
      button.disabled = false
      return
    }
    if (await load()) document.getElementById('pending-title').focus()
  })
  return button
}

function clearLists() {
  pendingRows.replaceChildren()
  days.replaceChildren()
}

function render() {
  // 记住已展开的详情，刷新后保持展开
  const openIds = new Set([...document.querySelectorAll('.event-detail')]
    .filter(detail => !detail.hidden)
    .map(detail => detail.closest('.event').dataset.id))

  const pending = pendingEvents
  // 动态按发生时间倒序，同一秒内按 id 倒序，保证同一天的事件相邻
  const history = historyEvents
    .filter(event => !isPending(event))
    .sort((a, b) => (new Date(b.created_at) - new Date(a.created_at)) || (b.id - a.id))

  pendingRows.replaceChildren()
  for (const event of pending) {
    pendingRows.append(eventItem(event, true, openIds.has(String(event.id))))
  }
  pendingRows.hidden = pending.length === 0
  document.getElementById('pending-empty').hidden = pending.length > 0
  document.getElementById('pending-count').textContent = String(pending.length)

  days.replaceChildren()
  let currentDay = null
  let list = null
  for (const event of history) {
    const label = dayLabel(event.created_at)
    if (label !== currentDay) {
      currentDay = label
      const group = el('section', 'day')
      group.append(el('h3', 'day-title', label))
      list = el('ul', 'rows')
      group.append(list)
      days.append(group)
    }
    list.append(eventItem(event, false, openIds.has(String(event.id))))
  }
  days.hidden = history.length === 0
  const empty = document.getElementById('recent-empty')
  empty.hidden = history.length > 0
  empty.textContent = (pending.length || history.length) ? '暂时没有其他动态。' : '还没有收到任何事件。'
  document.getElementById('load-more').hidden = !historyHasMore
}

async function load() {
  try {
    // 刷新时保留已经加载的深度
    const limit = Math.min(1000, Math.max(PAGE_SIZE, historyEvents.length))
    const [pending, page] = await Promise.all([
      request('/api/events?pending=true&limit=1000'),
      request('/api/events?limit=' + limit)
    ])
    pendingEvents = pending
    historyEvents = page
    historyCursor = page.length ? Math.min(...page.map(event => event.id)) : null
    historyHasMore = page.length === limit && limit < 1000
  } catch (error) {
    if (error.message.startsWith('管理密钥无效')) {
      forgetKey()
      showInbox(false)
      showError('管理密钥无效，请重新输入。')
      document.getElementById('admin-key').focus()
      return false
    }
    showError('连不上 PushHub 服务，请稍后重试。')
    return false
  }
  showError('')
  showInbox(true)
  render()
  return true
}

async function loadMore() {
  if (historyCursor === null) return
  const button = document.getElementById('load-more')
  button.disabled = true
  try {
    const page = await request('/api/events?limit=' + PAGE_SIZE + '&before_id=' + historyCursor)
    historyEvents = historyEvents.concat(page)
    if (page.length) historyCursor = Math.min(...page.map(event => event.id))
    historyHasMore = page.length === PAGE_SIZE
    render()
  } catch (error) {
    showError('加载更早的动态失败：' + error.message)
  } finally {
    button.disabled = false
  }
}

function forgetKey() {
  adminKey = ''
  pendingEvents = []
  historyEvents = []
  historyCursor = null
  historyHasMore = false
  sessionStorage.removeItem(ADMIN_KEY_NAME)
  clearLists()
}

document.getElementById('auth').addEventListener('submit', async event => {
  event.preventDefault()
  const input = document.getElementById('admin-key')
  const value = input.value.trim()
  if (!value) {
    showError('请输入管理密钥。')
    input.focus()
    return
  }
  adminKey = value
  if (await load()) {
    sessionStorage.setItem(ADMIN_KEY_NAME, adminKey)
    input.value = ''
  }
})

document.getElementById('disconnect').addEventListener('click', () => {
  forgetKey()
  showError('')
  showInbox(false)
  document.getElementById('admin-key').focus()
})

document.getElementById('refresh').addEventListener('click', () => load())
document.getElementById('load-more').addEventListener('click', loadMore)

// 自动刷新投递状态；键盘用户正在收件箱里操作时跳过，避免打断
setInterval(() => {
  if (!adminKey || document.hidden) return
  if (document.getElementById('inbox').contains(document.activeElement)) return
  load()
}, 15000)

if (adminKey) load()
