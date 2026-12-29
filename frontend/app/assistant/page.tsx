"use client";

import { FormEvent, useEffect, useState } from "react";

type Message = { role: "user" | "assistant"; text: string };

export default function AssistantPage() {
  const [token, setToken] = useState("");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const stored = localStorage.getItem("cp_token");
    if (!stored) { window.location.href = "/login"; return; }
    setToken(stored);
  }, []);

  async function ask(event: FormEvent) {
    event.preventDefault();
    const prompt = question.trim();
    if (!prompt || busy) return;
    setMessages(current => [...current, { role: "user", text: prompt }]);
    setQuestion("");
    setBusy(true);
    setError("");
    try {
      const response = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/ai/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify({ message: prompt }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Assistant is unavailable");
      setMessages(current => [...current, { role: "assistant", text: data.reply }]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Assistant is unavailable");
    } finally {
      setBusy(false);
    }
  }

  return <div className="app-layout">
    <aside className="app-sidebar"><a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a><nav className="app-nav">
      <a href="/dashboard">Overview</a><a href="/stores">My Stores</a><a href="/integrations">Marketplace Integrations</a><a href="/products">Products</a><a href="/assistant">AI Assistant</a><a href="/orders">Orders</a><a href="/customers">Customers</a><a href="/inventory">Inventory</a><a href="/suppliers">Suppliers</a><a href="/marketing">Marketing</a><a href="/automations">Automations</a><a href="/support">Support</a><a href="/plans">Plans &amp; Billing</a><a href="/security">Security</a>
    </nav></aside>
    <main className="app-main"><header className="app-top"><div><div className="eyebrow">AI WORKSPACE</div><h1>Product assistant</h1><p className="muted">Ask questions about your own product catalogue. Answers use only your seller account's product records.</p></div></header>
      {error && <div className="alert" role="alert">{error}</div>}
      <section className="panel" style={{ minHeight: 420 }}>
        {messages.length === 0 ? <div className="empty-state">Ask about your product range, stock or catalogue details.</div> : messages.map((message, index) => <div key={index} className="table-row" style={{ alignItems: "flex-start", gap: 16 }}><strong>{message.role === "user" ? "You" : "CommercePilot AI"}</strong><span style={{ whiteSpace: "pre-wrap" }}>{message.text}</span></div>)}
        {busy && <p className="muted">Thinking…</p>}
      </section>
      <section className="panel"><form className="product-form" onSubmit={ask}><div className="field"><label htmlFor="assistant-question">Your question</label><textarea id="assistant-question" required maxLength={2000} value={question} onChange={event => setQuestion(event.target.value)} placeholder="Which products have low stock?" /></div><button className="btn" disabled={busy || !question.trim()}>{busy ? "Sending…" : "Ask AI"}</button></form></section>
    </main>
  </div>;
}
