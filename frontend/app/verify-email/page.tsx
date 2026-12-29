"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
export default function VerifyEmailPage() {
  const [message, setMessage] = useState("Verifying your email address…");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token");
    if (!token) { setFailed(true); setMessage("This verification link is missing its token."); return; }
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    fetch(base + "/api/auth/verify-email", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) })
      .then(async (response) => { const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Verification failed"); setMessage(data.message || "Email verified."); })
      .catch((error: unknown) => { setFailed(true); setMessage(error instanceof Error ? error.message : "Verification failed."); });
  }, []);
  return <main className="auth-wrap"><aside className="auth-aside"><div className="brand"><span className="brand-mark">C</span>CommercePilot</div><div><div className="eyebrow">ACCOUNT SECURITY</div><h1>Verify your email.</h1><p>Confirm your email address to keep your seller workspace secure.</p></div><p>One Platform. Every Store. Smarter Business.</p></aside><section className="auth-main"><div className="auth-box"><h2>Email verification</h2><div className={failed ? "form-error" : "form-success"}>{message}</div><div className="auth-switch"><Link href="/login">Continue to sign in</Link></div></div></section></main>;
}
