"use client";
import { FormEvent, useState } from "react";
import Link from "next/link";
export default function ResetPasswordPage() {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setMessage("");
    if (password !== confirm) { setMessage("Passwords do not match."); return; }
    const token = new URLSearchParams(window.location.search).get("token");
    if (!token) { setMessage("This reset link is missing its token."); return; }
    setBusy(true);
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(base + "/api/auth/reset-password", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token, new_password: password }) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Unable to reset password");
      setMessage(data.message || "Password updated.");
    } catch (error) { setMessage(error instanceof Error ? error.message : "Unable to reset password."); }
    finally { setBusy(false); }
  }
  return <main className="auth-wrap"><aside className="auth-aside"><div className="brand"><span className="brand-mark">C</span>CommercePilot</div><div><div className="eyebrow">ACCOUNT RECOVERY</div><h1>Choose a new password.</h1><p>Use a strong password you have not used elsewhere.</p></div><p>One Platform. Every Store. Smarter Business.</p></aside><section className="auth-main"><form className="auth-box" onSubmit={submit}><h2>Reset password</h2><p>Enter and confirm your new password.</p>{message && <div className={message.startsWith("Password updated") ? "form-success" : "form-error"}>{message}</div>}<div className="field"><label htmlFor="password">New password</label><input id="password" type="password" minLength={10} maxLength={128} autoComplete="new-password" required value={password} onChange={e=>setPassword(e.target.value)} /></div><div className="field"><label htmlFor="confirm">Confirm password</label><input id="confirm" type="password" minLength={10} maxLength={128} autoComplete="new-password" required value={confirm} onChange={e=>setConfirm(e.target.value)} /></div><button className="btn" disabled={busy}>{busy ? "Updating…" : "Update password"}</button><div className="auth-switch"><Link href="/login">Back to sign in</Link></div></form></section></main>;
}
