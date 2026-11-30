import { navItems } from './nav.config'
import { storeLabel, type CurrentStore } from './store-switcher'

export function mountLayout(
  root: HTMLElement,
  title: string,
  store: CurrentStore | null = null,
): HTMLElement {
  const header = document.createElement('header')
  header.className = 'topbar'

  const brand = document.createElement('strong')
  brand.textContent = 'ShopOps'

  const storeName = document.createElement('span')
  storeName.className = 'current-store'
  storeName.textContent = storeLabel(store)

  header.append(brand, storeName)

  const nav = document.createElement('nav')
  nav.className = 'sidebar'
  for (const item of navItems) {
    const link = document.createElement('a')
    link.href = item.href
    link.textContent = item.label
    nav.append(link)
  }

  const main = document.createElement('main')
  main.className = 'workbench'
  const heading = document.createElement('h1')
  heading.textContent = title
  main.append(heading)

  root.replaceChildren(header, nav, main)
  return main
}
