export function createStatusTag(label: string): HTMLElement {
  const node = document.createElement('span')
  node.className = 'status-tag'
  node.textContent = label
  return node
}
