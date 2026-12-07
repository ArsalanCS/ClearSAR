export type PageId = 'landing' | 'upload' | 'processing' | 'results' | 'dashboard' | 'admin' | 'docs'
  | 'login' | 'monitor' | 'datasets'

/** Pages that need an admin sign-in (FR 3.2.8). */
export const ADMIN_PAGES: PageId[] = ['monitor', 'datasets']

export interface NavItem {
  id: PageId
  label: string
  shortcut: string
  section: string
  pageName: string
}

export interface SceneCard {
  id: string
  title: string
  caption: string
  psnr: number
  ssim: number
  sensor: string
  date: string
  pinned?: boolean
}
