"use client";
import { FormEvent, useState } from "react";
import Link from "next/link";
export default function ForgotPasswordPage() {
  const [email, setEmail] = useState(""); const [message, setMessage] = useState(""); const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(base + "/api/auth/forgot-password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Unable to submit request");
      setMessage(data.message || "If an account matches that email, reset instructions will be sent.");
    } catch (error) { setMessage(error instanceof Error ? error.message : "Unable to submit request."); }
    finally { setBusy(false); }
  }
  return <main className="auth-wrap"><aside className="auth-aside"><div className="brand"><span className="brand-mark">C</span>CommercePilot</div><div><div className="eyebrow">ACCOUNT RECOVERY</div><h1>Let’s get you back in.</h1><p>We’ll send a one-time password reset link if the account exists.</p></div><p>One Platform. Every Store. Smarter Business.</p></aside><section className="auth-main"><form className="auth-box" onSubmit={submit}><h2>Forgot password?</h2><p>Enter the email address associated with your workspace.</p>{message && <div className="form-success">{message}</div>}<div className="field"><label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@example.com" /></div><button className="btn" disabled={busy}>{busy ? "Sending…" : "Send reset link"}</button><div className="auth-switch"><Link href="/login">Back to sign in</Link></div></form></section></main>;
}
