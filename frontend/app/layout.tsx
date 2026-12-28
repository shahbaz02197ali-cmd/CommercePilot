import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = { title:"CommercePilot — Smarter Commerce Operations", description:"One Platform. Every Store. Smarter Business." };
export default function RootLayout({children}:{children:React.ReactNode}) { return <html lang="en"><body>{children}</body></html>; }
