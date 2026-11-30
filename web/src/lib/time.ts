export function formatDateTime(value: string | null): string {
  if (value === null) {
    return '未知'
  }
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}
