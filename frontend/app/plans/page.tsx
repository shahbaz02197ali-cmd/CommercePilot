"use client";

import { useEffect, useState } from "react";

type Plan = {
  name: string;
  price_usd: number;
  interval: string | null;
  listing_limit: number;
  features: string[];
  checkout_enabled: boolean;
};
type Subscription = {
  plan_key: string;
  status: string;
  usage: { used: number; limit: number };
  cancel_at_period_end: boolean;
  period_end: string | null;
};
type Bill = { id: number; amount_cents: number; currency: string; status: string; description: string; hosted_invoice_url: string | null; created_at: string };

export default function PlansPage() {
  const [plans, setPlans] = useState<Record<string, Plan>>({});
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [history, setHistory] = useState<Bill[]>([]);
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function authorized(path: string, options: RequestInit = {}) {
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const response = await fetch(base + path, {
      ...options,
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + token, ...(options.headers || {}) },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Request failed");
    return data;
  }

  async function load(nextToken: string) {
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const headers = { Authorization: "Bearer " + nextToken };
    const [planData, subscriptionData, historyData] = await Promise.all([
      fetch(base + "/api/plans").then((r) => r.json()),
      fetch(base + "/api/subscription", { headers }).then(async (r) => { const d = await r.json(); if (!r.ok) throw new Error(d.detail); return d; }),
      fetch(base + "/api/billing/history", { headers }).then(async (r) => { const d = await r.json(); if (!r.ok) throw new Error(d.detail); return d; }),
    ]);
    setPlans(planData);
    setSubscription(subscriptionData);
    setHistory(historyData);
  }

  useEffect(() => {
    const storedToken = localStorage.getItem("cp_token");
    if (!storedToken) { window.location.href = "/login"; return; }
    setToken(storedToken);
    load(storedToken).catch((e) => setError(e instanceof Error ? e.message : "Unable to load subscription"));
  }, []);

  async function checkout(planKey: string) {
    setBusy(true);
    setError("");
    try {
      const idempotency = crypto.randomUUID();
      const data = await authorized("/api/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ plan_key: planKey }),
        headers: { "Idempotency-Key": idempotency },
      });
      window.location.href = data.checkout_url;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Checkout is unavailable");
      setBusy(false);
    }
  }

  async function cancelSubscription() {
    if (!confirm("Schedule cancellation at the end of the current billing period?")) return;
    setBusy(true);
    setError("");
    try {
      await authorized("/api/billing/cancel", { method: "POST" });
      await load(token);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to cancel");
    } finally {
      setBusy(false);
    }
  }

  const currentKey = subscription?.plan_key || "free";
  return (
    <div className="app-layout">
      <aside className="app-sidebar"><a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a><nav className="app-nav"><a href="/dashboard">Overview</a><a href="/products">Products</a><a className="active" href="/plans">Plans & Billing</a></nav></aside>
      <main className="app-main">
        <header className="app-top"><div><div className="eyebrow">SUBSCRIPTION</div><h1>Plans & Billing</h1><div className="muted">Manage listing capacity and provider billing state.</div></div><span className="tag">CURRENT: {currentKey.toUpperCase()}</span></header>
        {error && <div className="alert">{error}</div>}
        {subscription && (
          <section className="panel">
            <h2>Current usage</h2>
            <div className="table-row"><span>{subscription.status === "active" || subscription.status === "trialing" ? "Active subscription" : "Subscription state"}</span><b>{subscription.status}</b></div>
            <div className="table-row"><span>Listing usage</span><b>{subscription.usage.used}/{subscription.usage.limit}</b></div>
            {subscription.cancel_at_period_end && <div className="alert">Cancellation scheduled{subscription.period_end ? " at " + new Date(subscription.period_end).toLocaleDateString() : ""}.</div>}
            {subscription.plan_key !== "free" && !subscription.cancel_at_period_end && <button className="btn btn-light" disabled={busy} onClick={cancelSubscription}>Cancel at period end</button>}
          </section>
        )}
        <div className="plan-grid">
          {Object.entries(plans).map(([key, plan]) => (
            <article className="plan-card" key={key}>
              <h3>{plan.name}</h3>
              <div className="plan-price">${plan.price_usd}<small> / month</small></div>
              <p>{plan.listing_limit} listing allowance</p>
              {plan.features.map((feature) => <p key={feature}>• {feature}</p>)}
              {key === currentKey ? <button className="btn btn-light" disabled>Current plan</button> :
                key === "free" ? <button className="btn btn-light" disabled>Downgrades require approval</button> :
                plan.checkout_enabled ? <button className="btn" disabled={busy} onClick={() => checkout(key)}>Upgrade to {plan.name}</button> :
                <button className="btn btn-light" disabled title="Configure Stripe secret key, webhook secret and test price IDs">Stripe setup required</button>}
            </article>
          ))}
        </div>
        <section className="panel">
          <h2>Billing history</h2>
          {history.length === 0 ? <div className="empty-state">No verified billing records yet. Stripe invoice events will appear here.</div> : (
            <div className="table-scroll"><table className="data-table"><thead><tr><th>Date</th><th>Description</th><th>Status</th><th>Amount</th><th>Invoice</th></tr></thead><tbody>{history.map((row) => (
              <tr key={row.id}><td>{new Date(row.created_at).toLocaleDateString()}</td><td>{row.description}</td><td>{row.status}</td><td>{row.currency.toUpperCase()} {(row.amount_cents / 100).toFixed(2)}</td><td>{row.hosted_invoice_url ? <a className="text-button" href={row.hosted_invoice_url} target="_blank" rel="noreferrer">View</a> : "—"}</td></tr>
            ))}</tbody></table></div>
          )}
        </section>
      </main>
    </div>
  );
}
