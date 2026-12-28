"use client";

import { ChangeEvent, useEffect, useState } from "react";

type Preview = {
  total_rows: number;
  valid_rows: number;
  importable: boolean;
  records: Array<{ row: number; sku: string; title: string; price: number; status: string }>;
  errors: Array<{ row: number; errors: string[] }>;
};

export default function ProductCsvPage() {
  const [token, setToken] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const stored = localStorage.getItem("cp_token");
    if (!stored) { window.location.href = "/login"; return; }
    setToken(stored);
  }, []);

  function choose(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] || null);
    setPreview(null);
    setMessage("");
    setError("");
  }

  async function previewImport() {
    if (!file) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/products/import/preview", {
        method: "POST",
        headers: { Authorization: "Bearer " + token },
        body,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Preview failed");
      setPreview(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Preview failed");
    } finally {
      setBusy(false);
    }
  }

  async function confirmImport() {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/products/import", {
        method: "POST",
        headers: { Authorization: "Bearer " + token },
        body,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail?.message || data.detail || "Import failed");
      setMessage(data.message);
      setPreview(null);
      setFile(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }

  async function exportCsv() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch((process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000") + "/api/products/export", {
        headers: { Authorization: "Bearer " + token },
      });
      if (!response.ok) {
        const data = await response.json();
        throw new Error(data.detail || "Export failed");
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "commercepilot-products.csv";
      link.click();
      URL.revokeObjectURL(url);
      setMessage("Product CSV exported.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app-layout">
      <aside className="app-sidebar"><a className="brand" href="/dashboard"><span className="brand-mark">C</span>CommercePilot</a><nav className="app-nav"><a href="/dashboard">Overview</a><a href="/products">Products</a><a className="active" href="/products/import">CSV</a><a href="/plans">Plans & Billing</a></nav></aside>
      <main className="app-main">
        <header className="app-top"><div><div className="eyebrow">CATALOGUE DATA</div><h1>Product Import & Export</h1><div className="muted">Preview and validate a CSV before creating products.</div></div></header>
        {error && <div className="alert">{error}</div>}
        {message && <div className="form-success">{message}</div>}
        <section className="panel">
          <h2>CSV format</h2>
          <p className="muted">Required columns: <b>sku,title,price</b>. Optional: <b>description,cost,currency,quantity,status</b>. Status must be <b>draft</b> or <b>active</b>. Maximum 500 rows and 2 MB.</p>
          <div className="product-form">
            <div className="field"><label htmlFor="csv-file">Choose CSV file</label><input id="csv-file" type="file" accept=".csv,text/csv" onChange={choose} /></div>
          </div>
          <button className="btn" disabled={!file || busy} onClick={previewImport}>{busy ? "Working…" : "Preview import"}</button>{" "}
          <button className="btn btn-light" disabled={busy} onClick={exportCsv}>Export my products</button>
        </section>
        {preview && (
          <section className="panel">
            <h2>Import preview</h2>
            <div className="table-row"><span>Detected rows</span><b>{preview.total_rows}</b></div>
            <div className="table-row"><span>Valid rows</span><b>{preview.valid_rows}</b></div>
            {preview.errors.length > 0 && <div className="alert">{preview.errors.map((row) => <div key={row.row}><b>Row {row.row}:</b> {row.errors.join("; ")}</div>)}</div>}
            {preview.records.length > 0 && <div className="table-scroll"><table className="data-table"><thead><tr><th>Row</th><th>SKU</th><th>Product</th><th>Price</th><th>Status</th></tr></thead><tbody>{preview.records.map((row) => <tr key={row.row}><td>{row.row}</td><td>{row.sku}</td><td>{row.title}</td><td>{row.price}</td><td>{row.status}</td></tr>)}</tbody></table></div>}
            <button className="btn" disabled={!preview.importable || busy} onClick={confirmImport}>Confirm import</button>
          </section>
        )}
      </main>
    </div>
  );
}
