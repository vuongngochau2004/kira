import type { Metadata } from "next"
import { Inter, JetBrains_Mono } from "next/font/google"
import { Providers } from "@/app/providers"
import { ThemeScript } from "@/components/common/ThemeScript"
import "./globals.css"

const inter = Inter({ subsets: ["latin", "vietnamese"], variable: "--font-inter" })
const mono = JetBrains_Mono({ subsets: ["latin", "vietnamese"], variable: "--font-jetbrains" })

export const metadata: Metadata = {
  title: "KIRA",
  description: "On-prem question answering over internal documents, with page-level citations",
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="vi" suppressHydrationWarning className={`${inter.variable} ${mono.variable}`}>
      <head>
        <ThemeScript />
      </head>
      <body suppressHydrationWarning>
        <Providers>
          {children}
        </Providers>
      </body>
    </html>
  )
}
