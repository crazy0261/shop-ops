/** 金额以整数分传输，这里只做展示格式化，不做业务换算。 */
export function formatCents(cents: number | null, currency: string): string {
  if (cents === null) {
    return '未知'
  }
  return new Intl.NumberFormat('zh-CN', {
    style: 'currency',
    currency,
  }).format(cents / 100)
}
