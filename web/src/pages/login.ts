import { ApiError, login } from '../api/client'

const root = document.querySelector<HTMLDivElement>('#app')

if (root !== null) {
  const form = document.createElement('form')
  form.id = 'login-form'

  const label = document.createElement('label')
  label.htmlFor = 'password'
  label.textContent = '口令'

  const input = document.createElement('input')
  input.id = 'password'
  input.name = 'password'
  input.type = 'password'
  input.autocomplete = 'current-password'
  input.required = true

  const button = document.createElement('button')
  button.type = 'submit'
  button.textContent = '登录'

  const error = document.createElement('p')
  error.id = 'login-error'
  error.setAttribute('role', 'alert')
  error.hidden = true

  form.append(label, input, button, error)
  root.append(form)

  form.addEventListener('submit', async (event) => {
    event.preventDefault()
    error.hidden = true
    button.disabled = true
    try {
      await login(input.value)
      window.location.assign('/index.html')
    } catch (caught) {
      // 口令错误要留在本页显示后端文案，不能按 401 跳转。
      error.textContent = caught instanceof ApiError ? caught.body.message : '登录失败，请重试'
      error.hidden = false
      button.disabled = false
    }
  })
}
