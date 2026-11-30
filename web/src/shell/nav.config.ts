export interface NavItem {
  label: string
  href: string
}

/** 导航项只在壳层定义一次；B0 为空，后续批次按方案补全。 */
export const navItems: NavItem[] = []
