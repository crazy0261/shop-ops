export interface CurrentStore {
  id: string
  alias: string
}

/** 未知店铺用 null 表示，不显示 0 或空串。 */
export function storeLabel(store: CurrentStore | null): string {
  return store === null ? '暂无当前店铺' : store.alias
}
