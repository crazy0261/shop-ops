import { ApiError, login } from '../api/client'

const form = document.querySelector<HTMLFormElement>('#login-form')
const input = document.querySelector<HTMLInputElement>('#password')
const button = document.querySelector<HTMLButtonElement>('button[type="submit"]')
const label = document.querySelector<HTMLElement>('#login-submit-label')
const error = document.querySelector<HTMLElement>('#login-error')
const toggle = document.querySelector<HTMLButtonElement>('#toggle-password')

// 已有有效会话时，登录页直接进工作台，避免每次从根地址进来都要求重新登录。
void fetch('/api/v1/core/session', { credentials: 'same-origin' })
  .then((response) => {
    if (response.ok) window.location.assign('/index.html')
  })
  .catch(() => undefined)

if (form !== null && input !== null && button !== null && label !== null && error !== null && toggle !== null) {
  toggle.addEventListener('click', () => {
    const visible = input.type === 'password'
    input.type = visible ? 'text' : 'password'
    toggle.textContent = visible ? '隐藏' : '显示'
    toggle.setAttribute('aria-label', visible ? '隐藏口令' : '显示口令')
    toggle.setAttribute('aria-pressed', String(visible))
    input.focus()
  })

  input.addEventListener('input', () => {
    error.hidden = true
    input.removeAttribute('aria-invalid')
  })

  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    error.hidden = true
    input.removeAttribute('aria-invalid')

    if (input.value.length === 0) {
      input.setAttribute('aria-invalid', 'true')
      error.textContent = '请输入访问口令'
      error.hidden = false
      input.focus()
      return
    }

    button.disabled = true
    label.textContent = '验证中…'
    try {
      await login(input.value)
      window.location.assign('/index.html')
    } catch (caught) {
      // 口令错误要留在本页显示后端文案，不能按 401 跳转。
      error.textContent = caught instanceof ApiError ? caught.body.message : '登录失败，请重试'
      error.hidden = false
      button.disabled = false
      label.textContent = '进入电商工作台'
    }
  })
}
