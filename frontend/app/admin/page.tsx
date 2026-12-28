"use client";

import { useEffect, useState } from "react";

type Overview = {
  users: { total: number; active: number; suspended: number };
  subscriptions_by_plan: Record<string, number>;
  products: { total: number; active_listings: number };
};

type UserRow = {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  subscription: { plan_key: string; status: string; usage: { used: number; limit: number } };
};

export default function AdminPage() {
  const [token, setToken] = useState("");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function api(path: string, options: RequestInit = {}) {
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const response = await fetch(base + path, {
      ...options,
      headers: {
        ...(options.headers || {}),
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail?.message || data.detail || "Request failed");
    return data;
  }

  async function load(nextToken: string, nextSearch = search, nextStatus = status) {
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const params = new URLSearchParams({ search: nextSearch, status: nextStatus });
    const [overviewData, usersData] = await Promise.all([
      fetch(base + "/api/admin/overview", { headers: { Authorization: "Bearer " + nextToken } }).then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Administrator access required");
        return data;
      }),
      fetch(base + "/api/admin/users?" + params, { headers: { Authorization: "Bearer " + nextToken } }).then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to load users");
        return data;
      }),
    ]);
    setOverview(overviewData);
    setUsers(usersData.items);
  }

  useEffect(() => {
    const storedToken = localStorage.getItem("cp_token");
    if (!storedToken) {
      window.location.href = "/login";
      return;
    }
    setToken(storedToken);
    load(storedToken).catch((e) => setError(e instanceof Error ? e.message : "Unable to load admin data"));
  }, []);

  async function updateUser(id: number, patch: Record<string, unknown>) {
    setBusy(true);
    setError("");
    try {
      await api("/api/admin/users/" + id, { method: "PATCH", body: JSON.stringify(patch) });
      await load(token, search, status);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to update user");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app-layout">
      <aside className="app-sidebar">
        <a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a>
        <nav className="app-nav">
          <a href="/dashboard">Overview</a>
          <a href="/products">Products</a>
          <a href="/plans">Plans & Billing</a>
          <a className="active" href="/admin">Admin</a>
        </nav>
      </aside>
      <main className="app-main">
        <header className="app-top">
          <div><div className="eyebrow">PLATFORM ADMIN</div><h1>Admin Dashboard</h1><div className="muted">Manage users, account state and subscriptions.</div></div>
          <span className="tag">ADMIN ACCESS</span>
        </header>
        {error && <div className="alert">{error}</div>}
        {overview && (
          <div className="metric-grid">
            <div className="metric-card"><small>Total users</small><strong>{overview.users.total}</strong></div>
            <div className="metric-card"><small>Active users</small><strong>{overview.users.active}</strong></div>
            <div className="metric-card"><small>Suspended users</small><strong>{overview.users.suspended}</strong></div>
            <div className="metric-card"><small>Active listings</small><strong>{overview.products.active_listings}</strong></div>
          </div>
        )}
        <section className="panel">
          <h2>Subscription distribution</h2>
          <div className="table-row">
            {Object.entries(overview?.subscriptions_by_plan || {}).map(([plan, count]) => (
              <b key={plan}>{plan}: {count}</b>
            ))}
            {!overview && <span className="muted">Loading…</span>}
          </div>
        </section>
        <section className="panel">
          <h2>User management</h2>
          <div className="product-form">
            <div className="field"><label htmlFor="admin-search">Search users</label><input id="admin-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or email" /></div>
            <div className="field"><label htmlFor="admin-status">Account status</label><select id="admin-status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="all">All accounts</option><option value="active">Active</option><option value="suspended">Suspended</option></select></div>
          </div>
          <button className="btn" disabled={busy} onClick={() => load(token, search, status)}>Search users</button>
          {users.length === 0 ? <div className="empty-state">No users match the current filters.</div> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>User</th><th>Role</th><th>Plan</th><th>Status</th><th>Usage</th><th>Actions</th></tr></thead>
                <tbody>{users.map((row) => (
                  <tr key={row.id}>
                    <td><b>{row.full_name || "Unnamed"}</b><small>{row.email}</small></td>
                    <td>{row.role}</td>
                    <td>{row.subscription.plan_key}</td>
                    <td>{row.is_active ? "Active" : "Suspended"}</td>
                    <td>{row.subscription.usage.used}/{row.subscription.usage.limit}</td>
                    <td>
                      <button className="text-button" disabled={busy} onClick={() => updateUser(row.id, { role: row.role === "admin" ? "seller" : "admin" })}>
                        {row.role === "admin" ? "Make seller" : "Make admin"}
                      </button>
                      {" · "}
                      <button className="text-button" disabled={busy} onClick={() => updateUser(row.id, { is_active: !row.is_active })}>
                        {row.is_active ? "Suspend" : "Restore"}
                      </button>
                    </td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
