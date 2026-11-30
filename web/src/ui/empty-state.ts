export function createEmptyState(text: string): HTMLElement {
  const node = document.createElement('p')
  node.className = 'empty-state'
  node.textContent = text
  return node
}
