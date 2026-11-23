import { useState } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

/** One react-query client per rendered tree, without retries. */
export function QueryWrapper({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }))
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}
