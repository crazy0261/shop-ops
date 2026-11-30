import { ApiError, currentSession } from '../api/client'

/** 运营总览是壳层静态页；这里只做会话校验，未登录由 client 统一跳登录。 */
async function main(): Promise<void> {
  try {
    await currentSession()
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) {
      return
    }
    const notice = document.createElement('div')
    notice.className = 'notice danger'
    notice.textContent = '工作台加载失败，请刷新重试'
    document.querySelector('main.page')?.prepend(notice)
  }
}

void main()
