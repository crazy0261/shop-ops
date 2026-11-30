import '../styles/b1.css'
import { ApiError } from '../api/client'
import { addOffers, searchOffers } from '../api/sourcing'
import { mountLayout } from '../shell/layout'

const root = document.querySelector<HTMLDivElement>('#app')
const TABS = [
  { key: 'search', label: '1688 搜索', enabled: true },
  { key: 'purchase', label: '采购操作台', enabled: false },
  { key: 'favorites', label: '收藏同步', enabled: false },
  { key: 'tiktok', label: 'TikTok 商城', enabled: false },
]

if (root !== null) {
  const main = mountLayout(root, '1688 选品台')

  const tabBar = document.createElement('div')
  tabBar.className = 'tabs'
  tabBar.id = 'tabs'
  const content = document.createElement('div')
  content.id = 'tab-content'

  for (const tab of TABS) {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = `tab${tab.key === 'search' ? ' active' : ''}${tab.enabled ? '' : ' disabled'}`
    button.textContent = tab.label
    button.dataset.tab = tab.key
    button.addEventListener('click', () => {
      for (const node of tabBar.querySelectorAll('.tab')) {
        node.classList.remove('active')
      }
      button.classList.add('active')
      renderTab(tab.key, content)
    })
    tabBar.append(button)
  }

  main.append(tabBar, content)
  renderTab('search', content)
}

function renderTab(key: string, container: HTMLElement): void {
  container.replaceChildren()
  if (key !== 'search') {
    const notice = document.createElement('div')
    notice.className = 'guide-card'
    notice.textContent = '未接入：该页签等待 D1 §13.3 裁决，本版不提供假入口。'
    container.append(notice)
    return
  }

  const toolbar = document.createElement('div')
  toolbar.className = 'toolbar'
  const input = document.createElement('input')
  input.id = 'search-input'
  input.placeholder = '输入关键词，例如：收纳盒'
  const button = document.createElement('button')
  button.type = 'button'
  button.className = 'btn'
  button.id = 'search-button'
  button.textContent = '搜索货源'
  toolbar.append(input, button)

  const result = document.createElement('div')
  result.id = 'results'
  container.append(toolbar, result)

  button.addEventListener('click', () => {
    void runSearch(input.value, result)
  })
}

async function runSearch(keyword: string, target: HTMLElement): Promise<void> {
  target.replaceChildren()
  try {
    const payload = await searchOffers(keyword)
    if (payload.items.length === 0) {
      const empty = document.createElement('p')
      empty.className = 'empty'
      empty.textContent = payload.message ?? '这次没找到匹配货源'
      target.append(empty)
      return
    }
    const wrap = document.createElement('div')
    wrap.className = 'table-wrap'
    const table = document.createElement('table')
    table.innerHTML = '<thead><tr><th>商品</th><th>外部编号</th><th>操作</th></tr></thead>'
    const tbody = document.createElement('tbody')
    for (const item of payload.items) {
      const row = document.createElement('tr')
      const title = document.createElement('td')
      title.textContent = String(item.title ?? '待补')
      const external = document.createElement('td')
      external.textContent = String(item.external_id ?? '待补')
      const action = document.createElement('td')
      const add = document.createElement('button')
      add.type = 'button'
      add.className = 'btn ghost'
      add.textContent = '加入候选池'
      add.addEventListener('click', () => {
        void addOffers([{ ...item, source_type: 'ali1688' }]).then((result) => {
          add.textContent = result.added + result.updated > 0 ? '已加入' : '加入失败'
          add.disabled = true
        })
      })
      action.append(add)
      row.append(title, external, action)
      tbody.append(row)
    }
    table.append(tbody)
    wrap.append(table)
    target.append(wrap)
  } catch (caught) {
    const guide = document.createElement('div')
    guide.className = 'guide-card'
    guide.id = 'guide'
    guide.textContent =
      caught instanceof ApiError ? caught.body.message : '搜索失败，请稍后再试'
    target.append(guide)
  }
}
