"use client";

import { FormEvent, useEffect, useState } from "react";

type Product = {
  id: number;
  sku: string;
  title: string;
  description: string;
  price: number;
  cost: number;
  currency: string;
  quantity: number;
  status: string;
};

const empty = {
  sku: "",
  title: "",
  description: "",
  price: "",
  cost: "",
  currency: "USD",
  quantity: "0",
  status: "draft",
};

export default function ProductsPage() {
  const [items, setItems] = useState<Product[]>([]);
  const [form, setForm] = useState(empty);
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState<number | null>(null);

  async function load(nextToken: string) {
    const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
    const response = await fetch(base + "/api/products", {
      headers: { Authorization: "Bearer " + nextToken },
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Could not load products");
    setItems(data);
  }

  useEffect(() => {
    const storedToken = localStorage.getItem("cp_token");
    if (!storedToken) {
      window.location.href = "/login";
      return;
    }
    setToken(storedToken);
    load(storedToken).catch((e) => setError(e instanceof Error ? e.message : "Could not load products")).finally(() => setLoading(false));
  }, []);

  async function generateDescription() {
    if (form.title.trim().length < 2) {
      setError("Enter a product title before generating a description.");
      return;
    }
    setAiBusy(true);
    setError("");
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(base + "/api/ai/product-description", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify({ title: form.title, category: "", features: [], tone: "clear and persuasive" }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "AI description is unavailable");
      setForm(current => ({ ...current, description: data.description }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "AI description is unavailable");
    } finally {
      setAiBusy(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(base + "/api/products" + (editingId ? "/" + editingId : ""), {
        method: editingId ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
        body: JSON.stringify({
          ...form,
          price: Number(form.price),
          cost: Number(form.cost || 0),
          quantity: Number(form.quantity),
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save product");
      setForm(empty);
      setEditingId(null);
      await load(token);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  function edit(product: Product) {
    setEditingId(product.id);
    setForm({
      sku: product.sku,
      title: product.title,
      description: product.description,
      price: String(product.price),
      cost: String(product.cost),
      currency: product.currency,
      quantity: String(product.quantity),
      status: product.status,
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function archive(id: number) {
    if (!confirm("Archive this product?")) return;
    try {
      const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
      const response = await fetch(base + "/api/products/" + id, {
        method: "DELETE",
        headers: { Authorization: "Bearer " + token },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not archive product");
      await load(token);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    }
  }

  return (
    <div className="app-layout">
      <aside className="app-sidebar">
        <a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a>
        <nav className="app-nav">
          <a href="/dashboard">Overview</a>
          <a href="/stores">My Stores</a>
          <a className="active" href="/products">Products</a>
          <a href="/products/import">CSV Import & Export</a>
          <a href="/plans">Plans & Billing</a>
        </nav>
      </aside>
      <main className="app-main">
        <header className="app-top">
          <div><div className="eyebrow">CATALOGUE</div><h1>Products</h1><div className="muted">Create and manage your product catalogue.</div></div>
          <div><span className="tag">{items.length} RECORDS</span>{" "}<a className="btn btn-light" href="/products/import">Import / Export CSV</a></div>
        </header>
        {error && <div className="alert">{error}</div>}
        <section className="panel">
          <h2>{editingId ? "Edit product" : "Add a product"}</h2>
          <form onSubmit={submit} className="product-form">
            <div className="field"><label>SKU</label><input required value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} placeholder="SKU-001" /></div>
            <div className="field"><label>Product title</label><input required minLength={2} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="Product name" /></div>
            <div className="field"><label>Price</label><input required type="number" min="0.01" step="0.01" value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} /></div>
            <div className="field"><label>Currency</label><input required minLength={3} maxLength={3} value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} /></div>
            <div className="field"><label>Cost</label><input type="number" min="0" step="0.01" value={form.cost} onChange={(e) => setForm({ ...form, cost: e.target.value })} /></div>
            <div className="field"><label>Quantity</label><input type="number" min="0" step="1" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></div>
            <div className="field"><label>Status</label><select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}><option value="draft">Draft</option><option value="active">Active</option>{editingId && form.status === "archived" && <option value="archived">Archived</option>}</select></div>
            <div className="field"><label>Description</label><textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Short product description" /><button type="button" className="btn btn-light" disabled={aiBusy || busy} onClick={generateDescription}>{aiBusy ? "Generating…" : "Generate with AI"}</button></div>
            <button className="btn" disabled={busy}>{busy ? "Saving…" : editingId ? "Save changes" : "Add product"}</button>
            {editingId && <button type="button" className="btn btn-light" onClick={() => { setEditingId(null); setForm(empty); }}>Cancel</button>}
          </form>
        </section>
        <section className="panel">
          <h2>Your catalogue</h2>
          {loading ? <p className="muted">Loading products…</p> : items.length === 0 ? <div className="empty-state">No products yet. Add your first product above.</div> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>Product</th><th>SKU</th><th>Price</th><th>Stock</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>{items.map((product) => (
                  <tr key={product.id}>
                    <td><b>{product.title}</b><small>{product.description}</small></td><td>{product.sku}</td><td>{product.currency} {Number(product.price).toFixed(2)}</td><td>{product.quantity}</td><td><span className="tag">{product.status}</span></td>
                    <td><button className="text-button" onClick={() => edit(product)}>Edit</button>{" · "}<button className="text-button" onClick={() => archive(product.id)} disabled={product.status === "archived"}>Archive</button></td>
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
