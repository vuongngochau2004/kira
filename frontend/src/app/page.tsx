'use client'

import { useState } from 'react'
import { Eye, EyeOff, Loader2 } from 'lucide-react'
import { LogoMark } from '@/components/common/LogoMark'
import { useAutoRedirect, usePostLoginRedirect } from '@/features/auth/hooks/use-post-login-redirect'
import { useAuthStore } from '@/features/auth/store'

const MIN_PASSWORD_LENGTH = 6
const INPUT =
  'h-10 w-full rounded-lg border border-input bg-card px-3 text-[14px] outline-none transition-colors placeholder:text-muted-foreground focus:border-ring'

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-[12px] text-muted-foreground">{label}</label>
      {children}
    </div>
  )
}

/** Sign in, or create an account. */
export default function AuthPage() {
  const { isAuthenticated, isHydrated, isVerified, login, register, isLoading, error, clearError } = useAuthStore()
  const { handleRedirect } = usePostLoginRedirect()
  useAutoRedirect(isAuthenticated, isHydrated, isVerified)

  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)
  const registering = mode === 'register'

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    clearError()
    setLocalError(null)
    if (registering && password.length < MIN_PASSWORD_LENGTH) {
      setLocalError(`Mật khẩu cần ít nhất ${MIN_PASSWORD_LENGTH} ký tự.`)
      return
    }
    try {
      if (registering) await register(email.trim(), password, fullName.trim() || undefined)
      else await login(email.trim(), password)
      handleRedirect()
    } catch {
      // The store holds the message.
    }
  }

  const message = localError ?? error
  return (
    <main className="flex min-h-dvh items-center justify-center bg-background px-4 py-10">
      <form onSubmit={submit} className="w-full max-w-[340px] space-y-4">
        <LogoMark size={32} className="mb-6" />
        <div className="mb-2 space-y-1">
          <h1 className="text-[20px] font-semibold tracking-tight">{registering ? 'Tạo tài khoản' : 'Đăng nhập KIRA'}</h1>
          <p className="text-[13px] text-muted-foreground">Trợ lý AI cho công việc hằng ngày.</p>
        </div>

        {registering && (
          <Field id="auth-name" label="Họ và tên">
            <input id="auth-name" value={fullName} onChange={(event) => setFullName(event.target.value)} autoComplete="name" className={INPUT} />
          </Field>
        )}
        <Field id="auth-email" label="Email">
          <input id="auth-email" type="email" required value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" className={INPUT} />
        </Field>
        <Field id="auth-password" label="Mật khẩu">
          <div className="relative">
            <input
              id="auth-password"
              type={showPassword ? 'text' : 'password'}
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={registering ? 'new-password' : 'current-password'}
              className={`${INPUT} pr-10`}
            />
            <button
              type="button"
              onClick={() => setShowPassword((shown) => !shown)}
              aria-label={showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}
              className="absolute right-1.5 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:text-foreground"
            >
              {showPassword ? <EyeOff className="size-4" aria-hidden="true" /> : <Eye className="size-4" aria-hidden="true" />}
            </button>
          </div>
        </Field>

        {message && <p role="alert" className="text-[13px] text-destructive">{message}</p>}

        <button
          type="submit"
          disabled={isLoading}
          className="flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-primary text-[14px] font-medium text-primary-foreground transition-opacity hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-60"
        >
          {isLoading && <Loader2 className="size-4 animate-spin" aria-hidden="true" />}
          {registering ? 'Tạo tài khoản' : 'Tiếp tục'}
        </button>

        <p className="pt-2 text-center text-[13px] text-muted-foreground">
          {registering ? 'Đã có tài khoản?' : 'Chưa có tài khoản?'}{' '}
          <button
            type="button"
            onClick={() => {
              clearError()
              setLocalError(null)
              setMode(registering ? 'login' : 'register')
            }}
            className="text-foreground underline-offset-2 hover:underline"
          >
            {registering ? 'Đăng nhập' : 'Đăng ký'}
          </button>
        </p>
      </form>
    </main>
  )
}
