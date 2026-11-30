import { ApiError, currentSession } from '../api/client'
import { mountLayout } from '../shell/layout'

const root = document.querySelector<HTMLDivElement>('#app')

async function main(): Promise<void> {
  if (root === null) {
    return
  }
  try {
    const session = await currentSession()
    mountLayout(root, '空工作台', session.store)
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) {
      return // client 已经统一跳转 /login
    }
    root.textContent = '工作台加载失败，请刷新重试'
  }
}

void main()
