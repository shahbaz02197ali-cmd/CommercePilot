"use client";

import { useEffect, useState } from "react";

type Provider = {
  provider: string;
  name: string;
  app_configured: boolean;
  connected_stores: number;
  store_records: number;
  status: string;
  next_step: string;
};

export default function IntegrationsPage() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem("cp_token");
    if (!token) {
      window.location.href = "/login";
      return;
    }
    fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/integrations/marketplaces", {
      headers: { Authorization: "Bearer " + token },
    })
      .then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to load integrations");
        setProviders(data.providers || []);
      })
      .catch(reason => setError(reason instanceof Error ? reason.message : "Unable to load integrations"))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="app-layout">
      <aside className="app-sidebar">
        <a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a>
        <nav className="app-nav">
          <a href="/dashboard">Overview</a><a href="/stores">My Stores</a>
          <a href="/integrations">Marketplace Integrations</a><a href="/products">Products</a>
          <a href="/orders">Orders</a><a href="/customers">Customers</a>
          <a href="/inventory">Inventory</a><a href="/suppliers">Suppliers</a>
          <a href="/marketing">Marketing</a><a href="/automations">Automations</a>
          <a href="/support">Support</a><a href="/plans">Plans &amp; Billing</a><a href="/security">Security</a>
        </nav>
      </aside>
      <main className="app-main">
        <header className="app-top"><div><div className="eyebrow">CHANNEL CONNECTIONS</div><h1>Marketplace integrations</h1><p className="muted">Connection readiness for your sales channels. A store is not connected until its official OAuth or REST authorization succeeds.</p></div></header>
        {error && <div className="alert" role="alert">{error}</div>}
        {loading ? <section className="panel">Checking provider configuration…</section> : <div className="dashboard-grid">
          {providers.map(provider => <section className="panel" key={provider.provider}>
            <div className="eyebrow">{provider.name.toUpperCase()}</div>
            <h2>{provider.app_configured ? "App credentials configured" : "Credentials required"}</h2>
            <p className="muted">{provider.next_step}</p>
            <p><strong>{provider.connected_stores}</strong> connected · <strong>{provider.store_records}</strong> store records</p>
            <span className="tag">{provider.status.replaceAll("_", " ")}</span>
          </section>)}
        </div>}
        <section className="panel"><h2>Credential security</h2><p className="muted">Marketplace token fields are prepared for authenticated AES-GCM encryption at rest. Never paste marketplace secrets into public chats or commit them to GitHub. Provider-specific OAuth approval and token refresh still need to be completed with your developer app credentials.</p></section>
      </main>
    </div>
  );
}
