import { LogoMark } from '@/components/common/LogoMark'

/** Full-screen placeholder while the session is checked. */
export function LoadingScreen({ label = 'Đang tải' }: { label?: string }) {
  return (
    <div role="status" aria-busy="true" aria-label={label} className="flex h-dvh items-center justify-center bg-background">
      <LogoMark size={28} className="animate-pulse" />
    </div>
  )
}
