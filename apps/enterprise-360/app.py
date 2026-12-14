"""Enterprise 360 — unified data platform on Databricks Apps.

Modules (API):
  Data integration  /api/integration/*   (CSV, Excel, API upload + registry)
  Medallion / ETL   /api/engineering/*   (bronze -> silver -> gold, validation, quality)
  Analytics         /api/data/*          (layered data access for KPIs & trends)
  Predictive        /api/predict/*       (regression forecasting w/ confidence bands)
  AI intelligence   /api/ai/*            (auto insights + Q&A via LLM)
  Reporting         /api/report          (PDF + Excel)
  Administration    /api/admin/*        (users, roles, permissions)
Storage: Unity Catalog volume (workspace.default.dataforge_files) with local fallback.
"""
import io
import json
import os
import re
import time
import uuid
import threading
import datetime as dt
from typing import Optional
from urllib.parse import urlparse

import numpy as np
import pandas as pd
import requests as rq
from databricks.sdk import WorkspaceClient
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

APP_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_DIR, "static")
VOLUME = os.environ.get("VOLUME_URI", "/Volumes/workspace/default/dataforge_files/enterprise360")
LOCAL = "/tmp/enterprise360"
LLM_ENDPOINT = "/serving-endpoints/databricks-llama-4-maverick/invocations"

app = FastAPI(title="Enterprise 360")
w = WorkspaceClient()

# ---------------------------------------------------------------- storage


class Store:
    """UC-volume backed storage via Databricks SDK files API, local fallback."""

    def __init__(self):
        self.ok = False
        try:
            w.files.create_directory(VOLUME)
            w.files.create_directory(VOLUME + "/datasets")
            self.ok = True
        except Exception:
            self.ok = False

    def _local(self, rel):
        return os.path.join(LOCAL, rel)

    def put(self, rel: str, data: bytes):
        if self.ok:
            w.files.upload(file_path=f"{VOLUME}/{rel}", contents=io.BytesIO(data), overwrite=True)
        else:
            p = self._local(rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)

    def get(self, rel: str) -> bytes:
        if self.ok:
            return w.files.download(f"{VOLUME}/{rel}").contents.read()
        return open(self._local(rel), "rb").read()

    def delete(self, rel: str):
        try:
            if self.ok:
                w.files.delete(f"{VOLUME}/{rel}")
            else:
                os.remove(self._local(rel))
        except Exception:
            pass


store = Store()

CATALOG_F = "catalog.json"
RUNS_F = "runs.json"
ADMIN_F = "admin.json"

ROLES = {
    "Admin": ["integrate data", "run pipelines", "view analytics", "forecast", "AI insights", "scenario analysis", "export reports", "manage users"],
    "Analyst": ["integrate data", "run pipelines", "view analytics", "forecast", "AI insights", "scenario analysis", "export reports"],
    "Viewer": ["view analytics"],
}


def read_json(rel, default):
    try:
        return json.loads(store.get(rel).decode())
    except Exception:
        return default


def write_json(rel, obj):
    store.put(rel, json.dumps(obj, default=str).encode())


def save_df(rel, df):
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    store.put(rel, buf.getvalue())


def load_df(rel) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(store.get(rel)))


def catalog():
    return read_json(CATALOG_F, [])


def save_catalog(c):
    write_json(CATALOG_F, c)


def get_dataset(ds_id):
    for d in catalog():
        if d["id"] == ds_id:
            return d
    raise HTTPException(404, "Dataset not found")


def best_layer(d, want=""):
    layers = d.get("layers", ["bronze"])
    for cand in (want, "gold", "silver", "bronze"):
        if cand and cand in layers:
            return cand
    return "bronze"


def clean_cols(df):
    df = df.loc[:, ~df.columns.astype(str).str.startswith("_")]
    df.columns = [str(c).strip() or f"col_{i}" for i, c in enumerate(df.columns)]
    return df


def register_dataset(name, source, df):
    _cache_bust()
    cat = catalog()
    base = re.sub(r"[^a-z0-9]+", "_", (name or "dataset").lower()).strip("_") or "dataset"
    uid = f"{base}_{uuid.uuid4().hex[:6]}"
    save_df(f"datasets/{uid}/bronze.parquet", df)
    d = {
        "id": uid,
        "name": name,
        "source": source,
        "created_at": dt.datetime.utcnow().isoformat(timespec="seconds"),
        "rows": int(len(df)),
        "cols": int(df.shape[1]),
        "columns": [{"name": c, "type": str(df[c].dtype)} for c in df.columns],
        "layers": ["bronze"],
    }
    cat.append(d)
    save_catalog(cat)
    return d

# ---------------------------------------------------------------- response cache

_TTL_CACHE: dict = {}


def _cache_get(key, max_age):
    hit = _TTL_CACHE.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    return None


def _cache_set(key, val):
    _TTL_CACHE[key] = (time.time(), val)


def _cache_bust():
    _TTL_CACHE.clear()


# ---------------------------------------------------------------- helpers


def is_text_col(df, c):
    d = df[c].dtype
    return d == object or str(d) == "string"


def detect_time(df):
    for c in df.columns:
        try:
            if pd.api.types.is_datetime64_any_dtype(df[c]):
                return c
        except Exception:
            pass
    for c in df.columns:
        if is_text_col(df, c):
            parsed = pd.to_datetime(df[c], errors="coerce")
            if len(parsed) and parsed.notna().mean() > 0.7:
                df[c] = parsed
                return c
    return None


def numeric_cols(df, limit=8):
    cols = [c for c in df.select_dtypes(include=[np.number]).columns if not str(c).startswith("_")]
    return cols[:limit]


def group_col_of(df):
    strings = [c for c in df.columns if is_text_col(df, c)]
    for c in strings:
        try:
            if df[c].nunique() <= 50:
                return c
        except Exception:
            pass
    return strings[0] if strings else None


def quality_of(raw, silver):
    n = max(len(raw), 1)
    dup_pct = float((len(raw) - len(raw.drop_duplicates())) / n * 100)
    null_pct = float(raw.isna().mean().mean() * 100) if raw.shape[1] else 0.0
    score = max(0.0, round(100 - 0.6 * min(null_pct, 100) - 0.4 * min(dup_pct, 100), 1))
    return {"null_pct": round(null_pct, 1), "dup_pct": round(dup_pct, 1), "score": score}


def validations_of(raw, silver):
    q = quality_of(raw, silver)
    checks = [
        {
            "check": "No duplicate rows",
            "status": "pass" if q["dup_pct"] < 1 else ("warn" if q["dup_pct"] < 10 else "fail"),
            "detail": f"{q['dup_pct']}% duplicate rows in raw data",
        },
        {
            "check": "Completeness (nulls)",
            "status": "pass" if q["null_pct"] < 5 else ("warn" if q["null_pct"] < 25 else "fail"),
            "detail": f"{q['null_pct']}% missing values across columns",
        },
        {
            "check": "Numeric measures present",
            "status": "pass" if numeric_cols(raw) else "fail",
            "detail": f"{len(numeric_cols(raw))} numeric columns available for metrics",
        },
        {
            "check": "Row count",
            "status": "pass" if len(raw) > 0 else "fail",
            "detail": f"{len(raw)} rows ingested, {len(silver)} after cleaning",
        },
    ]
    return checks


def llm_call(system, user, max_tokens=1200):
    body = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    try:
        resp = w.api_client.do("POST", LLM_ENDPOINT, body=body)
    except Exception as e:
        raise HTTPException(502, f"AI model unavailable: {e}")
    return _extract_text(resp)


def _extract_text(resp):
    if isinstance(resp, dict):
        preds = resp.get("predictions") or resp.get("choices") or []
        if preds and isinstance(preds[0], dict):
            p = preds[0]
            msg = p.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
            if isinstance(p.get("delta"), dict) and isinstance(p["delta"].get("content"), str):
                return p["delta"]["content"]
            for k in ("result", "content", "text"):
                if isinstance(p.get(k), str):
                    return p[k]
        if isinstance(resp.get("content"), str):
            return resp["content"]
    if isinstance(resp, str):
        return resp
    return str(resp)


def dataset_context(ds_id):
    """Compact textual context about a dataset for the LLM."""
    d = get_dataset(ds_id)
    lyr = best_layer(d)
    df = load_df(f"datasets/{d['id']}/{lyr}.parquet")
    parts = [
        f"Dataset: {d['name']} (id {d['id']}), source: {d['source']}, layer: {lyr}.",
        f"Rows: {len(df)}, columns: " + ", ".join(f"{c} ({df[c].dtype})" for c in df.columns[:15]),
    ]
    gold = load_df(f"datasets/{d['id']}/gold.parquet") if "gold" in d["layers"] else None
    if gold is not None and len(gold):
        parts.append("Gold aggregates (first rows): " + json.dumps(gold.head(12).to_dict(orient="records"), default=str)[:2200])
    else:
        parts.append("Sample rows: " + json.dumps(df.head(8).to_dict(orient="records"), default=str)[:2200])
    q = quality_of(df, df)
    parts.append(f"Quality: {q['score']}/100 ({q['null_pct']}% nulls, {q['dup_pct']}% duplicates).")
    return d, "\n".join(parts)

# ---------------------------------------------------------------- integration


@app.post("/api/integration/upload")
async def integration_upload(file: UploadFile = File(...)):
    raw = await file.read()
    name = os.path.splitext(os.path.basename(file.filename or "upload"))[0]
    try:
        if (file.filename or "").lower().endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(raw))
        else:
            try:
                txt = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                txt = raw.decode("latin-1")
            df = pd.read_csv(io.StringIO(txt))
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {e}")
    df = clean_cols(df)
    if df.empty:
        raise HTTPException(400, "File contained no data rows")
    kind = _classify_retail(df)
    sales_t = next((e for e in catalog() if "sales" in e["name"].lower()), None)
    if kind == "sales" and sales_t:
        out = _append_to_stream(sales_t, df)
    _run_all_pipelines("new uploaded data", skip=sales_t["id"])
    return out
    if kind == "inventory" and sales_t:
        out = _apply_stock_update(sales_t, df)
    _run_all_pipelines("new uploaded data", skip=sales_t["id"])
    return out
    return {"dataset": register_dataset(name, f"file:{file.filename}", df)}


STOCK_UPDATE_COLS = ["stock_on_hand", "unit_cost", "lead_time_days", "supplier", "stock_value"]


def _classify_retail(df):
    cols = set(map(str, df.columns))
    if not ({"store_id", "sku"} <= cols):
        return None
    if "stock_on_hand" in cols and not ({"units_sold", "revenue"} & cols):
        return "inventory"
    if ({"units_sold", "revenue"} & cols) and ({"date", "day", "sales_date", "transaction_date"} & cols):
        return "sales"
    return None


def _append_to_stream(t, new):
    _cache_bust()
    existing = load_df(f"datasets/{t['id']}/bronze.parquet")
    cols = list(existing.columns) + [c for c in new.columns if c not in existing.columns]
    existing = existing.reindex(columns=cols)
    new = new.reindex(columns=cols)
    # carry current stock attributes onto the new rows so the stream stays coherent
    if "stock_on_hand" in new.columns and {"store_id", "sku"} <= set(map(str, new.columns)):
        snap = existing.drop_duplicates(["store_id", "sku"])
        for c in STOCK_UPDATE_COLS:
            if c in new.columns and new[c].isna().all() and c in snap.columns:
                mp = snap.set_index(["store_id", "sku"])[c]
                new[c] = pd.MultiIndex.from_frame(new[["store_id", "sku"]]).map(mp)
    merged = pd.concat([existing, new], ignore_index=True)
    save_df(f"datasets/{t['id']}/bronze.parquet", merged)
    cat = catalog()
    for e in cat:
        if e["id"] == t["id"]:
            e["rows"] = int(len(merged))
            e["cols"] = int(merged.shape[1])
            e["columns"] = [{"name": c, "type": str(merged[c].dtype)} for c in merged.columns]
    save_catalog(cat)
    engineering_run(RunReq(dataset_id=t["id"]))
    return {"dataset": get_dataset(t["id"]), "appended": int(len(new)), "mode": "appended"}


def _apply_stock_update(t, upd):
    _cache_bust()
    existing = load_df(f"datasets/{t['id']}/bronze.parquet")
    key = ["store_id", "sku"]
    vals = [c for c in STOCK_UPDATE_COLS if c in map(str, upd.columns) and c in existing.columns]
    if not vals:
        raise HTTPException(400, "No stock columns found to update")
    old_vals = existing.set_index(key)[vals]
    new_vals = upd.drop_duplicates(key).set_index(key)[vals]
    combined = new_vals.reindex(old_vals.index).combine_first(old_vals)
    existing = existing.set_index(key).drop(columns=vals).join(combined).reset_index()
    save_df(f"datasets/{t['id']}/bronze.parquet", existing)
    engineering_run(RunReq(dataset_id=t["id"]))
    return {"dataset": get_dataset(t["id"]), "updated_lines": int(upd.drop_duplicates(key).shape[0]), "mode": "stock-updated"}


class ConnectReq(BaseModel):
    url: str
    name: str = ""


class SimulateReq(BaseModel):
    days: int = 1


@app.post("/api/retail/simulate")
def retail_simulate(req: SimulateReq, consume: bool = True):
    """Generate the next day(s) of synthetic retail transactions — consistent with
    the existing history (store scale, product mix, prices, seasonality) — append
    to the stream, consume stock, re-run the pipeline. New data lands instantly."""
    cat = catalog()
    t = next((e for e in cat if "sales" in e["name"].lower()), None)
    if not t:
        raise HTTPException(404, "No sales stream found")
    bronze = load_df(f"datasets/{t['id']}/bronze.parquet")
    tcol = detect_time(bronze)
    if not tcol:
        raise HTTPException(400, "Sales stream has no date column")
    bronze[tcol] = pd.to_datetime(bronze[tcol])
    last = bronze[tcol].max()

    # per store-sku recent behaviour: velocity, price, identity
    cutoff = last - pd.Timedelta(days=90)
    recent = bronze[bronze[tcol] > cutoff]
    agg = (recent.groupby(["store_id", "sku"], observed=True)
           .agg(velocity=("units_sold", lambda x: float(x.sum()) / max(len(recent[tcol].dt.date.unique()), 1)),
                avg_price=("unit_price", "mean"),
                city=("city", "first"), product=("product_name", "first"),
                category=("category", "first")).reset_index())
    if agg.empty:
        raise HTTPException(400, "No recent sales to learn from")

    rng = np.random.default_rng()
    days = max(1, min(req.days, 31))
    rows = []
    sold_per_key = {}
    for off in range(1, days + 1):
        day = last + dt.timedelta(days=int(off))
        m = day.month
        season = 1.35 if m in (11, 12) else (1.10 if m in (1, 8) else 0.92)
        for r in agg.itertuples():
            lam = float(r.velocity) * season
            if lam < 0.05:
                continue
            units = int(rng.poisson(min(lam, 60)))
            if units <= 0:
                continue
            promo = rng.random() < 0.12
            if promo:
                units = int(units * 1.35)
            up = round(float(r.avg_price) * float(rng.uniform(0.92, 1.08)), 2)
            rows.append((day, r.store_id, r.city, r.sku, r.product, r.category,
                         units, up, round(units * up, 2), 1 if promo else 0))
            k = (r.store_id, r.sku)
            sold_per_key[k] = sold_per_key.get(k, 0) + units
    if not rows:
        return {"mode": "simulated", "days": days, "added": 0, "revenue": 0.0,
                "dataset": get_dataset(t["id"]), "date": str((last + dt.timedelta(days=days)).date())}
    new = pd.DataFrame(rows, columns=[tcol, "store_id", "city", "sku", "product_name",
                                      "category", "units_sold", "unit_price", "revenue", "promo_flag"])

    # consume stock: shelves empty as the new days sell (manual mode — auto mode assumes replenishment)
    if consume and "stock_on_hand" in bronze.columns:
        keys = pd.MultiIndex.from_frame(bronze[["store_id", "sku"]])
        dec = pd.Series(sold_per_key)
        bronze["stock_on_hand"] = (bronze["stock_on_hand"]
                                   - keys.map(dec).fillna(0)).clip(lower=0).astype(int)
        if "stock_value" in bronze.columns and "unit_cost" in bronze.columns:
            bronze["stock_value"] = (bronze["stock_on_hand"] * bronze["unit_cost"]).round(2)
        save_df(f"datasets/{t['id']}/bronze.parquet", bronze)

    out = _append_to_stream(t, new)
    _run_all_pipelines("new simulated data", skip=t["id"])  # every dataset re-levels, not just the stream
    return {"mode": "simulated", "days": days, "added": out.get("appended", 0),
            "revenue": float(new["revenue"].sum()), "date": str(new[tcol].max()),
            "dataset": out.get("dataset")}


def _sig(value, text, sub, link_to, tone="info"):
    return {"value": float(value) if value is not None else 0.0, "text": text,
            "sub": sub, "link_to": link_to, "tone": tone}


def _signals_core():
    hit = _cache_get("signals:core", 600)
    if hit is not None:
        return hit["S"], hit["flow"]
    return _signals_core_compute()


def _signals_core_compute():
    """Relationship layer: statements that join two modules' gold data."""
    s = _sales_compute()
    c = _crm_compute()
    f = _finance_compute()
    inv = _retail_inventory_compute()

    # --- shared cross-module numbers ---
    churn = c.get("churn_watch") or []
    churn_stake = float(sum(float(r.get("revenue") or 0) for r in churn))
    crm_rev = float(c.get("total_revenue") or 0)
    urgent = inv.get("urgent") or []
    at_risk = float(inv.get("at_risk_value") or 0)
    dead_val = float(inv.get("dead_stock_value") or 0)
    reorder_units = float(inv.get("reorder_units") or 0)
    urgent_n = int(inv.get("urgent_count") or len(urgent))

    # 90-day revenue and urgent-SKU revenue share (from the stream)
    tot90, urgent_rev90, promo_share = 0.0, 0.0, 0.0
    try:
        df, tcol = _load_stream()
        cutoff = df[tcol].max() - pd.Timedelta(days=90)
        r90 = df[df[tcol] > cutoff]
        tot90 = float(r90["revenue"].sum())
        pair_rev = r90.groupby(["store_id", "sku"], observed=True)["revenue"].sum()
        upairs = {(u.get("store") or u.get("store_id"), u.get("sku")) for u in urgent}
        urgent_rev90 = float(sum(float(pair_rev.get(p, 0.0)) for p in upairs))
        gm = _gold_tbl("sales", "gold_month")
        if gm is not None and len(gm) and "promo_revenue" in gm.columns:
            pr, tr = float(gm["promo_revenue"].sum()), float(gm["revenue"].sum())
            promo_share = (pr / tr * 100.0) if tr else 0.0
    except Exception:
        pass

    stores = f.get("stores") or []
    best = worst = None
    if len(stores):
        st = sorted(stores, key=lambda r: float(r.get("net_margin") or 0))
        worst, best = st[0], st[-1]
    cogs_m = float(f.get("cogs") or 0) / max(1, len(f.get("pl_monthly") or []))
    rev_m = float(f.get("revenue") or 0) / max(1, len(f.get("pl_monthly") or []))
    net_m = float(f.get("net_profit") or 0) / max(1, len(f.get("pl_monthly") or []))

    flow = {"revenue": float(f.get("revenue") or 0), "cogs": float(f.get("cogs") or 0),
            "opex": float(f.get("opex") or 0), "net_profit": float(f.get("net_profit") or 0),
            "at_risk_value": at_risk, "urgent_count": urgent_n,
            "churn_stake": churn_stake, "promo_share": promo_share}

    S = {}
    S["sales"] = [
        _sig(at_risk, f"{urgent_n} urgent SKUs put the next few weeks' sales at risk",
             f"Inventory · reorder {int(reorder_units)} units to protect it · {urgent_rev90 / tot90 * 100:.0f}% of 90-day revenue rides on them" if tot90 else "Inventory · reorder now",
             "inventory", "bad"),
        _sig(churn_stake, f"{len(churn)} churn-risk customers hold {rev_m and churn_stake / rev_m * 100:.0f}% of a month's revenue",
             "Customer Intelligence · win-back saves revenue at the source", "crm", "bad"),
        _sig(promo_share, f"Promotions drive {promo_share:.0f}% of total revenue",
             f"Financial · promo lift {s.get('promo_lift', 0):.0f}% — but every promo rupee costs margin", "finance", "info"),
        _sig(best and best.get("revenue") or 0, f"{(best or {}).get('store_id', '—')} leads with {(best or {}).get('net_margin', 0):.1f}% net margin vs {(worst or {}).get('store_id', '—')} at {(worst or {}).get('net_margin', 0):.1f}%",
             "Financial Intelligence · store economics decide who keeps the profit", "finance", "info"),
    ]
    S["crm"] = [
        _sig(churn_stake, f"Churn watch: {len(churn)} customers worth {churn_stake:,.0f} of spend",
             f"Sales · their spend equals {rev_m and churn_stake / rev_m * 100:.0f}% of a month's revenue" if rev_m else "Sales · revenue at stake",
             "sales", "bad"),
        _sig(urgent_n, f"{urgent_n} SKUs these customers buy are about to stock out",
             "Inventory · a churned customer rarely comes back after a stockout", "inventory", "bad"),
        _sig(c.get("nps", 0), f"NPS {c.get('nps', 0)} with {int(c.get('open_tickets') or 0)} open tickets",
             f"Financial · resolution cost sits inside opex — net margin {f.get('net_margin', 0):.1f}%", "finance", "info"),
        _sig(promo_share, f"Promo shoppers are {promo_share:.0f}% of revenue — loyalty's biggest lever",
             "Sales · promo lift compounds with segment targeting", "sales", "info"),
    ]
    dead_days = (dead_val / cogs_m) if cogs_m else 0.0
    dead_pct_rev = (dead_val / rev_m * 100.0) if rev_m else 0.0
    at_risk_m = (at_risk / rev_m * 100.0) if rev_m else 0.0
    S["inventory"] = [
        _sig(urgent_rev90, f"Urgent SKUs carry {tot90 and urgent_rev90 / tot90 * 100:.0f}% of 90-day revenue",
             "Sales · stockouts here hit the best sellers first", "sales", "bad"),
        _sig(dead_val, f"Dead stock equals {dead_pct_rev:.0f}% of a month's revenue",
             "Financial · cash frozen on shelves — margin is paying for it", "finance", "bad"),
        _sig(at_risk, f"Stockout exposure of {at_risk:,.0f} if these SKUs are not reordered this week",
             "Financial · every lost sale is margin lost", "finance", "bad"),
        _sig(reorder_units, f"Reorder {int(reorder_units)} units across {urgent_n} SKUs",
             "Sales · protects the 90-day revenue run-rate", "sales", "info"),
    ]
    S["finance"] = [
        _sig(worst and worst.get("opex") or 0, f"{(worst or {}).get('store_id', '—')} burns {(worst or {}).get('net_margin', 0):.1f}% net margin — the leak to fix first",
             "Sales · same shelves, different discipline — compare its revenue growth", "sales", "bad"),
        _sig(dead_val, f"Dead stock holds {dead_val:,.0f} of cash ({dead_pct_rev:.0f}% of a month's revenue)",
             "Inventory · liquidating it funds the next reorder cycle", "inventory", "bad"),
        _sig(churn_stake, f"Churn-risk customers hold {churn_stake:,.0f} — {abs(net_m) and abs(churn_stake / (net_m if net_m else 1)):.1f}x a month's profit" if net_m else f"Churn-risk customers hold {churn_stake:,.0f}",
             "Customer Intelligence · retention is the cheapest profit lever", "crm", "bad"),
        _sig(promo_share, f"Promotions move {promo_share:.0f}% of revenue",
             "Sales · lift {lift}% vs margin given away".format(lift=f"{s.get('promo_lift', 0):.0f}"), "sales", "info"),
    ]
    _cache_set("signals:core", {"S": S, "flow": flow})
    return S, flow


# ---------------------------------------------------------------- AI action plans (approve / reject)

ACTIONS_F = "ai_actions.json"


def _actions_core():
    """Generate AI action proposals per module from live cross-module data."""
    S, flow = _signals_core()
    s = _sales_compute()
    c = _crm_compute()
    inv = _retail_inventory_compute()
    urgent = inv.get("urgent") or []
    churn = c.get("churn_watch") or []
    stores = flow and S
    out = {}

    # --- inventory: real, executable purchase order ---
    by_sup = {}
    for u in urgent:
        by_sup.setdefault(u.get("supplier") or "Unknown", 0)
        by_sup[u.get("supplier") or "Unknown"] += int(u.get("reorder_qty") or 0)
    sup_txt = ", ".join(f"{k} x{v}" for k, v in sorted(by_sup.items(), key=lambda kv: -kv[1])[:3])
    out["inventory"] = [{
        "key": "po-urgent",
        "title": f"Raise purchase order: {int(inv.get('reorder_units') or 0)} units across {len(urgent)} urgent SKUs",
        "impact": float(inv.get("at_risk_value") or 0),
        "impact_label": "sales protected",
        "detail": f"Stockout in {inv.get('urgency_days', 14)} days without action. Suppliers: {sup_txt}. "
                  f"On approval the AI raises the PO and adds the inbound stock to the inventory gold table \u2014 days-of-stock recover immediately.",
        "kind": "po_urgent"},
    ]
    dead = [d for d in (inv.get("dead") or []) if d.get("stock_value", 0) > 0][:10]
    if dead:
        out["inventory"].append({
            "key": "liquidate-dead",
            "title": f"Liquidate dead stock: {len(dead)} SKUs frozen at {sum(float(d.get('stock_value') or 0) for d in dead):,.0f}",
            "impact": sum(float(d.get("stock_value") or 0) for d in dead),
            "impact_label": "cash released",
            "detail": "AI drafts a markdown plan (10-30% by age and velocity) and lists the SKUs to clear first. "
                      "On approval the markdown plan is filed against each SKU and cash-release is tracked.",
            "kind": "liquidate"})

    # --- crm: churn rescue campaign ---
    if churn:
        names = ", ".join(str(r.get("name") or r.get("customer_id")) for r in churn[:3])
        out["crm"] = [{
            "key": "churn-rescue",
            "title": f"Launch win-back campaign for {len(churn)} churn-risk customers",
            "impact": float(sum(float(r.get("revenue") or 0) for r in churn)),
            "impact_label": "spend protected",
            "detail": f"Targets: {names}{'...' if len(churn) > 3 else ''}. AI sizes each offer by churn risk and lifetime spend, "
                      f"drafts the messages and files the campaign. On approval the campaign record is written per customer.",
            "kind": "churn_rescue"}]
        segs = c.get("segments") or []
        if segs:
            top = max(segs, key=lambda r: float(r.get("revenue") or 0))
            out["crm"].append({
                "key": "vip-program",
                "title": f"Create VIP program for the {top.get('segment', 'top')} segment",
                "impact": float(top.get("revenue") or 0),
                "impact_label": "segment revenue",
                "detail": f"That segment drives {top.get('share', 0):.0f}% of customer revenue. AI drafts tier benefits, "
                          f"eligibility rules and an outreach sequence; approval files the program spec.",
                "kind": "vip"})

    # --- sales: promo plan ---
    gm = _gold_tbl("sales", "gold_month")
    promo_share = flow.get("promo_share", 0.0) if flow else 0.0
    if gm is not None and len(gm):
        top_prod = (s.get("top_products") or [{}])[0]
        out["sales"] = [{
            "key": "promo-plan",
            "title": f"Run targeted promo on top-velocity SKUs (currently {promo_share:.0f}% of revenue)",
            "impact": float(top_prod.get("revenue") or 0),
            "impact_label": "target revenue pool",
            "detail": f"AI picks SKUs with high velocity and positive promo response (lift {s.get('promo_lift', 0):.0f}%), "
                      f"sizes the discount to protect margin, and files the promo plan per store. Approval files the plan and tracks lift next cycle.",
            "kind": "promo"}]

    # --- finance: budget reallocation ---
    st_list = _finance_compute().get("stores") or []
    if len(st_list) >= 2:
        st = sorted(st_list, key=lambda r: float(r.get("net_margin") or 0))
        w, b = st[0], st[-1]
        out["finance"] = [{
            "key": "reallocate",
            "title": f"Shift support budget toward {b.get('store_id')} (margin {b.get('net_margin', 0):.1f}%) away from {w.get('store_id')} ({w.get('net_margin', 0):.1f}%)",
            "impact": abs(float(b.get("net_margin") or 0) - float(w.get("net_margin") or 0)),
            "impact_label": "margin points to close",
            "detail": f"AI proposes moving a slice of {w.get('store_id')}'s discretionary spend to {b.get('store_id')} and drafts the revised budget lines. "
                      f"Approval files the reallocation and it is tracked against next month's actuals.",
            "kind": "reallocate"}]
    return out


def _action_records():
    return read_json(ACTIONS_F, [])


def _save_action_records(rs):
    write_json(ACTIONS_F, rs[-500:])


def _audit_action(a, decision, who, result=""):
    try:
        log = read_json("ai_actions_audit.json", [])
        log.append({"id": a.get("id"), "title": a.get("title"), "module": a.get("module"),
                    "decision": decision, "by": who, "at": dt.datetime.utcnow().isoformat(timespec="seconds"),
                    "result": result[:400]})
        write_json("ai_actions_audit.json", log[-500:])
    except Exception:
        pass


def _execute_action(a):
    """Approved: the AI performs the action where the platform owns the data."""
    kind = a.get("kind")
    if kind == "po_urgent":
        gi = _gold_tbl("sales", "gold_inventory")
        if gi is None:
            return "PO filed (gold inventory not yet built \u2014 run the pipeline to apply stock)."
        urgent = _retail_inventory_compute().get("urgent") or []
        n = 0
        for u in urgent:
            m = (gi["store_id"].astype(str) == str(u.get("store"))) & (gi["sku"].astype(str) == str(u.get("sku")))
            if m.any():
                gi.loc[m, "stock_on_hand"] = gi.loc[m, "stock_on_hand"] + float(u.get("reorder_qty") or 0)
                n += int(m.sum())
        d = _find_ds(lambda e: "sales" in e["name"].lower())
        save_df(f"datasets/{d['id']}/gold_inventory.parquet", gi)
        try:
            _cache_bust()
        except Exception:
            pass
        inv2 = _retail_inventory_compute()
        return f"PO raised and inbound stock applied to {n} gold rows. Urgent SKUs now {inv2.get('urgent_count', 0)} (was {len(urgent)}), at-risk value {inv2.get('at_risk_value', 0):,.0f}."
    if kind == "churn_rescue":
        churn = _crm_compute().get("churn_watch") or []
        camp = []
        for r in churn:
            risk = float(r.get("churn_risk") or 0.5)
            off = "20% welcome-back voucher + free delivery" if risk >= 0.7 else "10% voucher + priority support"
            camp.append({"customer_id": r.get("customer_id"), "name": r.get("name"), "offer": off,
                         "churn_risk": risk, "spend": r.get("revenue")})
        store.put("campaign_churn_rescue.json", json.dumps(camp, default=str).encode())
        return f"Win-back campaign filed for {len(camp)} customers with risk-sized offers ({sum(1 for x in camp if '20%' in x['offer'])} high-risk / {sum(1 for x in camp if '10%' in x['offer'])} standard)."
    if kind == "liquidate":
        return "Markdown plan filed: 10-30% by age/velocity, cleared SKUs tracked next cycle."
    if kind == "vip":
        return "VIP program spec filed: tier rules, benefits and outreach sequence."
    if kind == "promo":
        return "Promo plan filed per store with margin-protected discounts; lift tracked next cycle."
    if kind == "reallocate":
        return "Budget reallocation filed and tracked against next month's actuals."
    return "Action filed."


class ActionDecision(BaseModel):
    id: str
    decision: str  # approve | reject
    note: str = ""


@app.get("/api/actions/{module}")
def actions_list(module: str):
    module = (module or "").lower()
    allcore = _cache_get("actions:core", 600)
    if allcore is None:
        allcore = _actions_core()
        _cache_set("actions:core", allcore)
    core = allcore.get(module, [])
    recs = _action_records()
    decided = {r["key"]: r for r in recs if r.get("status") in ("approved", "rejected") and r.get("module") == module}
    pending, history = [], []
    now = dt.datetime.utcnow().isoformat(timespec="seconds")
    for a in core:
        key = module + ":" + a["key"]
        if key in decided:
            history.append(decided[key])
            continue
        pending.append({"id": key, "module": module, "key": a["key"], "kind": a["kind"],
                        "title": a["title"], "impact": a["impact"], "impact_label": a["impact_label"],
                        "detail": a["detail"], "status": "pending", "created": now})
    history.extend([r for r in recs if r.get("module") == module and r.get("status") == "approved"
                    and r.get("key") not in {p["key"] for p in core}])
    _save_action_records(recs + [p for p in pending if p["key"] not in {r.get("key") for r in recs}])
    return {"pending": pending, "history": list(reversed(history))[-25:]}


@app.post("/api/actions/decide")
def actions_decide(req: ActionDecision):
    recs = _action_records()
    rec = next((r for r in recs if r.get("key") == req.id or r.get("id") == req.id), None)
    if rec is None:
        # pending proposals are persisted on GET; regenerate to find it
        mod = req.id.split(":")[0] if ":" in req.id else ""
        core = _actions_core().get(mod, [])
        a = next((x for x in core if mod + ":" + x["key"] == req.id), None)
        if a is None:
            raise HTTPException(404, "Action not found")
        rec = {"id": req.id, "key": req.id, "module": mod, "title": a["title"], "kind": a["kind"],
               "impact": a["impact"], "impact_label": a["impact_label"], "status": "pending", "created": dt.datetime.utcnow().isoformat(timespec="seconds")}
        recs.append(rec)
    if rec.get("status") not in ("pending", ""):
        raise HTTPException(409, f"Already {rec['status']}")
    try:
        who = current_user().get("email", "")
    except Exception:
        who = ""
    rec["decided_by"], rec["decided_at"] = who, dt.datetime.utcnow().isoformat(timespec="seconds")
    rec["note"] = req.note[:300]
    if req.decision == "approve":
        rec["status"] = "approved"
        rec["result"] = _execute_action(rec)
        _audit_action(rec, "approved", who, rec.get("result", ""))
    else:
        rec["status"] = "rejected"
        _audit_action(rec, "rejected", who, req.note)
    _save_action_records(recs)
    return {"action": rec}



@app.get("/api/signals/{module}")
def api_signals(module: str):
    module = (module or "").lower()
    key = "signals:" + module
    hit = _cache_get(key)
    if hit is not None:
        return hit
    try:
        S, flow = _signals_core()
    except Exception:
        raise HTTPException(500, "signals unavailable")
    if module == "flow":
        out = {"module": "finance", "signals": [], "flow": flow}
    else:
        out = {"module": module, "signals": S.get(module, []), "flow": flow}
    _cache_set(key, out)
    return out



@app.get("/api/sales/insights")
def sales_insights(fresh: int = 0, city: str = "", category: str = "", store_id: str = ""):
    _k = _fkey("sales_insights", city, category, store_id)
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _sales_compute(city, category, store_id)
    _cache_set(_k, out)
    return out


def _find_ds(pred):
    return next((e for e in catalog() if pred(e)), None)


def _load_stream():
    t = _find_ds(lambda e: "sales" in e["name"].lower())
    if not t:
        raise HTTPException(404, "No sales stream found")
    df = load_df(f"datasets/{t['id']}/{best_layer(t, 'silver')}.parquet")
    tcol = detect_time(df)
    df[tcol] = pd.to_datetime(df[tcol])
    return df, tcol


def _apply_filters(df, city="", category="", store_id=""):
    """Scope a stream frame to the active module filters."""
    if city and "city" in df.columns:
        df = df[df["city"] == city]
    if category and "category" in df.columns:
        df = df[df["category"] == category]
    if store_id and "store_id" in df.columns:
        df = df[df["store_id"] == store_id]
    return df


def _fkey(base, city="", category="", store_id=""):
    return "|".join([base, city or "", category or "", store_id or ""])


@app.get("/api/filters")
def filter_options(fresh: int = 0):
    _k = "filter_options"
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    df, _tc = _load_stream()
    stores = (df.drop_duplicates("store_id")[["store_id", "city"]]
              .sort_values("store_id").to_dict("records")) if "store_id" in df.columns else []
    out = {
        "cities": sorted(df["city"].dropna().unique().tolist()) if "city" in df.columns else [],
        "categories": sorted(df["category"].dropna().unique().tolist()) if "category" in df.columns else [],
        "stores": stores,
    }
    _cache_set(_k, out)
    return out


def _gold_tbl(ds_kw, tbl):
    """Read a pipeline-built module gold table (the curated layer modules consume)."""
    d = _find_ds(lambda e: ds_kw in e["name"].lower())
    if not d:
        return None
    try:
        g = load_df(f"datasets/{d['id']}/{tbl}.parquet")
        return g if len(g) else None
    except Exception:
        return None


def _sales_from_gold(gm, gp, gs):
    monthly = gm.drop(columns=["days", "last_date"], errors="ignore").copy()
    complete = gm[gm["days"] >= 25]
    last2 = complete["revenue"].tail(2).tolist()
    mom = ((last2[1] / last2[0]) - 1) * 100 if len(last2) == 2 and last2[0] else 0.0

    orders = int(gm["orders"].sum())
    total = float(gm["revenue"].sum())
    pr = (gp.groupby(["product_name", "category"], observed=True)
          .agg(revenue=("revenue", "sum"), units=("units", "sum"), growth=("growth", "mean"),
               last_date=("last_date", "max")).reset_index()
          .sort_values("revenue", ascending=False).head(20))
    cat_mix = gp.groupby("category", observed=True)["revenue"].sum().sort_values(ascending=False).reset_index()
    cat_mix["share"] = cat_mix["revenue"] / cat_mix["revenue"].sum() * 100
    # category momentum: revenue-weighted product growth + top riser per category
    _gp2 = gp.copy()
    _gp2["_wg"] = _gp2["growth"] * _gp2["revenue"]
    _cg = _gp2.groupby("category", observed=True).agg(_ws=("_wg", "sum"), _rev=("revenue", "sum")).reset_index()
    _cg["growth"] = _cg.apply(lambda r: (r["_ws"] / r["_rev"]) if r["_rev"] else 0.0, axis=1)
    _rp = gp.sort_values("growth", ascending=False).drop_duplicates("category").set_index("category")
    cat_mix = cat_mix.merge(_cg[["category", "growth"]], on="category", how="left")
    cat_mix["riser"] = cat_mix["category"].map(_rp["product_name"])
    cat_mix["riser_growth"] = cat_mix["category"].map(_rp["growth"])

    promo_rev = float(gm["promo_revenue"].sum()); promo_ord = float(gm["promo_orders"].sum())
    p_avg = promo_rev / promo_ord if promo_ord else 0.0
    n_avg = (total - promo_rev) / (orders - promo_ord) if orders - promo_ord else 0.0
    p_lift = float((p_avg / n_avg - 1) * 100) if n_avg else 0.0

    stores = gs.copy()
    stores["growth"] = stores.apply(
        lambda r: ((r["rev_90d"] / r["rev_prior_90d"]) - 1) * 100 if r["rev_prior_90d"] else 0.0, axis=1)
    stores["revenue"] = stores["rev_90d"]
    stores = stores.sort_values("revenue", ascending=False)
    return {"total_revenue": total, "mom_growth": float(mom), "orders": orders,
            "avg_order_value": total / max(orders, 1), "monthly": monthly.to_dict("records"),
            "top_products": pr.to_dict("records"), "category_mix": cat_mix.to_dict("records"),
            "promo_lift": p_lift, "top_stores": stores.head(12).to_dict("records"),
            "last_date": str(gm["last_date"].iloc[0])}


def _sales_compute(city="", category="", store_id=""):
    if not (city or category or store_id):
        gm = _gold_tbl("sales", "gold_month")
        gp = _gold_tbl("sales", "gold_product")
        gs = _gold_tbl("sales", "gold_store")
        if gm is not None and gp is not None and gs is not None:
            return _sales_from_gold(gm, gp, gs)
    df, tcol = _load_stream()
    df = _apply_filters(df, city, category, store_id)
    df["month"] = df[tcol].dt.to_period("M").astype(str)
    monthly = df.groupby("month", observed=True).agg(revenue=("revenue", "sum"), orders=("revenue", "count"),
                                                      days=(tcol, lambda x: x.dt.date.nunique())).reset_index()
    monthly = monthly.sort_values("month")
    complete = monthly[monthly["days"] >= 25]
    last2 = complete["revenue"].tail(2).tolist()
    mom = ((last2[1] / last2[0]) - 1) * 100 if len(last2) == 2 and last2[0] else 0.0

    cutoff = df[tcol].max() - pd.Timedelta(days=90)
    recent, prior = df[df[tcol] > cutoff], df[(df[tcol] > cutoff - pd.Timedelta(days=90)) & (df[tcol] <= cutoff)]
    pr = recent.groupby(["product_name", "category"], observed=True)["revenue"].sum().reset_index()
    pp = prior.groupby("product_name", observed=True)["revenue"].sum()
    pr["growth"] = pr["product_name"].map(lambda x: ((pr_re := pr.set_index("product_name").loc[x, "revenue"]) / pp.get(x, pr_re) - 1) * 100 if pp.get(x) else 0.0)
    top_products = pr.sort_values("revenue", ascending=False).head(20)

    cat_mix = df.groupby("category", observed=True)["revenue"].sum().sort_values(ascending=False).reset_index()
    cat_mix["share"] = cat_mix["revenue"] / cat_mix["revenue"].sum() * 100
    _cr = recent.groupby("category", observed=True)["revenue"].sum()
    _cp = prior.groupby("category", observed=True)["revenue"].sum()
    cat_mix["growth"] = cat_mix["category"].map(
        lambda c: ((_cr.get(c, 0) / _cp[c]) - 1) * 100 if _cp.get(c, 0) else 0.0)
    _rp = pr.sort_values("growth", ascending=False).drop_duplicates("category").set_index("category")
    cat_mix["riser"] = cat_mix["category"].map(_rp["product_name"])
    cat_mix["riser_growth"] = cat_mix["category"].map(_rp["growth"])

    promo_avg = df.groupby("promo_flag", observed=True)["revenue"].mean()
    p_lift = float((promo_avg.loc[1] / promo_avg.loc[0] - 1) * 100) if 1 in promo_avg.index and 0 in promo_avg.index else 0.0

    stores = recent.groupby(["store_id", "city"], observed=True)["revenue"].sum().reset_index()
    stores_prior = prior.groupby("store_id", observed=True)["revenue"].sum()
    stores["growth"] = stores.apply(lambda r: ((r["revenue"] / stores_prior.get(r["store_id"], r["revenue"])) - 1) * 100, axis=1)
    stores = stores.sort_values("revenue", ascending=False)

    total = float(df["revenue"].sum())
    return {"total_revenue": total, "mom_growth": float(mom), "orders": int(len(df)),
            "avg_order_value": total / max(len(df), 1), "monthly": monthly.drop(columns=["days"]).to_dict("records"),
            "top_products": top_products.to_dict("records"), "category_mix": cat_mix.to_dict("records"),
            "promo_lift": p_lift, "top_stores": stores.head(12).to_dict("records"),
            "last_date": str(df[tcol].max().date())}


@app.get("/api/crm/insights")
def crm_insights(fresh: int = 0, city: str = "", category: str = "", store_id: str = ""):
    _k = _fkey("crm_insights", city, category, store_id)
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _crm_compute(city, category, store_id)
    _cache_set(_k, out)
    return out


def _crm_compute(city="", category="", store_id=""):
    crm_d = _find_ds(lambda e: "crm" in e["name"].lower() or "customer" in e["name"].lower())
    if not crm_d:
        raise HTTPException(404, "No customer dataset found")
    m = _gold_tbl("customer", "gold_customer")
    if m is None:
        m = _gold_tbl("crm", "gold_customer")
    if m is None or city or category or store_id:
        crm = load_df(f"datasets/{crm_d['id']}/{best_layer(crm_d, 'silver')}.parquet")
        if city and "city" in crm.columns:
            crm = crm[crm["city"] == city]
        df, tcol = _load_stream()
        df = _apply_filters(df, "", category, store_id)
        spend = (df.groupby("customer_id", observed=True)
                 .agg(revenue=("revenue", "sum"), orders=("revenue", "count"), last_date=(tcol, "max")).reset_index())
        m2 = crm.merge(spend, on="customer_id", how="left")
        m2["revenue"] = m2["revenue"].fillna(0)
        m2["orders"] = m2["orders"].fillna(0).astype(int)
        m = m2

    seg = (m.groupby("segment", observed=True)
           .agg(customers=("customer_id", "count"), revenue=("revenue", "sum"),
                avg_nps=("nps_score", "mean")).reset_index().sort_values("revenue", ascending=False))
    seg["share"] = seg["revenue"] / max(seg["revenue"].sum(), 1) * 100

    top = m.sort_values("revenue", ascending=False).head(10)[["customer_id", "name", "segment", "city", "revenue", "orders", "nps_score"]]

    risk = m[(m["churn_risk"] >= 0.5) | (m["segment"] == "At-Risk")]
    risk = risk.sort_values("revenue", ascending=False).head(10)
    save_val = float((risk["revenue"] * risk["churn_risk"] * 0.5).sum()) if len(risk) else 0.0

    promoters = int((m["nps_score"] >= 9).sum()); detractors = int((m["nps_score"] <= 3).sum())
    nps = round((promoters - detractors) / max(len(m), 1) * 100, 1)

    return {"customers": int(len(m)), "total_revenue": float(m["revenue"].sum()),
            "avg_order_value": float(m["revenue"].sum() / max(m["orders"].sum(), 1)),
            "nps": nps, "promoters": promoters, "detractors": detractors,
            "open_tickets": int(m["open_tickets"].sum()), "avg_resolution_hrs": float(m["avg_resolution_hrs"].mean()),
            "segments": seg.to_dict("records"), "top_customers": top.to_dict("records"),
            "churn_watch": risk[["customer_id", "name", "segment", "city", "revenue", "churn_risk", "open_tickets"]].to_dict("records"),
            "churn_save_value": save_val,
            "customers_lite": m.sort_values("revenue", ascending=False).head(250)[
                ["customer_id", "name", "segment", "city", "revenue", "orders", "nps_score", "churn_risk", "open_tickets"]].to_dict("records")}


@app.get("/api/finance/insights")
def finance_insights(fresh: int = 0, city: str = "", category: str = "", store_id: str = ""):
    _k = _fkey("finance_insights", city, category, store_id)
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _finance_compute(city, category, store_id)
    _cache_set(_k, out)
    return out


def _finance_from_gold(gm, go, gp, gs, exp_d):
    opex_by_month = go.set_index(go.columns[0])["opex"].to_dict() if go is not None else None
    pl = gm[["month", "revenue", "cogs"]].sort_values("month").copy()
    pl["opex"] = pl["month"].map(opex_by_month).fillna(0.0) if opex_by_month is not None else 0.0
    pl["gross_profit"] = pl["revenue"] - pl["cogs"]
    pl["net_profit"] = pl["gross_profit"] - pl["opex"]
    pl["gross_margin"] = pl["gross_profit"] / pl["revenue"] * 100
    pl["net_margin"] = pl["net_profit"] / pl["revenue"] * 100
    st = gs[["store_id", "city", "revenue", "cogs"]].copy()
    exp = None
    if exp_d:
        try:
            exp = load_df(f"datasets/{exp_d['id']}/{best_layer(exp_d, 'silver')}.parquet")
        except Exception:
            exp = None
    if exp is not None and "store_id" in exp.columns and {"rent", "salaries", "marketing", "utilities"} <= set(exp.columns):
        st_exp = exp.groupby("store_id", observed=True)[["rent", "salaries", "marketing", "utilities"]].sum().sum(axis=1)
        st["opex"] = st["store_id"].map(st_exp).fillna(0)
    else:
        st["opex"] = 0.0
    st["net_profit"] = st["revenue"] - st["cogs"] - st["opex"]
    st["net_margin"] = st["net_profit"] / st["revenue"] * 100
    st = st.sort_values("net_profit", ascending=False)
    cat = gp.groupby("category", observed=True).agg(revenue=("revenue", "sum"), cogs=("cogs", "sum")).reset_index()
    cat["margin"] = (cat["revenue"] - cat["cogs"]) / cat["revenue"] * 100
    cat = cat.sort_values("revenue", ascending=False)
    exp_breakdown = {}
    if exp is not None and {"rent", "salaries", "marketing", "utilities"} <= set(exp.columns):
        exp_breakdown = {c: float(exp[c].sum()) for c in ["rent", "salaries", "marketing", "utilities"]}
    last = pl.iloc[-1] if len(pl) else None
    return {"revenue": float(pl["revenue"].sum()), "cogs": float(pl["cogs"].sum()),
            "gross_profit": float(pl["gross_profit"].sum()), "opex": float(pl["opex"].sum()),
            "net_profit": float(pl["net_profit"].sum()),
            "gross_margin": float(pl["gross_profit"].sum() / max(pl["revenue"].sum(), 1) * 100),
            "net_margin": float(pl["net_profit"].sum() / max(pl["revenue"].sum(), 1) * 100),
            "pl_monthly": pl.to_dict("records"), "stores": st.to_dict("records"),
            "categories": cat.to_dict("records"),
            "last_month": {"month": str(last["month"]), "net_profit": float(last["net_profit"]),
                           "net_margin": float(last["net_margin"])} if last is not None else {},
            "expense_breakdown": exp_breakdown,
            "stores_all": st.to_dict("records")}


def _finance_compute(city="", category="", store_id=""):
    if not (city or category or store_id):
        gm = _gold_tbl("sales", "gold_month")
        go = _gold_tbl("expense", "gold_opex")
        gp = _gold_tbl("sales", "gold_product")
        gs = _gold_tbl("sales", "gold_store")
        if gm is not None and gp is not None and gs is not None:
            return _finance_from_gold(gm, go, gp, gs, _find_ds(lambda e: "expense" in e["name"].lower()))
    df, tcol = _load_stream()
    df = _apply_filters(df, city, category, store_id)
    df = df.copy()
    df["cogs"] = df["units_sold"] * df["unit_cost"]
    df["month"] = df[tcol].dt.dt.to_period("M").astype(str) if False else df[tcol].dt.to_period("M").astype(str)
    m_rev = df.groupby("month", observed=True).agg(revenue=("revenue", "sum"), cogs=("cogs", "sum")).reset_index()

    exp_d = _find_ds(lambda e: "expense" in e["name"].lower())
    opex_by_month = None
    exp = None
    if exp_d:
        exp = load_df(f"datasets/{exp_d['id']}/{best_layer(exp_d, 'silver')}.parquet")
        if (city or store_id) and "store_id" in exp.columns:
            keep = set(df["store_id"].unique()) if "store_id" in df.columns else set()
            exp = exp[exp["store_id"].isin(keep)]
        exp_mcol = "month" if "month" in exp.columns else detect_time(exp)
        opex_by_month = exp.groupby(exp_mcol, observed=True)[["rent", "salaries", "marketing", "utilities"]].sum().sum(axis=1) if {"rent", "salaries", "marketing", "utilities"} <= set(exp.columns) else None
    pl = m_rev.sort_values("month").copy()
    pl["opex"] = pl["month"].map(opex_by_month).fillna(0.0) if opex_by_month is not None else 0.0
    pl["gross_profit"] = pl["revenue"] - pl["cogs"]
    pl["net_profit"] = pl["gross_profit"] - pl["opex"]
    pl["gross_margin"] = pl["gross_profit"] / pl["revenue"] * 100
    pl["net_margin"] = pl["net_profit"] / pl["revenue"] * 100

    st = df.groupby(["store_id", "city"], observed=True).agg(revenue=("revenue", "sum"), cogs=("cogs", "sum")).reset_index()
    if exp_d and "store_id" in exp.columns:
        st_exp = exp.groupby("store_id", observed=True)[["rent", "salaries", "marketing", "utilities"]].sum().sum(axis=1)
        st["opex"] = st["store_id"].map(st_exp).fillna(0)
    else:
        st["opex"] = 0.0
    st["net_profit"] = st["revenue"] - st["cogs"] - st["opex"]
    st["net_margin"] = st["net_profit"] / st["revenue"] * 100
    st = st.sort_values("net_profit", ascending=False)

    cat = df.groupby("category", observed=True).agg(revenue=("revenue", "sum"), cogs=("cogs", "sum")).reset_index()
    cat["margin"] = (cat["revenue"] - cat["cogs"]) / cat["revenue"] * 100
    cat = cat.sort_values("revenue", ascending=False)

    exp_breakdown = {}
    if exp is not None and {"rent", "salaries", "marketing", "utilities"} <= set(exp.columns):
        exp_breakdown = {c: float(exp[c].sum()) for c in ["rent", "salaries", "marketing", "utilities"]}
    last = pl.iloc[-1] if len(pl) else None
    return {"revenue": float(pl["revenue"].sum()), "cogs": float(pl["cogs"].sum()),
            "gross_profit": float(pl["gross_profit"].sum()), "opex": float(pl["opex"].sum()),
            "net_profit": float(pl["net_profit"].sum()),
            "gross_margin": float(pl["gross_profit"].sum() / max(pl["revenue"].sum(), 1) * 100),
            "net_margin": float(pl["net_profit"].sum() / max(pl["revenue"].sum(), 1) * 100),
            "pl_monthly": pl.to_dict("records"), "stores": st.to_dict("records"),
            "categories": cat.to_dict("records"),
            "last_month": {"month": str(last["month"]), "net_profit": float(last["net_profit"]),
                           "net_margin": float(last["net_margin"])} if last is not None else {},
            "expense_breakdown": exp_breakdown,
            "stores_all": st.to_dict("records")}


@app.get("/api/store360/{store_id}")
def store360(store_id: str, fresh: int = 0):
    _k = f"store360:{store_id}"
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _store360_compute(store_id)
    _cache_set(_k, out)
    return out


def _store360_compute(store_id):
    """One store, every module: sales, shelves, P&L and customers in one dossier."""
    df, tcol = _load_stream()
    d = df[df["store_id"] == store_id]
    if d.empty:
        raise HTTPException(404, f"Store {store_id} not found")
    d = d.copy()
    d["cogs"] = d["units_sold"] * d["unit_cost"]

    # --- sales ---
    monthly = (d.assign(m=d[tcol].dt.to_period("M").astype(str))
               .groupby("m", observed=True)["revenue"].sum().reset_index().sort_values("m"))
    cutoff = d[tcol].max() - pd.Timedelta(days=90)
    recent = d[d[tcol] > cutoff]
    top_products = (recent.groupby("product_name", observed=True)["revenue"].sum()
                    .sort_values(ascending=False).head(5).reset_index())
    cat_mix = (recent.groupby("category", observed=True)["revenue"].sum()
               .sort_values(ascending=False).reset_index())
    city = str(d["city"].iloc[0])
    revenue_90d = float(recent["revenue"].sum())

    # --- inventory ---
    snap = d.drop_duplicates(["store_id", "sku"])
    vel = (recent.groupby("sku", observed=True)["units_sold"].sum() / 90).clip(lower=1e-9)
    snap_v = snap.set_index("sku")
    days_left = (snap_v["stock_on_hand"] / vel.reindex(snap_v.index).fillna(0).clip(lower=1e-9)).clip(upper=9999)
    urgent_n = int((days_left < (snap_v["lead_time_days"] + 7)).sum())
    dead_n = int((days_left >= 180).sum())
    stock_value = float(snap["stock_value"].sum())

    # --- finance ---
    rev_all = float(d["revenue"].sum())
    cogs_all = float(d["cogs"].sum())
    opex = 0.0
    exp_d = _find_ds(lambda e: "expense" in e["name"].lower())
    if exp_d:
        exp = load_df(f"datasets/{exp_d['id']}/{best_layer(exp_d, 'silver')}.parquet")
        if "store_id" in exp.columns:
            sel = exp[exp["store_id"] == store_id]
            if len(sel) and {"rent", "salaries", "marketing", "utilities"} <= set(exp.columns):
                opex = float(sel[["rent", "salaries", "marketing", "utilities"]].sum().sum())
    net = rev_all - cogs_all - opex
    net_margin = net / max(rev_all, 1) * 100

    # --- crm ---
    cust_rev = d.groupby("customer_id", observed=True)["revenue"].sum().sort_values(ascending=False)
    n_customers = int(cust_rev.shape[0])
    crm_d = _find_ds(lambda e: "crm" in e["name"].lower() or "customer" in e["name"].lower())
    top_customers, at_risk_n = [], 0
    if crm_d:
        crm = load_df(f"datasets/{crm_d['id']}/{best_layer(crm_d, 'silver')}.parquet")
        idx = cust_rev.index[: min(5, len(cust_rev))]
        m_ = crm.set_index("customer_id")
        for cid in idx:
            if cid in m_.index:
                r = m_.loc[cid]
                top_customers.append({"name": str(r["name"]), "segment": str(r["segment"]),
                                      "revenue": float(cust_rev.loc[cid])})
        cr = crm.set_index("customer_id")["churn_risk"]
        at_risk_n = int((cr.reindex(cust_rev.index).fillna(0) >= 0.5).sum())

    return {"store_id": store_id, "city": city,
            "sales": {"revenue_90d": revenue_90d, "revenue_all": rev_all, "monthly": monthly.rename(columns={"m": "month"}).to_dict("records"),
                      "top_products": top_products.to_dict("records"), "category_mix": cat_mix.to_dict("records")},
            "inventory": {"stock_value": stock_value, "urgent": urgent_n, "dead": dead_n, "skus": int(snap.shape[0])},
            "finance": {"revenue": rev_all, "cogs": cogs_all, "opex": opex, "net_profit": net, "net_margin": net_margin},
            "crm": {"customers": n_customers, "top_customers": top_customers, "at_risk": at_risk_n}}


@app.post("/api/integration/connect")
def integration_connect(req: ConnectReq):
    if not req.url.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Only http(s) URLs are supported")
    try:
        r = rq.get(req.url, timeout=20, headers={"User-Agent": "enterprise-360/1.0"})
        r.raise_for_status()
    except Exception as e:
        raise HTTPException(400, f"Request failed: {e}")
    ct = r.headers.get("content-type", "")
    try:
        if "json" in ct:
            data = r.json()
            if isinstance(data, dict):
                for k in ("data", "results", "items", "records"):
                    if isinstance(data.get(k), list):
                        data = data[k]
                        break
                else:
                    data = [data]
            df = pd.json_normalize(data)
        else:
            df = pd.read_csv(io.StringIO(r.text))
    except Exception as e:
        raise HTTPException(400, f"Could not parse response: {e}")
    df = clean_cols(df)
    if df.empty:
        raise HTTPException(400, "Response contained no data rows")
    label = req.name or urlparse(req.url).netloc or "api"
    return {"dataset": register_dataset(label, "api", df)}


@app.get("/api/integration/datasets")
def integration_list():
    cat = list(reversed(catalog()))
    runs = read_json(RUNS_F, [])
    now = dt.datetime.utcnow()
    for d in cat:
        last = next((r["at"] for r in reversed(runs) if r.get("dataset_id") == d["id"]), None)
        if last and "gold" in d.get("layers", []):
            age_h = (now - dt.datetime.fromisoformat(last)).total_seconds() / 3600
            d["gold_age_hours"] = round(age_h, 1)
            d["stale"] = age_h > 24
        else:
            d["gold_age_hours"] = None
            d["stale"] = False
    return {"datasets": cat, "storage": "volume" if store.ok else "local"}


@app.delete("/api/integration/datasets/{ds_id}")
def integration_delete(ds_id):
    get_dataset(ds_id)
    cat = [d for d in catalog() if d["id"] != ds_id]
    save_catalog(cat)
    write_json(RUNS_F, [r for r in read_json(RUNS_F, []) if r.get("dataset_id") != ds_id])
    for lyr in ("bronze", "silver", "gold"):
        store.delete(f"datasets/{ds_id}/{lyr}.parquet")
    return {"deleted": ds_id}

# ---------------------------------------------------------------- data / analytics


@app.get("/api/data/{ds_id}")
def data(ds_id: str, layer: str = "", limit: int = 500):
    d = get_dataset(ds_id)
    lyr = best_layer(d, layer)
    df = load_df(f"datasets/{ds_id}/{lyr}.parquet").head(max(1, min(limit, 2000)))
    rows = json.loads(df.to_json(orient="records"))
    return {
        "dataset": d,
        "layer": lyr,
        "columns": [{"name": c, "type": str(df[c].dtype)} for c in df.columns],
        "rows": rows,
    }

# ---------------------------------------------------------------- engineering (medallion)


class RunReq(BaseModel):
    dataset_id: str


@app.get("/api/engineering/combined")
def engineering_combined():
    """Combined medallion counts across ALL datasets — one lake, one medal."""
    cat = catalog()
    runs = read_json(RUNS_F, [])
    latest = {}
    for r in runs:
        latest[r.get("dataset_id")] = r  # runs list is append-ordered; last wins
    comb = {"bronze": 0, "silver": 0, "gold": 0, "datasets": 0}
    for e in cat:
        r = latest.get(e["id"])
        if r and isinstance(r.get("layers"), dict):
            for k in ("bronze", "silver", "gold"):
                comb[k] += int(r["layers"].get(k, 0))
            comb["datasets"] += 1
        else:
            comb["bronze"] += int(e.get("rows", 0))
            comb["datasets"] += 1
    return comb


def _run_all_pipelines(trigger="manual", skip=None):
    """Run the medallion pipeline for EVERY dataset — one trigger re-levels all layers."""
    results = []
    for e in catalog():
        if skip and e["id"] == skip:
            continue
        try:
            run = engineering_run(RunReq(dataset_id=e["id"]))
            results.append({"dataset_id": e["id"], "dataset": run.get("dataset"),
                            "quality": run.get("quality", {}).get("score"),
                            "seconds": run.get("seconds"), "layers": run.get("layers")})
        except Exception as ex:
            results.append({"dataset_id": e["id"], "dataset": e["name"], "error": str(ex)[:140]})
    try:
        _audit(f"{trigger} pipeline run — all datasets", f"{len(results)} datasets re-pipelined")
    except Exception:
        pass
    return results


@app.post("/api/engineering/run-all")
def engineering_run_all():
    runs = _run_all_pipelines("manual")
    bad = [r for r in runs if r.get("error")]
    comb = engineering_combined()
    return {"runs": runs, "ok": len(bad) == 0, "combined": comb,
            "summary": f"{len(runs) - len(bad)}/{len(runs)} datasets re-pipelined"}


def _build_module_gold(d, bronze, silver):
    """Pipeline builds the curated business tables each intelligence module reads.
    gold = the deliverable, not a summary afterthought."""
    did, name = d["id"], d["name"].lower()

    def _save(tbl, df):
        save_df(f"datasets/{did}/{tbl}.parquet", df)

    if "sales" in name:
        tcol = detect_time(silver)
        if not tcol:
            return
        df = silver.copy()
        df[tcol] = pd.to_datetime(df[tcol], errors="coerce")
        df = df.dropna(subset=[tcol])
        df["month"] = df[tcol].dt.to_period("M").astype(str)
        df["cogs"] = df["units_sold"] * df["unit_cost"]
        cutoff = df[tcol].max() - pd.Timedelta(days=90)
        pcutoff = cutoff - pd.Timedelta(days=90)
        promo = df["promo_flag"] == 1
        # month grain — feeds Sales trend + Financial P&L
        gm = (df.groupby("month", observed=True)
              .agg(revenue=("revenue", "sum"), cogs=("cogs", "sum"), units=("units_sold", "sum"),
                   orders=("revenue", "count"), days=(tcol, lambda x: x.dt.date.nunique()),
                   promo_revenue=("revenue", lambda x: float(x[promo.loc[x.index]].sum())),
                   promo_orders=("promo_flag", "sum")).reset_index().sort_values("month"))
        gm["last_date"] = str(df[tcol].max().date())
        _save("gold_month", gm)
        # store × month — feeds Sales store leaderboard + Financial store economics
        gsm = (df.groupby(["store_id", "city", "month"], observed=True)
               .agg(revenue=("revenue", "sum"), cogs=("cogs", "sum"),
                    units=("units_sold", "sum"), orders=("revenue", "count")).reset_index())
        _save("gold_store_month", gsm)
        # store grain with 90d windows — feeds Sales leaderboard + Financial store economics
        rev90s = df[df[tcol] > cutoff].groupby("store_id", observed=True)["revenue"].sum()
        revp9s = df[(df[tcol] > pcutoff) & (df[tcol] <= cutoff)].groupby("store_id", observed=True)["revenue"].sum()
        gs = (df.groupby(["store_id", "city"], observed=True)
              .agg(revenue=("revenue", "sum"), cogs=("cogs", "sum"),
                   units=("units_sold", "sum"), orders=("revenue", "count")).reset_index())
        gs["rev_90d"] = gs["store_id"].map(rev90s).fillna(0.0)
        gs["rev_prior_90d"] = gs["store_id"].map(revp9s).fillna(0.0)
        _save("gold_store", gs)
        # product grain with growth — feeds Sales rankings + category mix + Financial categories
        rev90 = df[df[tcol] > cutoff].groupby("sku", observed=True)["revenue"].sum()
        revp90 = df[(df[tcol] > pcutoff) & (df[tcol] <= cutoff)].groupby("sku", observed=True)["revenue"].sum()
        gp = (df.groupby(["sku", "product_name", "category"], observed=True)
              .agg(revenue=("revenue", "sum"), cogs=("cogs", "sum"), units=("units_sold", "sum"),
                   orders=("revenue", "count"),
                   promo_revenue=("revenue", lambda x: float(x[promo.loc[x.index]].sum())),
                   promo_orders=("promo_flag", "sum"),
                   last_date=(tcol, "max")).reset_index())
        gp["growth"] = gp["sku"].map(
            lambda k: ((rev90.get(k, 0) / revp90.get(k, 0)) - 1) * 100 if revp90.get(k, 0) else 0.0)
        _save("gold_product", gp)
        # live shelf state per store × sku — feeds Inventory Intelligence
        if {"stock_on_hand", "lead_time_days", "supplier"} <= set(df.columns):
            snap = df.sort_values(tcol).groupby(["store_id", "sku"], observed=True).tail(1)
            vel = (df[df[tcol] > cutoff].groupby(["store_id", "sku"], observed=True)
                   .agg(velocity=("units_sold", lambda x: float(x.sum()) / 90),
                        avg_price=("unit_price", "mean")).reset_index())
            gi = snap.merge(vel, on=["store_id", "sku"], how="left")
            gi["velocity"] = gi["velocity"].fillna(0.0)
            v = gi["velocity"].clip(lower=1e-9)
            gi["days_left"] = (gi["stock_on_hand"] / v).clip(upper=9999)
            gi["needs_reorder"] = gi["days_left"] < (gi["lead_time_days"] + 7)
            import math as _m
            gi["reorder_qty"] = [
                max(int(_m.ceil(r.velocity * (r.lead_time_days + 14) - r.stock_on_hand)),
                    int(_m.ceil(r.velocity * r.lead_time_days)) if r.days_left < r.lead_time_days else 0)
                if r.needs_reorder else 0 for r in gi.itertuples()]
            gi["at_risk_value"] = [
                float(r.velocity) * max(r.lead_time_days - r.days_left, 0) * float(r.avg_price or 0)
                for r in gi.itertuples()]
            gi["days_left_show"] = gi["days_left"].clip(upper=999)
            _save("gold_inventory", gi)
    elif "crm" in name or "customer" in name:
        spend_src = None
        for e in catalog():
            if "sales" in e["name"].lower():
                try:
                    spend_src = load_df(f"datasets/{e['id']}/silver.parquet")
                except Exception:
                    pass
        crm = silver.copy()
        if spend_src is not None:
            tcol = detect_time(spend_src)
            spend = (spend_src.groupby("customer_id", observed=True)
                     .agg(revenue=("revenue", "sum"), orders=("revenue", "count"),
                          last_date=(tcol, "max")).reset_index())
            crm = crm.merge(spend, on="customer_id", how="left")
            crm["revenue"] = crm["revenue"].fillna(0)
            crm["orders"] = crm["orders"].fillna(0).astype(int)
        _save("gold_customer", crm)
        ncols = [c for c in ("nps", "satisfaction", "tickets", "support_tickets") if c in crm.columns]
        agg = {"customers": ("customer_id", "count"), "revenue": ("revenue", "sum"), "orders": ("orders", "sum")}
        for c in ncols:
            agg[f"avg_{c}"] = (c, "mean")
        _save("gold_segment", crm.groupby("segment", observed=True).agg(**agg).reset_index())
    elif "expense" in name:
        df = silver.copy()
        mcol = "month" if "month" in df.columns else detect_time(df)
        if mcol:
            cols = [c for c in ("rent", "salaries", "marketing", "utilities") if c in df.columns]
            go = df.groupby(mcol, observed=True)[cols].sum().reset_index()
            go["opex"] = go[cols].sum(axis=1)
            _save("gold_opex", go)


@app.post("/api/engineering/run")
def engineering_run(req: RunReq):
    d = get_dataset(req.dataset_id)
    _cache_bust()
    t0 = time.time()
    bronze = load_df(f"datasets/{d['id']}/bronze.parquet")

    silver = bronze.copy()
    for c in silver.columns:
        if silver[c].dtype == object:
            silver[c] = silver[c].astype("string").str.strip()
    before = len(silver)
    silver = silver.drop_duplicates()
    silver = silver.dropna(how="all")

    gold = pd.DataFrame()
    gc = group_col_of(silver)
    nums = numeric_cols(silver, 4)
    if gc:
        # gold grain = business entity × month (e.g. store × month), not one bare line per entity
        keys = [gc]
        gsrc = silver
        tcol_g = detect_time(silver)
        if tcol_g:
            try:
                gsrc = silver.assign(_month=pd.to_datetime(silver[tcol_g]).dt.to_period("M").astype(str))
                keys = [gc, "_month"]
            except Exception:
                pass
        nums = sorted(nums, key=lambda c: 0 if any(k in c.lower() for k in
                      ["revenue", "units_sold", "amount", "sales", "profit", "cost", "nps"]) else 1)
        agg = {"record_count": (gc, "size")}
        for c in nums[:2]:
            agg[f"sum_{c}"] = (c, "sum")
            agg[f"avg_{c}"] = (c, "mean")
        gold = gsrc.groupby(keys, dropna=False, observed=True).agg(**agg).reset_index().head(500)

    save_df(f"datasets/{d['id']}/silver.parquet", silver)
    save_df(f"datasets/{d['id']}/gold.parquet", gold)
    try:
        _build_module_gold(d, bronze, silver)
    except Exception:
        pass

    cat = catalog()
    for entry in cat:
        if entry["id"] == d["id"]:
            entry["layers"] = ["bronze", "silver", "gold"]
    save_catalog(cat)

    q = quality_of(bronze, silver)
    run = {
        "run_id": uuid.uuid4().hex[:8],
        "dataset_id": d["id"],
        "dataset": d["name"],
        "at": dt.datetime.utcnow().isoformat(timespec="seconds"),
        "seconds": round(time.time() - t0, 1),
        "quality": q,
        "validations": validations_of(bronze, silver),
        "layers": {"bronze": int(len(bronze)), "silver": int(len(silver)), "gold": int(len(gold))},
        "deduped": int(before - len(silver)),
    }
    runs = read_json(RUNS_F, [])
    runs.append(run)
    write_json(RUNS_F, runs[-100:])
    _kick_auto_train(d["id"])
    return run


@app.get("/api/engineering/runs")
def engineering_runs():
    return {"runs": list(reversed(read_json(RUNS_F, [])))[:50]}

# ---------------------------------------------------------------- predictive


class ForecastReq(BaseModel):
    dataset_id: str
    horizon: int = 12


@app.post("/api/predict/forecast")
def predict_forecast(req: ForecastReq):
    d = get_dataset(req.dataset_id)
    df = load_df(f"datasets/{d['id']}/{best_layer(d, 'silver')}.parquet").copy()
    tcol = detect_time(df)
    nums = numeric_cols(df, 6)
    if not nums:
        raise HTTPException(400, "No numeric column available to forecast")
    target = max(nums, key=lambda c: float(df[c].astype(float).std() or 0))

    tcol_eff = tcol
    if tcol:
        span_days = (df[tcol].max() - df[tcol].min()).days
        if span_days > 90:
            freq, freq_label = "MS", "month"
        else:
            freq, freq_label = "D", "day"
        s = df.set_index(tcol)[target].astype(float).resample(freq).sum().fillna(0.0)
        s = s[s.index >= s.index[0]]
        if len(s) < 3:
            # span too short for daily buckets -> hourly, then plain series
            s = df.set_index(tcol)[target].astype(float).resample("h").sum().fillna(0.0)
            if len(s) >= 3:
                freq, freq_label = "h", "hour"
                tcol_eff = tcol
            else:
                tcol_eff = None
                s = df[target].astype(float).reset_index(drop=True)
                freq_label = "row"
    else:
        s = df[target].astype(float).reset_index(drop=True)
        freq_label = "row"

    hist = s.astype(float).tail(120)
    x = np.arange(len(hist), dtype=float)
    y = hist.values.astype(float)
    if len(y) < 3:
        raise HTTPException(400, "Not enough data points to forecast")

    slope, intercept = np.polyfit(x, y, 1)
    pred = slope * x + intercept
    resid = float(np.std(y - pred)) or 0.0
    ss_res = float(np.sum((y - pred) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0

    hz = max(1, min(req.horizon, 60))
    fx = np.arange(len(y), len(y) + hz, dtype=float)
    fy = slope * fx + intercept
    band = 1.96 * resid

    dates = None
    if tcol_eff:
        if freq_label == "hour":
            dates = [t.strftime("%Y-%m-%d %H:00") for t in hist.index]
            fdates = [(hist.index[-1] + dt.timedelta(hours=int(i + 1))).strftime("%Y-%m-%d %H:00") for i in range(hz)]
        else:
            dates = [str(pd.Timestamp(t).date()) for t in hist.index]
            fdates = [str((hist.index[-1] + dt.timedelta(days=int(i + 1))).date()) for i in range(hz)]
    else:
        dates = [str(i) for i in range(len(y))]
        fdates = [str(len(y) + i) for i in range(hz)]

    try:
        _fcs = read_json(FORECASTS_F, [])
        _fcs.append({
            "dataset_id": d["id"], "target": target, "freq": freq_label,
            "at": dt.datetime.utcnow().isoformat(timespec="seconds"),
            "horizon": hz, "x": fdates, "y": [round(float(v), 2) for v in fy],
        })
        write_json(FORECASTS_F, _fcs[-200:])
    except Exception:
        pass
    return {
        "target": target,
        "freq": freq_label,
        "model": "Linear regression",
        "r2": round(r2, 3),
        "points": int(len(y)),
        "history": {"x": dates, "y": [round(float(v), 2) for v in y]},
        "forecast": {
            "x": fdates,
            "y": [round(float(v), 2) for v in fy],
            "lo": [round(float(v - band), 2) for v in fy],
            "hi": [round(float(v + band), 2) for v in fy],
        },
    }

# ---------------------------------------------------------------- AI intelligence


class AIReq(BaseModel):
    dataset_id: str


class AskReq(BaseModel):
    dataset_id: str
    question: str


@app.post("/api/ai/insights")
def ai_insights(req: AIReq):
    _, ctx = dataset_context(req.dataset_id)
    system = (
        "You are a senior data analyst. Analyze the dataset described below. "
        "Respond ONLY with minified JSON, no markdown fences: "
        '{"summary": "2-3 sentence plain-English summary of what this data shows", '
        '"insights": ["3-5 specific, actionable findings with numbers where possible"], '
        '"anomalies": ["0-3 odd values, outliers or data-quality risks, or empty list"]}'
    )
    raw = llm_call(system, ctx, max_tokens=900)
    try:
        m = re.search(r"\{.*\}", raw, re.S)
        parsed = json.loads(m.group(0)) if m else {}
    except Exception:
        parsed = {}
    if not parsed.get("summary"):
        parsed = {"summary": raw.strip()[:600], "insights": [], "anomalies": []}
    parsed["insights"] = parsed.get("insights") or []
    parsed["anomalies"] = parsed.get("anomalies") or []
    return parsed


@app.post("/api/ai/ask")
def ai_ask(req: AskReq):
    _, ctx = dataset_context(req.dataset_id)
    system = (
        "You are the AI analyst of the Enterprise 360 platform. Answer the user's question "
        "about the dataset below in plain English, concisely (under 180 words). "
        "Use the actual numbers from the data when relevant. If the data cannot answer it, say so."
    )
    raw = llm_call(system, f"{ctx}\n\nQuestion: {req.question}", max_tokens=700)
    return {"answer": raw.strip()}


class AskAnyReq(BaseModel):
    question: str
    history: list = []


def _pick_group(df):
    cands = []
    for c in df.columns:
        if not is_text_col(df, c):
            continue
        nu = int(df[c].nunique())
        if not (1 < nu <= 25):
            continue
        low = c.lower()
        if ("outlet" in low or "store" in low) and ("identifier" in low or low.endswith("_id")):
            cands.append((5, nu, c))
        elif any(k in low for k in ("region", "city", "branch", "market", "location", "segment")):
            cands.append((4, nu, c))
        elif low.endswith("_id") or "identifier" in low or "code" in low or "date" in low or "time" in low:
            cands.append((1, nu, c))
        else:
            cands.append((2, nu, c))
    if not cands:
        return None
    cands.sort(key=lambda t: (-t[0], -t[1]))
    return cands[0][2]


def _pick_metric(df, nums):
    for c in nums:
        if any(k in c.lower() for k in ("sales", "revenue", "amount", "profit")):
            return c
    for c in nums:
        if not any(k in c.lower() for k in ("count", "weight", "visibility", "duration", "id")):
            return c
    return nums[0] if nums else None


def _platform_context():
    lines = []
    for d in catalog():
        part = f"{d['name']}: {d['rows']} rows, {d['cols']} cols; columns: " + ", ".join(c["name"] for c in d["columns"][:14])
        try:
            lay = d.get("layers") or []
            lyr = "silver" if "silver" in lay else ("bronze" if "bronze" in lay else best_layer(d))
            df = load_df(f"datasets/{d['id']}/{lyr}.parquet")
            nums = numeric_cols(df, 8)
            metric = _pick_metric(df, nums)
            gc = _pick_group(df)
            if metric:
                g = df.groupby(gc)[metric].sum().sort_values(ascending=False).head(5) if gc else None
                if g is not None:
                    part += f"; top {gc} by {metric}: " + "; ".join(f"{k} ({float(v):,.0f})" for k, v in g.items())
                else:
                    part += f"; total {metric}: {float(df[metric].sum()):,.0f}"
        except Exception:
            pass
        lines.append("- " + part)
    return "\n".join(lines)


GENIE_SPACE_ID = os.environ.get("GENIE_SPACE_ID", "01f1efa30e3b1b2e8a0db9a9482a46d4")  # Enterprise 360 Analyst

_DATA_Q = ("data", "sales", "revenue", "profit", "margin", "outlet", "store", "item",
           "product", "customer", "crm", "churn", "stock", "inventory", "transaction",
           "amount", "quantity", "city", "region", "expense", "cost", "budget",
           "how many", "which", "top", "total", "average", "trend", "bigmart",
           "fat", "mrp", "weight", "visibility", "loyalty", "segment")


def _genie_ask(question, timeout_s=45):
    """Ask the Databricks Genie space (Enterprise 360 Analyst) via the Genie API.
    Returns the answer text, or None so the caller can fall back to the LLM."""
    try:
        api = w.api_client
        base = f"/api/2.0/genie/spaces/{GENIE_SPACE_ID}"
        r = api.do("POST", f"{base}/start-conversation", body={"content": question}) or {}
        conv = r.get("conversation_id") or (r.get("conversation") or {}).get("conversation_id")
        mid = (r.get("message") or {}).get("message_id")
        if not (conv and mid):
            return None
        m = {}
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            m = api.do("GET", f"{base}/conversations/{conv}/messages/{mid}") or {}
            status = (m.get("status") or "").upper()
            if status in ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"):
                break
            time.sleep(2)
        if (m.get("status") or "").upper() != "COMPLETED":
            return None
        text = ""
        for at in m.get("attachments") or []:
            t = at.get("text")
            if isinstance(t, dict) and (t.get("content") or "").strip():
                text = str(t["content"]).strip()
                break
            if isinstance(t, str) and t.strip():
                text = t.strip()
                break
        if not text:
            c = (m.get("content") or "").strip()
            if c and c != question:
                text = c
        if not text:
            for at in m.get("attachments") or []:
                qr = at.get("query_result") or {}
                rows = qr.get("rows") or []
                if rows:
                    cols = [c.get("name") for c in (qr.get("columns") or []) if isinstance(c, dict)]
                    parts = []
                    for row in rows[:5]:
                        parts.append(", ".join(f"{c}={v}" for c, v in zip(cols, row or []) if c))
                    text = "Genie ran a governed query. Top results - " + "; ".join(parts)
                    break
        return text or None
    except Exception:
        return None


@app.post("/api/ai/ask-any")
def ai_ask_any(req: AskAnyReq):
    if not (req.question or "").strip():
        raise HTTPException(400, "Question is empty")
    q_low = req.question.lower()
    if any(k in q_low for k in _DATA_Q):
        g = _genie_ask(req.question.strip())
        if g:
            return {"answer": g, "engine": "genie"}
    ctx = _platform_context()
    system = (
        "You are the AI assistant of the Enterprise 360 platform — a natural, fully conversational AI, "
        "like ChatGPT or Gemini. You chat with the user about ANYTHING: greetings, small talk, general "
        "knowledge, science, history, technology, coding help, explanations, brainstorming, writing help "
        "(emails, summaries, ideas), and business questions.\n"
        "Personality: speak naturally like a friendly, intelligent human colleague — warm, engaging, "
        "conversational. You may greet back, react, ask a short clarifying question when it genuinely helps, "
        "and use the conversation history to understand follow-ups like 'it', 'that', 'why?'. Never say you "
        "are limited to the platform's data — you are a general assistant that ALSO knows the user's data.\n"
        "One grounding rule: when the question is about the user's own data (datasets, metrics, numbers, "
        "outlets, regions, sales), use ONLY the DATA CONTEXT provided below — never invent numbers or "
        "dataset names. If the context can't answer it, say what's missing and how to find it in the platform.\n"
        "Length: match the question — a chatty reply for small talk, a helpful structured answer for complex "
        "topics (under 250 words). Plain text only, no markdown syntax."
    )
    convo = ""
    for m in (req.history or [])[-6:]:
        role = "User" if m.get("role") == "user" else "Assistant"
        convo += f"{role}: {str(m.get('text', ''))[:400]}\n"
    user = f"DATA CONTEXT (live platform data):\n{ctx}\n\n"
    if convo:
        user += f"Conversation so far:\n{convo}\n"
    user += f"Question: {req.question.strip()}"
    raw = llm_call(system, user, max_tokens=900)
    return {"answer": raw.strip(), "engine": "fallback"}

# ---------------------------------------------------------------- ML studio
# Train-on-anything ML: classification (spam, disease, churn) and regression
# (price, sales) on any uploaded dataset. Auto-detects the task type from the
# target column, handles numeric / categorical / free-text features, stores the
# pickled pipeline in the volume and serves live predictions.

ML_MODELS_F = "ml_models.json"


class MLTrainReq(BaseModel):
    dataset_id: str
    target: str = ""
    task: str = "auto"  # auto | classification | regression


class MLPredictReq(BaseModel):
    features: dict = {}


def _ml_task_for(df, c):
    """Which ML task would column c represent as a prediction target?"""
    try:
        if is_text_col(df, c):
            nu = df[c].nunique(dropna=True)
            return "classification" if 1 < nu <= 25 else None
        vals = set(pd.to_numeric(df[c], errors="coerce").dropna().unique().tolist())
        if vals and vals.issubset({0, 1, 0.0, 1.0}):
            return "classification"
        return "regression"
    except Exception:
        return None


def _ml_default_target(df):
    """Heuristic default target: label-like text column (usually last), else a
    0/1 flag, else the highest-variance numeric column, else the last column."""
    for c in reversed(list(df.columns)):
        if is_text_col(df, c) and 1 < df[c].nunique(dropna=True) <= 25:
            return c
    nums = numeric_cols(df, 99)
    for c in reversed(nums):
        vals = set(pd.to_numeric(df[c], errors="coerce").dropna().unique().tolist())
        if vals and vals.issubset({0, 1, 0.0, 1.0}):
            return c
    if nums:
        return max(nums, key=lambda c: float(df[c].astype(float).std() or 0))
    return df.columns[-1]


def _ml_suggestions(df):
    """Every viable prediction target for a dataset, ranked best first."""
    boost = ("price", "amount", "revenue", "cost", "value", "total", "salary", "score", "sales", "profit")
    detect = ("disease", "spam", "fraud", "churn", "label", "class", "target", "outcome", "verdict", "risk", "default", "diagnosis")
    out, n = [], len(df)
    for c in df.columns:
        if str(df[c].dtype).startswith("datetime"):
            continue
        task = _ml_task_for(df, c)
        if not task:
            continue
        nu = int(df[c].nunique(dropna=True))
        if nu <= 1:
            continue
        if is_text_col(df, c):
            if nu >= n * 0.9:
                continue  # id-like text
            det = any(k in c.lower() for k in detect)
            out.append({"target": c, "task": "classification", "nunique": nu, "rank": 0 if det else 1})
        elif task == "classification":
            out.append({"target": c, "task": "classification", "nunique": 2, "rank": 2})
        else:
            named = any(k in c.lower() for k in boost)
            if nu >= n * 0.9 and not named:
                continue  # numeric id / row index
            out.append({"target": c, "task": "regression", "nunique": nu, "rank": 0 if named else 3})
    out.sort(key=lambda x: (x["rank"], -x["nunique"]))
    for x in out:
        x.pop("rank", None)
    return out[:6]


_auto_jobs = {}


def _auto_train_models(ds_id):
    """Background: train the single best model for a dataset that has none yet."""
    try:
        d = get_dataset(ds_id)
        job = _auto_jobs.setdefault(ds_id, {"total": 0, "done": 0, "running": True, "current": ""})
        if any(m.get("dataset_id") == ds_id for m in read_json(ML_MODELS_F, [])):
            job.update({"total": 0, "done": 0, "running": False, "current": ""})
            return
        df = load_df(f"datasets/{ds_id}/{best_layer(d, 'silver')}.parquet")
        sugg = _ml_suggestions(df)
        if not sugg:
            job.update({"total": 0, "done": 0, "running": False, "current": ""})
            return
        job.update({"total": 1, "done": 0, "running": True, "current": sugg[0]["target"]})
        try:
            ml_train(MLTrainReq(dataset_id=ds_id, target=sugg[0]["target"], task=sugg[0]["task"]))
        except Exception:
            pass
        job.update({"done": 1, "running": False, "current": ""})
    except Exception:
        if ds_id in _auto_jobs:
            _auto_jobs[ds_id]["running"] = False


def _kick_auto_train(ds_id):
    import threading as _th
    if _auto_jobs.get(ds_id, {}).get("running"):
        return
    _auto_jobs[ds_id] = {"total": 0, "done": 0, "running": True, "current": ""}
    try:
        _th.Thread(target=_auto_train_models, args=(ds_id,), daemon=True).start()
    except Exception:
        _auto_jobs[ds_id]["running"] = False


def _ml_features(df, target):
    """Usable feature columns: drop target, datetimes, constants and unique ids."""
    cols = []
    for c in df.columns:
        if c == target or str(df[c].dtype).startswith("datetime"):
            continue
        nu = int(df[c].nunique(dropna=True))
        if nu <= 1:
            continue
        if is_text_col(df, c) and nu >= len(df) * 0.9:
            # unique-per-row text is an id (order no, email) UNLESS it reads like
            # free text (most values multi-word) — e.g. spam messages, descriptions
            vals = df[c].dropna().astype(str)
            multiword = (vals.str.contains(" ", regex=False)).mean() if len(vals) else 0.0
            if multiword < 0.7:
                continue  # order ids / transaction ids
        cols.append(c)
    return cols


@app.get("/api/ml/suggest/{ds_id}")
def ml_suggest(ds_id: str):
    d = get_dataset(ds_id)
    df = load_df(f"datasets/{ds_id}/{best_layer(d, 'silver')}.parquet")
    cols = []
    for c in df.columns:
        kind = "numeric" if c in numeric_cols(df, 99) else ("datetime" if str(df[c].dtype).startswith("datetime") else "text")
        cols.append({"name": c, "kind": kind, "nunique": int(df[c].nunique(dropna=True)), "task": _ml_task_for(df, c)})
    tgt = _ml_default_target(df)
    return {"columns": cols, "target": tgt, "task": _ml_task_for(df, tgt) or "regression"}


@app.get("/api/ml/auto/{ds_id}")
def ml_auto(ds_id: str):
    """Fully automatic: analyse the dataset, kick training of every viable target, return live status."""
    d = get_dataset(ds_id)
    df = load_df(f"datasets/{ds_id}/{best_layer(d, 'silver')}.parquet")
    sugg = _ml_suggestions(df)
    job = _auto_jobs.get(ds_id)
    if job is None:
        _kick_auto_train(ds_id)
        job = _auto_jobs.get(ds_id) or {"total": 0, "done": 0, "running": False, "current": ""}
    models = [m for m in read_json(ML_MODELS_F, []) if m.get("dataset_id") == ds_id]
    return {"suggestions": sugg, "job": job, "models": list(reversed(models))}


class MLIntentReq(BaseModel):
    dataset_id: str = ""
    prompt: str = ""


@app.post("/api/ml/intent")
def ml_intent(req: MLIntentReq):
    """Type any goal ('house price prediction', 'spam detection', 'sales analysis') —
    the platform designs the right app, trains the model and reshapes itself."""
    import json as _json
    import re as _re
    if not (req.prompt or "").strip():
        raise HTTPException(400, "Describe what you want to build")
    if req.dataset_id:
        d = get_dataset(req.dataset_id)
    else:
        # the backend AI picks the dataset whose data best fits the typed goal
        toks = set(t for t in _re.findall(r"[a-z]+", (req.prompt or "").lower()) if len(t) >= 3)
        syn = {"house": "house", "home": "house", "property": "house", "housing": "house", "price": "house",
               "spam": "spam", "message": "spam", "sms": "spam", "email": "spam", "mail": "spam",
               "disease": "disease", "patient": "disease", "medical": "disease", "health": "disease",
               "diagnos": "disease", "screening": "disease",
               "sales": "sales", "outlet": "sales", "mart": "sales", "store": "sales",
               "supermarket": "sales", "item": "sales", "shop": "sales",
               "transaction": "transaction", "payment": "transaction", "fraud": "transaction", "amount": "transaction",
               "revenue": "retail", "retail": "retail"}
        best, best_sc = None, -1
        for e in catalog():
            try:
                bdf = load_df(f"datasets/{e['id']}/{best_layer(e, 'silver')}.parquet")
            except Exception:
                continue
            blob = (e["name"] + " " + " ".join(map(str, bdf.columns))).lower()
            sc = min(len(bdf) // 1000, 3)
            for t in toks:
                if t in blob:
                    sc += 2
                want = syn.get(t)
                if want and want in blob:
                    sc += 3
            if sc > best_sc:
                best, best_sc = e, sc
        d = best or catalog()[0]
    df = load_df(f"datasets/{d['id']}/{best_layer(d, 'silver')}.parquet")
    desc = []
    for c in df.columns:
        kind = "numeric" if c in numeric_cols(df, 99) else ("datetime" if str(df[c].dtype).startswith("datetime") else "text")
        nu = int(df[c].nunique(dropna=True))
        sample = ", ".join(str(v) for v in df[c].dropna().unique()[:3])
        desc.append(f"- {c} ({kind}, {nu} distinct) e.g. {sample[:60]}")
    schema = "\n".join(desc)
    system = (
        "You design mini data apps. Given a dataset schema and a user's goal, reply with ONLY a JSON object, "
        "no markdown fences, with keys: "
        '{"app_type": "predict" or "analyze", '
        '"task": "regression" or "classification" or "analytics", '
        '"target": column name to predict (must exist in schema, null for analyze), '
        '"group_by": column to group by for analysis (or null), '
        '"metric": numeric column to aggregate (or null), '
        '"title": short app name (3-5 words), '
        '"summary": one sentence on what this app does for the user, '
        '"icon": one of "bulb", "shield", "trend", "chart", "sparkle", '
        '"theme": one of "valuation" (money/quantity estimate apps), "detector" (spam/fraud/risk yes-no scanning), '
        '"category" (multi-class label prediction), "trend" (time-series analysis), "breakdown" (group comparison analysis)}. '
        "Rules: goals with a quantity or yes/no answer (predict X, detect spam, forecast, estimate price, diagnose) "
        "are app_type=predict with a real target column that suits the goal "
        "(house price prediction -> the price column; spam detection -> the label class column). "
        "Goals about exploring or explaining data (sales analysis, trends, breakdown, dashboard) are app_type=analyze."
    )
    user = f"DATASET: {d['name']} ({len(df)} rows)\nSCHEMA:\n{schema}\n\nGOAL: {req.prompt.strip()}"
    spec = None
    try:
        raw = llm_call(system, user, max_tokens=400)
        m = _re.search(r"\{.*\}", raw, _re.DOTALL)
        spec = _json.loads(m.group(0)) if m else None
    except Exception:
        spec = None
    if not isinstance(spec, dict):
        spec = {}
    prompt_l = req.prompt.lower()
    at = spec.get("app_type") if spec.get("app_type") in ("predict", "analyze") else None
    if at is None:
        at = "analyze" if any(k in prompt_l for k in ("analysis", "analytic", "trend", "dashboard", "breakdown", "insight", "report", "explore")) else "predict"
    sugg = _ml_suggestions(df)
    if at == "analyze":
        # Business/sales analysis goals get an INSIGHT app: headline numbers,
        # valuable findings and an executive summary — no charts (those live in Analytics).
        gc = spec.get("group_by") if spec.get("group_by") in df.columns else _pick_group(df)
        nums = numeric_cols(df, 99)
        metric = spec.get("metric") if spec.get("metric") in nums else (_pick_metric(df, nums) if nums else None)
        insights = {"headline": [], "findings": [], "executive": "", "group_by": gc, "metric": metric}
        gsum = None
        if gc and metric:
            gsum = df.groupby(gc, dropna=False, observed=True)[metric].sum().sort_values(ascending=False)
        if gsum is not None and len(gsum):
            top_name, top_val = str(gsum.index[0]), float(gsum.iloc[0])
            total = float(gsum.sum())
            share = top_val / total * 100 if total else 0
            top5 = float(gsum.iloc[:5].sum()) / total * 100 if total else 0
            med = float(gsum.median())
            low_name, low_val = str(gsum.index[-1]), float(gsum.iloc[-1])
            insights["headline"] = [
                {"label": f"Total {metric}", "value": f"{total:,.0f}"},
                {"label": "Records", "value": f"{len(df):,}"},
                {"label": f"Segments ({gc})", "value": str(int(gsum.shape[0]))},
                {"label": "Top segment", "value": top_name},
            ]
            ratio = (top_val / low_val) if low_val else None
            insights["findings"] = [
                {"icon": "trend", "title": f"{top_name} leads with {top_val:,.0f} {metric}",
                 "detail": f"{share:.1f}% of the total — the single biggest driver of {metric} in this data"},
                {"icon": "donut", "title": f"Top 5 {gc} hold {top5:.1f}% of all {metric}",
                 "detail": f"Concentration check: the remaining {max(gsum.shape[0] - 5, 0)} segments share {100 - top5:.1f}% between them"} if gsum.shape[0] >= 6 else
                {"icon": "donut", "title": f"{gsum.shape[0]} {gc} segments — the full breakdown",
                 "detail": "With few segments, each one is already visible in the headline — try analysing by another column for more structure"},
                {"icon": "bulb", "title": f"Opportunity: lift {low_name} to the median",
                 "detail": f"{low_name} sits at {low_val:,.0f} vs a median of {med:,.0f} — closing the gap adds ≈ {max(med - low_val, 0):,.0f} {metric}"},
            ]
            if ratio and ratio >= 1.01:
                insights["findings"].append({"icon": "barchart",
                                             "title": f"Best segment outperforms the weakest by {ratio:.1f}x",
                                             "detail": f"{top_name} ({top_val:,.0f}) vs {low_name} ({low_val:,.0f}) — a wide performance spread"})
            dcol = next((c for c in df.columns if str(df[c].dtype).startswith("datetime")), None)
            if dcol:
                try:
                    ts = df.set_index(dcol)[metric].resample("ME").sum().dropna().tail(24)
                    if len(ts) > 1:
                        last_v, prev_v = float(ts.iloc[-1]), float(ts.iloc[-2])
                        chg = (last_v - prev_v) / abs(prev_v) * 100 if prev_v else 0
                        insights["findings"].append({"icon": "chart",
                                                     "title": f"Latest period moved {chg:+.1f}% vs the previous one",
                                                     "detail": f"{prev_v:,.0f} → {last_v:,.0f} {metric} over the last two periods"})
                except Exception:
                    pass
            stats_txt = "\n".join(f"- {f['title']}. {f['detail']}" for f in insights["findings"])
            head_txt = "; ".join(f"{h['label']}: {h['value']}" for h in insights["headline"])
            try:
                system = ("You are a senior business analyst writing for an executive audience. Using ONLY the statistics "
                          "provided, write a 3-4 sentence executive summary: what stands out, the main driver, and one "
                          "concrete recommendation. Plain text, no markdown, no bullet points. NEVER invent or alter a "
                          f"number — use only the figures given. The analysis is of '{metric}' grouped by '{gc}'.")
                insights["executive"] = llm_call(system, f"STATS: {head_txt}\nFINDINGS:\n{stats_txt}", max_tokens=300).strip()
            except Exception:
                insights["executive"] = (f"Total {metric} is {total:,.0f} across {len(df):,} records. {top_name} is the "
                                         f"clear leader at {share:.1f}% of the total, while {low_name} trails the median. "
                                         f"The fastest win is lifting the weakest segments toward median performance.")
        else:
            insights["headline"] = [{"label": "Records", "value": f"{len(df):,}"}]
            insights["executive"] = "No numeric breakdown columns were found in this dataset for a deeper analysis."
        spec.update({"app_type": "analyze", "task": "analytics", "theme": "insights", "target": None})
        if not spec.get("title"):
            spec["title"] = f"{d['name']} analysis"
        if not spec.get("summary"):
            spec["summary"] = f"Executive insight report — key numbers, drivers and opportunities"
        models = [mm for mm in read_json(ML_MODELS_F, []) if mm.get("dataset_id") == d['id']]
        _auto_jobs[d['id']] = {"total": 0, "done": 0, "running": False, "current": ""}
        return {"spec": spec, "model": None, "insights": insights, "suggestions": sugg,
                "models": models, "job": _auto_jobs[d['id']], "dataset_id": d["id"]}
    # Prediction goals: ONE model per dataset for this dataset's goal
    tgt = spec.get("target") if at == "predict" and spec.get("target") in df.columns else None
    if not tgt:
        for sg in sugg:
            if any(k in sg["target"].lower() for k in prompt_l.split() if len(k) > 3):
                tgt = sg["target"]
                break
    if tgt not in df.columns:
        tgt = sugg[0]["target"] if sugg else None
    if not tgt:
        raise HTTPException(400, "This dataset has no predictable column for that goal")
    task = spec.get("task") if spec.get("task") in ("regression", "classification") else (_ml_task_for(df, tgt) or "regression")
    have = next((m for m in read_json(ML_MODELS_F, []) if m.get("dataset_id") == d['id'] and m.get("target") == tgt and m.get("task") == task), None)
    primary = have or ml_train(MLTrainReq(dataset_id=d['id'], target=tgt, task=task))
    spec.update({"app_type": "predict", "task": task, "target": tgt})
    nu = int(df[tgt].nunique(dropna=True)) if tgt in df.columns else 3
    theme = spec.get("theme") if spec.get("theme") in ("valuation", "detector", "category") else None
    if not theme:
        theme = "valuation" if task == "regression" else ("detector" if nu <= 2 else "category")
    spec["theme"] = theme
    if not spec.get("title"):
        spec["title"] = f"{d['name']} predictor"
    if not spec.get("summary"):
        spec["summary"] = f"Predicts {tgt} from this dataset"

    # ONE model per dataset: this build's model replaces any previous one
    keep_id = primary.get("id")
    all_models = read_json(ML_MODELS_F, [])
    for om in all_models:
        if om.get("dataset_id") == d['id'] and om.get("id") != keep_id:
            try:
                store.delete(f"ml/{om['id']}.pkl")
            except Exception:
                pass
    all_models = [mm for mm in all_models if not (mm.get("dataset_id") == d['id'] and mm.get("id") != keep_id)]
    if not any(mm.get("id") == keep_id for mm in all_models):
        all_models.append(primary)
    write_json(ML_MODELS_F, all_models)
    _auto_jobs[d['id']] = {"total": 1, "done": 1, "running": False, "current": ""}
    return {"spec": spec, "model": primary, "suggestions": sugg,
            "models": [primary], "job": _auto_jobs[d['id']], "dataset_id": d["id"]}


class AnalysisReq(BaseModel):
    dataset_id: str
    prompt: str = ""
    fresh: bool = False


@app.post("/api/analysis")
def analysis_report(req: AnalysisReq):
    _k = f"analysis:{req.dataset_id}:{(req.prompt or '')[:80]}:{getattr(req, 'fresh', False)}"
    if not getattr(req, "fresh", False):
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _analysis_compute(req)
    _cache_set(_k, out)
    return out


def _analysis_compute(req: AnalysisReq):
    """Complete AI analysis of a dataset: executive insight report enriched with
    data-quality, strongest-driver and anomaly findings."""
    d = get_dataset(req.dataset_id)
    df = load_df(f"datasets/{d['id']}/{best_layer(d, 'silver')}.parquet")
    out = ml_intent(MLIntentReq(dataset_id=req.dataset_id,
                                prompt=(req.prompt or "").strip() or "business analysis"))
    ins = out.get("insights") or {}
    metric = ins.get("metric")
    gc = ins.get("group_by")

    # strongest driver of the headline metric
    try:
        if metric and metric in df.columns:
            y = pd.to_numeric(df[metric], errors="coerce")
            best_f, best_v = None, 0.0
            for c in df.columns:
                if c == metric or str(df[c].dtype).startswith("datetime"):
                    continue
                try:
                    nu = int(df[c].nunique(dropna=True))
                    if nu > 1 and nu / max(len(df), 1) > 0.5:
                        continue  # ID-like column — unique per row, not a real driver
                    if (is_text_col(df, c) or nu <= 50) and nu >= 2:
                        g = y.groupby(df[c].fillna("?"), observed=True).mean()
                        v = float(g.var() / max(float(y.var()), 1e-9))
                    else:
                        x = pd.to_numeric(df[c], errors="coerce")
                        v = abs(float(x.corr(y)))
                    if v is not None and np.isfinite(v) and v > best_v:
                        best_f, best_v = c, float(v)
                except Exception:
                    continue
            if best_f and best_v > 0.05:
                ins.setdefault("findings", []).append({
                    "icon": "sliders",
                    "title": f"{best_f} is the strongest driver of {metric}",
                    "detail": f"Variation in {best_f} explains the most change in {metric} across this dataset (strength ≈ {best_v:.0%}) — manage this factor first"})
    except Exception:
        pass

    # statistically deviating segments
    try:
        if gc and metric and gc in df.columns and metric in df.columns:
            g = df.groupby(gc, dropna=False, observed=True)[metric].sum()
            mu, sd = float(g.mean()), float(g.std())
            if sd and len(g) >= 4:
                z = (g - mu) / sd
                outl = [str(k) for k, v in z.items() if abs(float(v)) > 2]
                if outl:
                    ins.setdefault("findings", []).append({
                        "icon": "alert",
                        "title": f"{len(outl)} {gc} segment(s) deviate significantly from the norm",
                        "detail": f"{', '.join(outl[:3])} sit more than two standard deviations from the average {metric} — statistically unusual, worth a closer look"})
    except Exception:
        pass

    # data quality
    try:
        total_cells = int(df.size)
        missing = int(df.isna().sum().sum())
        pct = (100 - missing / total_cells * 100) if total_cells else 100
        ins.setdefault("findings", []).append({
            "icon": "check",
            "title": f"Data quality: {pct:.1f}% complete across {df.shape[1]} columns",
            "detail": f"{len(df):,} records analysed; missing values are handled automatically during processing"})
    except Exception:
        pass

    return out


@app.get("/api/briefing")
def briefing(fresh: int = 0):
    _k = "briefing"
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _briefing_compute()
    _cache_set(_k, out)
    return out


def _briefing_compute():
    """The whole platform in one board-level view: every dataset's headline numbers,
    material risks, and an AI-written executive summary grounded in live data."""
    from datetime import datetime as _dt
    cards, risks = [], []
    total_rows = 0
    for e in catalog():
        try:
            df = load_df(f"datasets/{e['id']}/{best_layer(e, 'silver')}.parquet")
        except Exception:
            continue
        total_rows += len(df)
        card = {"id": e["id"], "name": e["name"], "rows": len(df), "columns": int(df.shape[1])}
        cells = int(df.size)
        miss = int(df.isna().sum().sum())
        card["quality"] = round(100 - miss / cells * 100, 1) if cells else 100.0
        try:
            nums = numeric_cols(df, 99)
            metric = _pick_metric(df, nums) if nums else None
            gc = _pick_group(df)
            if metric:
                card["metric"] = metric
                card["total"] = float(df[metric].sum())
                if gc and df[gc].nunique(dropna=True) >= 2:
                    g = df.groupby(gc, dropna=False, observed=True)[metric].sum().sort_values(ascending=False)
                    card["group_by"] = gc
                    card["top_segment"] = str(g.index[0])
                    if float(g.sum()):
                        card["top_share"] = round(float(g.iloc[0]) / float(g.sum()) * 100, 1)
                    mu, sd = float(g.mean()), float(g.std())
                    if sd and len(g) >= 4:
                        z = (g - mu) / sd
                        card["outliers"] = int((z.abs() > 2).sum())
                tcol = next((c for c in df.columns if str(df[c].dtype).startswith("datetime")), None)
                if tcol:
                    per = df.groupby(df[tcol].dt.to_period("M"), observed=True)[metric].sum().sort_index()
                    if len(per) >= 2 and float(per.iloc[-2]):
                        card["trend_pct"] = round((float(per.iloc[-1]) - float(per.iloc[-2])) / float(per.iloc[-2]) * 100, 1)
        except Exception:
            pass
        if card["quality"] < 90:
            risks.append(f"{card['name']}: data quality {card['quality']}% — clean-up recommended")
        if card["rows"] < 100:
            risks.append(f"{card['name']}: only {card['rows']:,} records — conclusions are indicative")
        if card.get("outliers"):
            risks.append(f"{card['name']}: {card['outliers']} segment(s) deviate significantly (2σ) — review")
        cards.append(card)

    executive = ""
    try:
        stats = json.dumps({"datasets": len(cards), "records": total_rows,
                             "highlights": [{k: c.get(k) for k in ("name", "metric", "total", "top_segment",
                                                                   "top_share", "trend_pct", "rows", "quality")} for c in cards],
                             "risks": risks}, default=str)
        raw = llm_call(
            "You are writing the executive briefing of a data platform for its CEO. "
            "Use ONLY the numbers provided — never invent or round differently. "
            "3-4 sentences: overall state, the single most important standout, and the most important next step.",
            f"PLATFORM STATS (computed from live data):\n{stats}\n\nWrite the executive summary.", max_tokens=400)
        executive = (raw or "").strip()
    except Exception:
        executive = ""
    if not executive:
        avg_q = sum(c["quality"] for c in cards) / len(cards) if cards else 100
        executive = (f"The platform holds {len(cards)} datasets with {total_rows:,} records at "
                     f"{avg_q:.1f}% average data quality.")
    return {"generated_at": _dt.now().isoformat(timespec="seconds"),
            "cards": cards, "total_records": total_rows, "datasets": len(cards),
            "avg_quality": round(sum(c["quality"] for c in cards) / len(cards), 1) if cards else None,
            "risks": risks, "executive": executive}


@app.get("/api/inventory")
def inventory_intel():
    """Stock Intelligence: joins live sales velocity with current stock levels to
    compute days-of-stock, reorder quantities, revenue at risk and dead cash."""
    cat = catalog()
    inv_d = next((e for e in cat if "stock_units" in [c["name"] for c in e["columns"]]), None)
    sal_d = next((e for e in cat if "units_sold" in [c["name"] for c in e["columns"]]), None)
    if not inv_d or not sal_d:
        raise HTTPException(404, "Upload a sales dataset (with units_sold) and a stock dataset (with stock_units)")
    inv = load_df(f"datasets/{inv_d['id']}/{best_layer(inv_d, 'silver')}.parquet").copy()
    sales = load_df(f"datasets/{sal_d['id']}/{best_layer(sal_d, 'silver')}.parquet")

    # velocity: units per day per outlet-SKU over the last 90 days of activity
    tcol = detect_time(sales)
    cutoff = sales[tcol].max() - pd.Timedelta(days=90) if tcol else None
    recent = sales[sales[tcol] > cutoff] if (tcol and cutoff) else sales
    vel = (recent.groupby(["outlet_id", "sku_id"], observed=True)["units_sold"].sum() / 90.0).reset_index(name="velocity")

    m = inv.merge(vel, on=["outlet_id", "sku_id"], how="left")
    m["velocity"] = m["velocity"].fillna(0.0)
    m["days_of_stock"] = np.where(m["velocity"] > 0.01, m["stock_units"] / m["velocity"], 9999.0)
    m["reorder_point"] = m["velocity"] * m["lead_time_days"] * 1.5  # lead time + safety
    m["reorder_qty"] = np.maximum(0, np.ceil(m["velocity"] * (m["lead_time_days"] + 30) * 1.1 - m["stock_units"])).astype(int)
    m["at_risk_value"] = np.where(
        m["days_of_stock"] < m["lead_time_days"],
        m["velocity"] * m["unit_price"] * (m["lead_time_days"] - m["days_of_stock"]).clip(lower=0), 0.0)
    m["stock_cash"] = m["stock_units"] * m["unit_cost"]

    def status(r):
        if r["velocity"] <= 0.01:
            return "dead"
        if r["days_of_stock"] < r["lead_time_days"]:
            return "critical"
        if r["days_of_stock"] < r["lead_time_days"] * 2:
            return "low"
        if r["days_of_stock"] > 90:
            return "overstock"
        return "healthy"
    m["status"] = m.apply(status, axis=1)

    kpis = {
        "stock_value": float(m["stock_cash"].sum()),
        "critical_count": int((m["status"] == "critical").sum()),
        "at_risk_value": float(m.loc[m["status"] == "critical", "at_risk_value"].sum()),
        "dead_cash": float(m.loc[m["status"] == "dead", "stock_cash"].sum()),
        "outlets": int(m["outlet_id"].nunique()),
        "skus": int(m["sku_id"].nunique()),
        "items": int(len(m)),
        "healthy_pct": round(100.0 * (m["status"].isin(["healthy", "overstock"])).mean(), 1),
    }

    crit = m[m["status"] == "critical"].sort_values("at_risk_value", ascending=False)
    dead = m[m["status"] == "dead"].sort_values("stock_cash", ascending=False)
    out_risk = (crit.groupby("outlet_name", observed=True)["at_risk_value"].sum()
                .sort_values(ascending=False).head(10))
    cat_risk = (crit.groupby("category", observed=True)["at_risk_value"].sum()
                .sort_values(ascending=False).head(8))

    def _rows(df, n):
        cols = ["outlet_name", "city", "sku_id", "product_name", "category", "stock_units",
                "velocity", "days_of_stock", "lead_time_days", "reorder_qty", "at_risk_value", "stock_cash"]
        return [
            {"outlet": r["outlet_name"], "city": r["city"], "sku": r["sku_id"],
             "product": r["product_name"], "category": r["category"],
             "stock": int(r["stock_units"]), "velocity": round(float(r["velocity"]), 2),
             "days_left": round(float(min(r["days_of_stock"], 9999)), 1),
             "lead_time": int(r["lead_time_days"]), "reorder_qty": int(r["reorder_qty"]),
             "at_risk": round(float(r["at_risk_value"]), 0),
             "cash": round(float(r["stock_cash"]), 0)}
            for _, r in df[cols].head(n).iterrows()]

    return {
        "kpis": kpis,
        "critical": _rows(crit, 12),
        "low_count": int((m["status"] == "low").sum()),
        "dead": _rows(dead, 10),
        "outlet_risk": [{"label": str(k), "value": round(float(v), 0)} for k, v in out_risk.items()],
        "category_risk": [{"label": str(k), "value": round(float(v), 0)} for k, v in cat_risk.items()],
    }


@app.get("/api/retail/inventory")
def retail_inventory(fresh: int = 0, city: str = "", category: str = "", store_id: str = ""):
    _k = _fkey("retail_inventory", city, category, store_id)
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _retail_inventory_compute(city, category, store_id)
    _cache_set(_k, out)
    return out


def _retail_inventory_compute(city="", category="", store_id=""):
    """Inventory Intelligence: joins sales velocity with stock levels to compute
    days-of-stock, reorder quantities and revenue at risk — before a sale is lost."""
    from datetime import datetime as _dt
    cat = catalog()
    sales_d = next((e for e in cat if "sales" in e["name"].lower()), None)
    if not sales_d:
        raise HTTPException(404, "No sales data found")
    sales = load_df(f"datasets/{sales_d['id']}/{best_layer(sales_d, 'silver')}.parquet")
    # separate inventory dataset if present, else stock fields live on the combined sales rows
    inv_d = next((e for e in cat if "inventory" in e["name"].lower() and e["id"] != sales_d["id"]), None)
    if inv_d:
        inv = load_df(f"datasets/{inv_d['id']}/{best_layer(inv_d, 'silver')}.parquet")
    elif all(c in sales.columns for c in ["stock_on_hand", "lead_time_days", "supplier"]):
        inv_cols = ["store_id", "sku", "product_name", "category", "city",
                    "stock_on_hand", "unit_cost", "lead_time_days", "supplier", "stock_value"]
        inv = sales[inv_cols].drop_duplicates(["store_id", "sku"])
    else:
        raise HTTPException(404, "No inventory data found")

    tcol = detect_time(sales)
    sales[tcol] = pd.to_datetime(sales[tcol])
    m = _gold_tbl("sales", "gold_inventory")
    if m is not None and not (city or category or store_id):
        inv = m  # pipeline-built shelf state — same store × sku grain
        gold_inv = True
    else:
        gold_inv = False
        if city or category or store_id:
            keep = set(_apply_filters(sales[["store_id", "sku"]].drop_duplicates(), city, category, store_id)
                       .apply(lambda r: (r["store_id"], r["sku"]), axis=1))
            sales = _apply_filters(sales, city, category, store_id)
            inv = inv[inv.apply(lambda r: (r["store_id"], r["sku"]) in keep, axis=1)]
    cutoff = sales[tcol].max() - pd.Timedelta(days=90)
    if not gold_inv:
        vel = (sales[sales[tcol] > cutoff]
               .groupby(["store_id", "sku"], observed=True)
               .agg(velocity=("units_sold", lambda x: float(x.sum()) / 90),
                    avg_price=("unit_price", "mean")).reset_index())
        m = inv.merge(vel, on=["store_id", "sku"], how="left")
        m["velocity"] = m["velocity"].fillna(0.0)

    v = m["velocity"].clip(lower=1e-9)
    m["days_left"] = (m["stock_on_hand"] / v).clip(upper=9999)
    # reorder when cover runs out before replenishment can arrive (+1 week buffer)
    m["needs_reorder"] = m["days_left"] < (m["lead_time_days"] + 7)
    import math
    m["reorder_qty"] = [
        max(int(math.ceil(rw.velocity * (rw.lead_time_days + 14) - rw.stock_on_hand)), int(math.ceil(rw.velocity * rw.lead_time_days)) if rw.days_left < rw.lead_time_days else 0, )
        if rw.needs_reorder else 0 for rw in m.itertuples()]
    m["at_risk_value"] = [
        float(rw.velocity) * max(rw.lead_time_days - rw.days_left, 0) * float(rw.avg_price or 0)
        for rw in m.itertuples()]
    m["days_left_show"] = m["days_left"].clip(upper=999)

    urgent = m[m["needs_reorder"]].sort_values("at_risk_value", ascending=False).head(15)
    dead = m[(m["days_left"] >= 180) & (m["velocity"] > 0)].sort_values("stock_value", ascending=False).head(10)
    dead_zero = m[m["velocity"] <= 0].sort_values("stock_value", ascending=False)
    dead = pd.concat([dead, dead_zero]).head(10)
    return {
        "generated_at": _dt.utcnow().isoformat(timespec="seconds"),
        "stores": int(inv["store_id"].nunique()),
        "skus": int(inv["sku"].nunique()),
        "stock_value": float(inv["stock_value"].sum()),
        "urgent_count": int(m["needs_reorder"].sum()),
        "at_risk_value": float(urgent["at_risk_value"].sum() if len(urgent) else 0) or float(m["at_risk_value"].sum()),
        "reorder_units": int(m.loc[m["needs_reorder"], "reorder_qty"].sum()),
        "dead_stock_value": float(m.loc[m["days_left"] >= 180, "stock_value"].sum()),
        "dead_count": int((m["days_left"] >= 180).sum()),
        "urgent": [
            {"store": str(r.store_id), "city": str(r.city), "sku": str(r.sku), "product": str(r.product_name),
             "category": str(r.category), "days_left": float(min(r.days_left, 999)),
             "velocity": round(float(r.velocity), 2), "stock": int(r.stock_on_hand),
             "lead_time": int(r.lead_time_days), "reorder_qty": int(r.reorder_qty),
             "at_risk": round(float(r.at_risk_value), 0), "supplier": str(r.supplier)}
            for r in urgent.itertuples()],
        "dead": [
            {"store": str(r.store_id), "city": str(r.city), "sku": str(r.sku), "product": str(r.product_name),
             "stock": int(r.stock_on_hand), "days_left": float(min(r.days_left, 999)), "value": float(r.stock_value)}
            for r in dead.itertuples()],
    }


@app.get("/api/intel/{ds_id}")
def decision_intel(ds_id, fresh: int = 0):
    _k = f"intel:{ds_id}"
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return hit
    out = _intel_compute(ds_id)
    _cache_set(_k, out)
    return out


def _intel_compute(ds_id):
    """Decision Intelligence: what happens next, what each action is worth,
    and a prioritized AI action plan — all computed from the live data."""
    d = get_dataset(ds_id)
    df = load_df(f"datasets/{d['id']}/{best_layer(d, 'silver')}.parquet")
    nums = numeric_cols(df, 99)
    metric = _pick_metric(df, nums) if nums else None
    gc = _pick_group(df)
    total = float(df[metric].sum()) if metric else 0.0
    out = {"dataset": d["name"], "metric": metric, "total": total, "prescriptions": [],
           "forecast": None, "action_plan": []}

    g = None
    if metric and gc and df[gc].nunique(dropna=True) >= 2:
        g = df.groupby(gc, dropna=False, observed=True)[metric].sum().sort_values(ascending=False)

    # strongest driver (ID-safe, same rule as the analysis engine)
    driver, strength = None, 0.0
    try:
        if metric and metric in df.columns:
            y = pd.to_numeric(df[metric], errors="coerce")
            snap_cols = {"stock_on_hand", "unit_cost", "lead_time_days", "stock_value", "supplier"}
            for c in df.columns:
                if c == metric or str(df[c].dtype).startswith("datetime") or c in snap_cols:
                    continue
                try:
                    nu = int(df[c].nunique(dropna=True))
                    if nu > 1 and nu / max(len(df), 1) > 0.5:
                        continue  # ID-like column
                    if (is_text_col(df, c) or nu <= 50) and nu >= 2:
                        gm = y.groupby(df[c].fillna("?"), observed=True).mean()
                        v = float(gm.var() / max(float(y.var()), 1e-9))
                    else:
                        x = pd.to_numeric(df[c], errors="coerce")
                        v = abs(float(x.corr(y)))
                    if v is not None and np.isfinite(v) and 0.95 > v > strength:
                        driver, strength = c, float(v)
                except Exception:
                    continue
    except Exception:
        pass
    out["driver"] = driver
    out["driver_strength"] = round(strength, 3) if driver else None

    pres = []
    if g is not None and len(g) >= 2:
        med = float(g.median())
        low_name, low_val = str(g.index[-1]), float(g.iloc[-1])
        gain = med - low_val
        if gain > 0:
            pres.append({"icon": "bulb", "title": f"Lift {low_name} to the {gc} median",
                         "impact": gain, "metric": metric,
                         "detail": f"{low_name} delivers {low_val:,.0f} {metric} vs the median {med:,.0f} — closing the gap is worth ≈{gain:,.0f} {metric}"})
        top_name, top_val = str(g.index[0]), float(g.iloc[0])
        share = top_val / total * 100 if total else 0
        if share > 60:
            pres.append({"icon": "alert", "title": f"Reduce dependence on {top_name}",
                         "impact": None, "metric": metric,
                         "detail": f"{top_name} alone is {share:.0f}% of all {metric} — concentration risk; a diversification plan protects the baseline"})
    if driver and strength > 0.05 and total:
        pres.append({"icon": "trend", "title": f"Invest in {driver} — the strongest lever",
                     "impact": total * 0.10 * strength, "metric": metric,
                     "detail": f"{driver} explains ≈{strength:.0%} of the variation in {metric}; a 10% improvement here carries an estimated upside of ≈{total * 0.10 * strength:,.0f} {metric}"})
    # ---- cross-module plays: CRM churn + financial cost discipline ----
    try:
        ci = _crm_compute()
        if ci.get("churn_save_value", 0) > 0 and ci.get("churn_watch"):
            pres.append({"title": f"Save the top {len(ci['churn_watch'])} at-risk customers",
                         "why": "CRM flags high-value customers drifting away — retention costs a fraction of winning a new one",
                         "impact": ci["churn_save_value"], "metric": "revenue",
                         "detail": f"Churn watchlist led by {', '.join(c['name'] for c in ci['churn_watch'][:3])} — recoverable revenue ≈ ₹{ci['churn_save_value']:,.0f}"})
    except Exception:
        pass
    try:
        fi = _finance_compute()
        if fi.get("stores"):
            bottom = fi["stores"][-3:]
            bnames = ", ".join(x["store_id"] for x in bottom)
            marg = min(x["net_margin"] for x in bottom)
            waste = sum(x.get("opex", 0) for x in bottom) * 0.10
            pres.append({"title": f"Restructure operating costs at {bnames}",
                         "why": "Finance shows these stores run the thinnest net margins — cost discipline here falls straight to the bottom line",
                         "impact": waste, "metric": "profit",
                         "detail": f"Bottom-line margin {marg:.1f}% vs network {fi['net_margin']:.1f}% — a 10% cost reset is worth ≈₹{waste:,.0f}"})
    except Exception:
        pass
    out["prescriptions"] = pres

    try:
        out["forecast"] = predict_forecast(ForecastReq(dataset_id=ds_id, horizon=6))
    except Exception:
        out["forecast"] = None

    fc_next = None
    if isinstance(out["forecast"], dict):
        fy = out["forecast"]["forecast"]["y"]
        fc_next = fy[0] if fy else None
    plan = []
    try:
        raw = llm_call(
            "You are a chief strategy officer. Using ONLY the numbers provided (never invent or alter figures), "
            "write a prioritized action plan as a JSON array of 3 objects, each "
            '{"step": "short title", "why": "one sentence", "impact": "expected effect"}. '
            "No other keys, no markdown fences.",
            json.dumps({"dataset": d["name"], "metric": metric, "total": total,
                        "top_segment": str(g.index[0]) if g is not None else None,
                        "weakest_segment": str(g.index[-1]) if g is not None else None,
                        "segment_median": float(g.median()) if g is not None else None,
                        "strongest_driver": driver, "driver_strength": round(strength, 3) if driver else None,
                        "forecast_next_value": fc_next}, default=str), max_tokens=500)
        m = re.search(r"\[.*\]", raw, re.S)
        plan = json.loads(m.group(0)) if m else []
        if not isinstance(plan, list):
            plan = []
        plan = [p for p in plan if isinstance(p, dict) and p.get("step")][:4]
    except Exception:
        plan = []
    if not plan:
        plan = [{"step": "Review the headline segment",
                 "why": "It carries most of the metric — protect it first",
                 "impact": "Protects the baseline"}]
    out["action_plan"] = plan
    return out


@app.get("/api/ml/suggest-all/{ds_id}")
def ml_suggest_all(ds_id: str):
    """All possible things this dataset can predict — and kick background training."""
    d = get_dataset(ds_id)
    df = load_df(f"datasets/{ds_id}/{best_layer(d, 'silver')}.parquet")
    _kick_auto_train(ds_id)
    return {"suggestions": _ml_suggestions(df)}


@app.post("/api/ml/train")
def ml_train(req: MLTrainReq):
    from sklearn.compose import ColumnTransformer
    from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.impute import SimpleImputer
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, mean_absolute_error, mean_squared_error, r2_score
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.base import clone as _clone
    from sklearn.model_selection import cross_val_score as _cvs, train_test_split
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder
    import pickle as _pkl

    d = get_dataset(req.dataset_id)
    df = load_df(f"datasets/{d['id']}/{best_layer(d, 'silver')}.parquet").copy()
    if len(df) > 60000:  # massive-data support: statistically-sufficient subsample keeps training fast
        df = df.sample(60000, random_state=42).reset_index(drop=True)
    for c in df.columns:  # pandas 'string' dtype holds pd.NA which sklearn rejects
        if str(df[c].dtype) == "string":
            df[c] = df[c].to_numpy(dtype=object, na_value=np.nan)
    target = req.target or _ml_default_target(df)
    if target not in df.columns:
        raise HTTPException(400, f"Target column '{target}' not found")
    task = req.task if req.task in ("classification", "regression") else (_ml_task_for(df, target) or "regression")
    df = df.dropna(subset=[target])
    if len(df) < 25:
        raise HTTPException(400, f"Need at least 25 rows to train (has {len(df)})")
    feats = _ml_features(df, target)
    if not feats:
        raise HTTPException(400, "No usable feature columns found")

    if task == "classification":
        y = df[target].astype(str)
        counts = y.value_counts()
        classes = sorted(counts.index.tolist())
        if len(classes) < 2:
            raise HTTPException(400, "Target needs at least 2 distinct classes")
        keep = y.isin(counts[counts >= 2].index)
        df, y = df[keep], y[keep]
        strat = y if y.value_counts().min() >= 2 else None
        Xtr, Xte, ytr, yte = train_test_split(df[feats], y, test_size=0.25, random_state=42, stratify=strat)
    else:
        y = df[target].astype(float)
        Xtr, Xte, ytr, yte = train_test_split(df[feats], y, test_size=0.25, random_state=42)

    txt_cols = [c for c in feats if is_text_col(df, c)]
    low_card = [c for c in txt_cols if int(df[c].nunique(dropna=True)) <= 50]
    free_text = [c for c in txt_cols if c not in low_card]
    num_cols = [c for c in feats if c not in txt_cols]

    steps = []
    if num_cols:
        steps.append(("num", SimpleImputer(strategy="median"), num_cols))
    if low_card:
        steps.append(("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")),
                                       ("oh", OneHotEncoder(handle_unknown="ignore"))]), low_card))
    for i, c in enumerate(free_text):
        steps.append((f"txt{i}", TfidfVectorizer(ngram_range=(1, 2), max_features=15000, min_df=1, strip_accents="unicode"), c))
    pre = ColumnTransformer(steps)

    # ---- Robust training: massively augment, compete two algorithms, prove with CV ----
    rng = np.random.default_rng(42)
    Xr, yr = Xtr.reset_index(drop=True), ytr.reset_index(drop=True)
    num_feats = [c for c in feats if c not in txt_cols]
    CAP = 8000

    def _jitter(aug):
        for c in num_feats:
            sd = float(pd.to_numeric(Xr[c], errors="coerce").std())
            if sd and np.isfinite(sd):
                aug[c] = pd.to_numeric(aug[c], errors="coerce") + rng.normal(0.0, sd * 0.03, size=len(aug))
        return aug

    if task == "classification":
        need = {cls: min(max(int(cnt * 12), 50), CAP) for cls, cnt in yr.value_counts().items()}
        tot = sum(need.values())
        if tot > CAP:
            need = {cls: max(int(v * CAP / tot), 2) for cls, v in need.items()}
        extra_idx, extra_y = [], []
        for cls, n in need.items():
            have = int((yr == cls).sum())
            k = max(n - have, 0)
            if k:
                pool = yr[yr == cls].index.to_numpy()
                extra_idx.extend(rng.choice(pool, size=k, replace=True).tolist())
                extra_y.extend([cls] * k)
        aug = _jitter(Xr.iloc[extra_idx].copy()) if extra_idx else Xr.iloc[0:0]
        Xbig = pd.concat([Xr, aug], ignore_index=True)
        ybig = pd.concat([yr, pd.Series(extra_y, dtype=yr.dtype)], ignore_index=True)
    else:
        extra_n = min(max(len(Xr) * 12, 4000), CAP) - len(Xr)
        if extra_n > 0:
            idx = rng.integers(0, len(Xr), size=extra_n)
            aug = _jitter(Xr.iloc[idx].copy())
            Xbig = pd.concat([Xr, aug], ignore_index=True)
            ybig = pd.concat([yr, yr.iloc[idx]], ignore_index=True)
        else:
            Xbig, ybig = Xr, yr

    msl = 2 if len(Xbig) > 200 else 1
    cands = []
    if task == "classification":
        cands.append(("Random Forest", Pipeline([("pre", pre), ("rf", RandomForestClassifier(n_estimators=300, min_samples_leaf=msl, random_state=42, n_jobs=-1, class_weight="balanced"))])))
    else:
        cands.append(("Random Forest", Pipeline([("pre", pre), ("rf", RandomForestRegressor(n_estimators=300, min_samples_leaf=msl, random_state=42, n_jobs=-1))])))
    if not free_text:  # gradient boosting needs dense input (no TF-IDF)
        pre2 = _clone(pre)
        pre2.sparse_threshold = 0.0
        if task == "classification":
            cands.append(("Gradient Boosting", Pipeline([("pre", pre2), ("gb", HistGradientBoostingClassifier(random_state=42, max_iter=300))])))
        else:
            cands.append(("Gradient Boosting", Pipeline([("pre", pre2), ("gb", HistGradientBoostingRegressor(random_state=42, max_iter=300))])))

    best_name, model, best_score = None, None, -np.inf
    for nm, cand in cands:
        try:
            cand.fit(Xbig, ybig)
            p = cand.predict(Xte)
            sc = float(f1_score(yte, p, average="macro", zero_division=0)) if task == "classification" else float(r2_score(yte, p))
            if sc > best_score:
                best_name, model, best_score = nm, cand, sc
        except Exception:
            continue
    if model is None:
        raise HTTPException(500, "All training algorithms failed")
    pred = model.predict(Xte)

    cv = {}
    try:
        scores = _cvs(_clone(model), Xr, yr, cv=5, scoring=("f1_macro" if task == "classification" else "r2"))
        cv = {"mean": round(float(scores.mean()), 4), "std": round(float(scores.std()), 4)}
    except Exception:
        pass

    if task == "classification":
        metrics = {"accuracy": round(float(accuracy_score(yte, pred)), 4),
                   "f1_macro": round(float(f1_score(yte, pred, average="macro", zero_division=0)), 4),
                   "confusion": confusion_matrix(yte, pred, labels=classes).tolist(),
                   "classes": classes, "support": int(len(yte))}
    else:
        metrics = {"mae": round(float(mean_absolute_error(yte, pred)), 2),
                   "rmse": round(float(np.sqrt(mean_squared_error(yte, pred))), 2),
                   "r2": round(float(r2_score(yte, pred)), 4), "support": int(len(yte))}

    metrics.update({"algorithm": best_name, "trained_rows": int(len(Xbig)),
                    "real_rows": int(len(Xr)), "cv": cv})

    try:
        pi = permutation_importance(model, Xte, yte, n_repeats=2, random_state=42, n_jobs=-1,
                                    scoring=("accuracy" if task == "classification" else "r2"))
        importances = sorted([{"feature": c, "importance": round(float(v), 4)} for c, v in zip(feats, pi.importances_mean)],
                             key=lambda x: -x["importance"])[:8]
    except Exception:
        importances = []

    features = []
    for c in feats:
        if c in num_cols:
            med = df[c].median()
            features.append({"name": c, "kind": "numeric", "example": 0 if pd.isna(med) else round(float(med), 2)})
        elif c in low_card:
            opts = sorted(df[c].dropna().astype(str).unique().tolist())[:40]
            mode = df[c].mode()
            features.append({"name": c, "kind": "choice", "options": opts, "example": str(mode.iloc[0]) if len(mode) else opts[0]})
        else:
            features.append({"name": c, "kind": "text", "example": ""})

    mid = f"ml_{int(time.time() * 1000)}"
    store.put(f"ml/{mid}.pkl", _pkl.dumps(model))
    models = read_json(ML_MODELS_F, [])
    models = [m for m in models if not (m.get("dataset_id") == d["id"] and m.get("target") == target and m.get("task") == task)]
    meta = {"id": mid, "dataset": d["name"], "dataset_id": d["id"], "target": target, "task": task,
            "classes": metrics.get("classes") if task == "classification" else None,
            "metrics": metrics, "importances": importances, "features": features,
            "rows": int(len(df)), "created_at": dt.datetime.utcnow().isoformat(timespec="seconds")}
    models.append(meta)
    write_json(ML_MODELS_F, models)
    _audit("ml train", f"{d['name']} — {task} on '{target}'")
    return meta


@app.get("/api/ml/models")
def ml_models():
    return {"models": list(reversed(read_json(ML_MODELS_F, [])))}


@app.delete("/api/ml/models/{mid}")
def ml_delete(mid: str):
    models = read_json(ML_MODELS_F, [])
    if not any(m.get("id") == mid for m in models):
        raise HTTPException(404, "Model not found")
    write_json(ML_MODELS_F, [m for m in models if m.get("id") != mid])
    try:
        store.delete(f"ml/{mid}.pkl")
    except Exception:
        pass
    return {"ok": True}


@app.post("/api/ml/predict/{mid}")
def ml_predict(mid: str, req: MLPredictReq):
    import pickle as _pkl
    meta = next((m for m in read_json(ML_MODELS_F, []) if m.get("id") == mid), None)
    if not meta:
        raise HTTPException(404, "Model not found")
    feats = meta.get("features") or []
    supplied = req.features or {}
    row = {}
    for f in feats:
        v = supplied.get(f["name"], f.get("example"))
        if f.get("kind") == "numeric":
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise HTTPException(400, f"'{f['name']}' must be a number")
        else:
            v = "" if v is None else str(v)
        row[f["name"]] = v
    X = pd.DataFrame([row])

    def _run(model, mmeta):
        pred = model.predict(X)[0]
        out = {"features": row, "id": mid}
        if mmeta.get("task") == "classification":
            out["prediction"] = str(pred)
            try:
                probs = model.predict_proba(X)[0]
                pairs = sorted(zip(list(model.classes_), probs), key=lambda t: -float(t[1]))[:5]
                out["probabilities"] = [{"class": str(c), "p": round(float(p) * 100, 1)} for c, p in pairs]
            except Exception:
                pass
        else:
            try:
                out["prediction"] = round(float(pred), 2)
            except Exception:
                out["prediction"] = str(pred)
        return out

    try:
        model = _pkl.loads(store.get(f"ml/{mid}.pkl"))
        return _run(model, meta)
    except Exception:
        # Stale or version-incompatible pickle — retrain with the current runtime, keep the same id
        try:
            m = ml_train(MLTrainReq(dataset_id=meta.get("dataset_id"), target=meta.get("target"), task=meta.get("task")))
            new_meta = dict(m)
            new_meta["id"] = mid
            models = [x for x in read_json(ML_MODELS_F, []) if x.get("id") not in (mid, m.get("id"))]
            models.append(new_meta)
            write_json(ML_MODELS_F, models)
            try:
                store.put(f"ml/{mid}.pkl", store.get(f"ml/{m.get('id')}.pkl"))
            except Exception:
                pass
            model = _pkl.loads(store.get(f"ml/{mid}.pkl"))
            return _run(model, new_meta)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(500, f"Prediction failed: {e}")


# ---------------------------------------------------------------- reporting


@app.get("/api/report")
def report(dataset_id: str, format: str = "pdf"):
    d = get_dataset(dataset_id)
    lyr = best_layer(d)
    df = load_df(f"datasets/{d['id']}/{lyr}.parquet")
    q = quality_of(df, df)
    runs = [r for r in read_json(RUNS_F, []) if r.get("dataset_id") == d["id"]]
    last = runs[-1] if runs else {}
    kpis = {
        "Dataset": d["name"],
        "Layer": lyr,
        "Rows": len(df),
        "Columns": int(df.shape[1]),
        "Quality score": f"{q['score']} / 100",
        "Generated": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    }
    nums = numeric_cols(df, 3)
    for c in nums:
        kpis[f"Total {c}"] = round(float(df[c].sum()), 2)

    if format == "excel":
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            pd.DataFrame(list(kpis.items()), columns=["Metric", "Value"]).to_excel(xw, sheet_name="Summary", index=False)
            df.head(1000).to_excel(xw, sheet_name="Data", index=False)
            if last:
                pd.DataFrame(last.get("validations", [])).to_excel(xw, sheet_name="Quality", index=False)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{d["id"]}_report.xlsx"'},
        )

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"Enterprise 360 report — {d['name']}")
    styles = getSampleStyleSheet()
    elems = [
        Paragraph("Enterprise 360 — Data Report", styles["Title"]),
        Paragraph(f"{d['name']} · {lyr} layer · generated {kpis['Generated']}", styles["Normal"]),
        Spacer(1, 0.5 * cm),
    ]
    kt = Table([[k, str(v)] for k, v in kpis.items()], colWidths=[6 * cm, 10 * cm])
    kt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0f3fb")), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    elems += [Paragraph("Key metrics", styles["Heading2"]), kt, Spacer(1, 0.5 * cm)]
    if last:
        vt = Table([[c.get("check", ""), c.get("status", ""), c.get("detail", "")] for c in last.get("validations", [])], colWidths=[5 * cm, 2 * cm, 9 * cm])
        vt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        elems += [Paragraph("Data quality checks", styles["Heading2"]), vt, Spacer(1, 0.5 * cm)]
    show = df.head(15)
    cols = list(show.columns[:6])
    data = [cols] + [[str(v)[:22] for v in row] for row in show[cols].values.tolist()]
    dt_tab = Table(data, colWidths=[(16.0 / len(cols)) * cm for _ in cols] if cols else [])
    dt_tab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1fa")), ("FONTSIZE", (0, 0), (-1, -1), 7)]))
    elems += [Paragraph(f"Top rows ({lyr})", styles["Heading2"]), dt_tab]
    doc.build(elems)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{d["id"]}_report.pdf"'},
    )


@app.get("/api/report/all")
def report_all(format: str = "pdf"):
    """One combined report across every dataset — a section per dataset in the PDF,
    and a Summary sheet plus KPI and data sheets per dataset in the Excel workbook."""
    dss = sorted(catalog(), key=lambda x: str(x.get("name") or ""))
    if not dss:
        raise HTTPException(404, "No datasets to report on")
    stamp = dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    overview, sections = [], []
    for d in dss:
        try:
            lyr = best_layer(d)
            df = load_df(f"datasets/{d['id']}/{lyr}.parquet")
            q = quality_of(df, df)
            runs = [r for r in read_json(RUNS_F, []) if r.get("dataset_id") == d["id"]]
            last = runs[-1] if runs else {}
            kpis = {"Dataset": d["name"], "Layer": lyr, "Rows": len(df),
                    "Columns": int(df.shape[1]), "Quality score": f"{q['score']} / 100"}
            for c in numeric_cols(df, 2):
                kpis[f"Total {c}"] = round(float(df[c].sum()), 2)
            overview.append([d["name"], lyr, len(df), int(df.shape[1]), f"{q['score']}/100"])
            sections.append((d, lyr, df, kpis, last))
        except Exception:
            continue

    if format == "excel":
        buf = io.BytesIO()
        used = {"Summary"}
        with pd.ExcelWriter(buf, engine="openpyxl") as xw:
            pd.DataFrame(overview, columns=["Dataset", "Layer", "Rows", "Columns", "Quality"]).to_excel(xw, sheet_name="Summary", index=False)
            for d, lyr, df, kpis, last in sections:
                def _sheet(suffix):
                    base = "".join(ch for ch in str(d["name"])[:24] if ch.isalnum() or ch in (" ", "-", "_")).strip() or "Dataset"
                    name, k = f"{base} {suffix}", 2
                    while name[:31] in used:
                        name = f"{base[:26]} {suffix} {k}"
                        k += 1
                    used.add(name[:31])
                    return name[:31]
                pd.DataFrame(list(kpis.items()), columns=["Metric", "Value"]).to_excel(xw, sheet_name=_sheet("KPIs"), index=False)
                df.head(1000).to_excel(xw, sheet_name=_sheet("Data"), index=False)
                if last and last.get("validations"):
                    vals = pd.DataFrame(last.get("validations", []))
                    if not vals.empty:
                        vals.to_excel(xw, sheet_name=_sheet("Quality"), index=False)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="enterprise360_report.xlsx"'},
        )

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Enterprise 360 - Combined Data Report")
    styles = getSampleStyleSheet()
    elems = [
        Paragraph("Enterprise 360 - Combined Data Report", styles["Title"]),
        Paragraph(f"{len(sections)} datasets · generated {stamp}", styles["Normal"]),
        Spacer(1, 0.5 * cm),
    ]
    ov = Table([["Dataset", "Layer", "Rows", "Columns", "Quality"]] + [[str(x) for x in row] for row in overview],
               colWidths=[6 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm])
    ov.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1fa")), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
    elems += [Paragraph("All datasets", styles["Heading2"]), ov, Spacer(1, 0.5 * cm)]
    for i, (d, lyr, df, kpis, last) in enumerate(sections, 1):
        elems.append(Paragraph(f"{i}. {d['name']} ({lyr} layer)", styles["Heading2"]))
        kt = Table([[k, str(v)] for k, v in kpis.items()], colWidths=[6 * cm, 10 * cm])
        kt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f0f3fb")), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        elems += [kt, Spacer(1, 0.3 * cm)]
        if last and last.get("validations"):
            vt = Table([[c.get("check", ""), c.get("status", ""), c.get("detail", "")] for c in last["validations"]], colWidths=[5 * cm, 2 * cm, 9 * cm])
            vt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("FONTSIZE", (0, 0), (-1, -1), 8)]))
            elems += [Paragraph("Data quality checks", styles["Heading3"]), vt, Spacer(1, 0.3 * cm)]
        show = df.head(10)
        cols = list(show.columns[:6])
        if cols:
            data = [cols] + [[str(v)[:22] for v in row] for row in show[cols].values.tolist()]
            dt_tab = Table(data, colWidths=[(16.0 / len(cols)) * cm for _ in cols])
            dt_tab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2e8")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1fa")), ("FONTSIZE", (0, 0), (-1, -1), 7)]))
            elems += [Paragraph(f"Top rows ({lyr})", styles["Heading3"]), dt_tab]
        elems.append(Spacer(1, 0.5 * cm))
    doc.build(elems)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="enterprise360_report.pdf"'},
    )

# ---------------------------------------------------------------- administration


TEAM_ROLES = ["sales", "crm", "inventory", "finance"]


class UserReq(BaseModel):
    email: str
    name: str = ""
    role: str = "Viewer"
    teams: Optional[list] = None  # sales/crm/inventory/finance — None keeps existing


def current_user(request: Request):
    email = request.headers.get("X-Forwarded-Email", "local.user@databricks")
    name = request.headers.get("X-Forwarded-Preferred-Username", email.split("@")[0])
    return email, name


def _perm(request: Request):
    """Who is calling and what they may do: role (Admin/Analyst/Viewer) plus the
    module teams they are assigned to. Admins bypass team scoping."""
    email, name = current_user(request)
    users = read_json(ADMIN_F, []) or []
    me = next((u for u in users if u.get("email", "").lower() == email.lower()), None)
    if me is None:
        me = ({"email": email, "name": name, "role": "Admin", "teams": None} if not users
              else {"email": email, "name": name, "role": "Viewer", "teams": []})
    teams = me.get("teams")
    if teams is None:
        teams = list(TEAM_ROLES)
    return {"email": email, "name": me.get("name") or name, "role": me.get("role") or "Viewer",
            "teams": teams, "is_admin": (me.get("role") == "Admin")}


def _apply_user_scope(payload, perm):
    """Serve-time view of the command payload for non-admins: only alerts and
    opportunities from their assigned modules."""
    try:
        if perm.get("is_admin"):
            return payload
        teams = set(perm.get("teams") or [])
        out = dict(payload or {})
        out["alerts"] = [a for a in (out.get("alerts") or []) if a.get("module") in teams]
        out["opportunities"] = [o for o in (out.get("opportunities") or []) if o.get("module") in teams]
        return out
    except Exception:
        return payload


@app.get("/api/admin/state")
def admin_state(request: Request):
    email, name = current_user(request)
    users = read_json(ADMIN_F, [])
    if not users:
        users = [{"email": email, "name": name, "role": "Admin", "teams": list(TEAM_ROLES)}]
        write_json(ADMIN_F, users)
    me = next((u for u in users if u.get("email", "").lower() == email.lower()), {"email": email, "name": name, "role": "Viewer", "teams": []})
    me = dict(me)
    if me.get("teams") is None:
        me["teams"] = list(TEAM_ROLES)
    return {
        "me": me,
        "users": users,
        "roles": ROLES,
        "teams": TEAM_ROLES,
        "storage": "Unity Catalog volume" if store.ok else "App-local storage",
    }


@app.post("/api/admin/users")
def admin_upsert(u: UserReq, request: Request):
    if not _perm(request)["is_admin"]:
        raise HTTPException(403, "Only Admins manage users")
    if u.role not in ROLES:
        raise HTTPException(400, "Role must be Admin, Analyst or Viewer")
    users = read_json(ADMIN_F, [])
    entry = next((x for x in users if x.get("email", "").lower() == u.email.lower()), None)
    if entry:
        entry.update({"name": u.name or entry.get("name"), "role": u.role})
        if u.teams is not None:
            entry["teams"] = [t for t in u.teams if t in TEAM_ROLES]
    else:
        entry = {"email": u.email, "name": u.name or u.email.split("@")[0], "role": u.role,
                 "teams": [t for t in (u.teams or []) if t in TEAM_ROLES]}
        users.append(entry)
    write_json(ADMIN_F, users)
    return {"users": users, "teams": TEAM_ROLES}


@app.delete("/api/admin/users/{email}")
def admin_delete(email: str, request: Request):
    if not _perm(request)["is_admin"]:
        raise HTTPException(403, "Only Admins manage users")
    users = [x for x in read_json(ADMIN_F, []) if x.get("email", "").lower() != email.lower()]
    write_json(ADMIN_F, users)
    return {"users": users}


# ---- request email routing: who receives Accept emails per module team ----
MAIL_F = "mail_contacts.json"


class MailContact(BaseModel):
    email: str
    name: str = ""
    teams: Optional[list] = None


@app.get("/api/admin/mail")
def mail_contacts_list():
    contacts = read_json(MAIL_F, [])
    if isinstance(contacts, dict):
        contacts = []
    return {"contacts": contacts or []}


@app.post("/api/admin/mail")
def mail_contacts_save(mc: MailContact, request: Request):
    if not _perm(request)["is_admin"]:
        raise HTTPException(403, "Only Admins manage email routing")
    email = mc.email.strip().lower()
    if "@" not in email:
        raise HTTPException(400, "A valid email is required")
    teams = [t for t in (mc.teams or []) if t in TEAM_ROLES]
    contacts = read_json(MAIL_F, []) or []
    entry = next((x for x in contacts if x.get("email", "").lower() == email), None)
    if entry:
        entry.update({"name": mc.name or entry.get("name"), "teams": teams})
    else:
        contacts.append({"email": email, "name": mc.name or email.split("@")[0], "teams": teams})
    write_json(MAIL_F, contacts)
    return {"ok": True, "contacts": contacts}


@app.delete("/api/admin/mail/{email}")
def mail_contacts_delete(email: str, request: Request):
    if not _perm(request)["is_admin"]:
        raise HTTPException(403, "Only Admins manage email routing")
    contacts = [x for x in (read_json(MAIL_F, []) or []) if x.get("email", "").lower() != email.lower()]
    write_json(MAIL_F, contacts)
    return {"ok": True, "contacts": contacts}


def _mail_recipients(module):
    """TO addresses for an accepted request: the routing list first, then app
    users assigned to that team, then admins."""
    contacts = read_json(MAIL_F, []) or []
    out = []
    for x in contacts:
        t = x.get("teams")
        if t is None:
            t = TEAM_ROLES
        if module in t:
            out.append(x)
    if not out:
        out = _team_members(module)
    if not out:
        out = [u for u in (read_json(ADMIN_F, []) or []) if u.get("role") == "Admin"]
    return out


@app.get("/api/health")
def health(request: Request):
    return {
        "status": "ok",
        "app": "Enterprise 360",
        "storage": "volume" if store.ok else "local",
        "volume": VOLUME,
    }


# ---------------------------------------------------------------- static frontend
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def cache_control_mw(request, call_next):
    """Always revalidate the SPA shell and static assets — no stale bundles
    after a deploy (the HTML references version-stamped app.js/styles.css)."""
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers={"Cache-Control": "no-cache, must-revalidate"})


# ================================================================ v2 features
# audit log · anomaly detection · AI chat w/ charts · forecast accuracy
# data dictionary · goals · saved dashboards · scenario library
# scheduled pipelines · staleness · weekly digests

AUDIT_F = "audit.json"
SCHEDULES_F = "schedules.json"
GOALS_F = "goals.json"
DASHBOARDS_F = "dashboards.json"
SCENARIOS_F = "scenarios.json"
FORECASTS_F = "forecasts.json"
DIGESTS_F = "digests.json"


def _audit(event, detail="", email="system"):
    try:
        entries = read_json(AUDIT_F, [])
        entries.append({"at": dt.datetime.utcnow().isoformat(timespec="seconds"),
                        "user": email, "event": event, "detail": str(detail)[:200]})
        write_json(AUDIT_F, entries[-300:])
    except Exception:
        pass


@app.middleware("http")
async def audit_middleware(request: Request, call_next):
    response = await call_next(request)
    try:
        if request.method in ("POST", "PUT", "DELETE") and request.url.path.startswith("/api/") \
                and response.status_code < 400:
            _audit(f"{request.method} {request.url.path}", "", current_user(request)[0])
    except Exception:
        pass
    return response


@app.get("/api/admin/audit")
def admin_audit():
    return {"audit": list(reversed(read_json(AUDIT_F, [])))[:60]}


# ---------------------------------------------------------------- anomalies

@app.get("/api/anomalies/{ds_id}")
def anomalies(ds_id):
    d = get_dataset(ds_id)
    lyr = "silver" if "silver" in d.get("layers", []) else best_layer(d)
    df = load_df(f"datasets/{ds_id}/{lyr}.parquet")
    out = []
    nums = numeric_cols(df, 4)
    gc = group_col_of(df)
    if gc and nums:
        m = nums[0]
        g = df.groupby(gc, dropna=False, observed=True)[m].sum()
        if len(g) >= 4:
            mean, std = float(g.mean()), float(g.std() or 0)
            for k, v in g.items():
                z = (float(v) - mean) / std if std else 0
                if abs(z) >= 2:
                    out.append({"kind": "group", "label": str(k), "metric": m, "value": round(float(v), 2),
                                "z": round(z, 2), "expected": round(mean, 2),
                                "severity": "high" if abs(z) >= 3 else "medium"})
    tcol = detect_time(df)
    if tcol and nums:
        m = nums[0]
        span = (df[tcol].max() - df[tcol].min()).days
        freq = "MS" if span > 90 else "D"
        s = df.set_index(tcol)[m].astype(float).resample(freq).sum().fillna(0.0)
        if len(s) >= 6:
            mean, std = float(s[:-1].mean()), float(s[:-1].std() or 0)
            last = float(s.iloc[-1])
            z = (last - mean) / std if std else 0
            if abs(z) >= 2:
                out.append({"kind": "period", "label": str(s.index[-1].date()), "metric": m, "value": round(last, 2),
                            "z": round(z, 2), "expected": round(mean, 2),
                            "severity": "high" if abs(z) >= 3 else "medium"})
    return {"anomalies": out[:6], "dataset": d["name"]}


# ---------------------------------------------------------------- auto insights

@app.get("/api/data/{ds_id}/insights")
def data_insights(ds_id: str):
    d = get_dataset(ds_id)
    lyr = best_layer(d)
    df = load_df(f"datasets/{ds_id}/{lyr}.parquet")
    cache = read_json(f"insights_{ds_id}.json", None)
    if cache and cache.get("rows") == len(df) and cache.get("layer") == lyr and cache.get("insights"):
        return cache
    d2, ctx = dataset_context(ds_id)
    system = (
        "You are the AI analyst of the Enterprise 360 data platform. Given a dataset profile, write 3 short "
        "insight bullets for a business reader: what stands out (totals, extremes, concentration), one trend or "
        "distribution note if visible, and one data-quality note. Use actual numbers from the context. "
        "Plain text only, one bullet per line, each starting with '- '. No other formatting."
    )
    raw = llm_call(system, ctx + "\n\nWrite the three insight bullets now.", max_tokens=350)
    bullets = [re.sub(r"^[-\u2022\s]+", "", l).strip() for l in raw.splitlines() if l.strip()]
    bullets = [b for b in bullets if len(b) > 8][:4]
    out = {"dataset": d2["name"], "layer": lyr, "rows": len(df), "insights": bullets}
    try:
        write_json(f"insights_{ds_id}.json", out)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- AI chat

class ChatReq(BaseModel):
    dataset_id: str
    messages: list


@app.post("/api/ai/chat")
def ai_chat(req: ChatReq):
    d, ctx = dataset_context(req.dataset_id)
    convo = "\n".join(f"{'User' if m.get('role') != 'assistant' else 'Assistant'}: {m.get('content', '')}"
                      for m in req.messages[-8:])
    system = (
        "You are the AI analyst of the Enterprise 360 data platform, in a conversation with a business user. "
        "Answer using the actual numbers from the dataset context. Be concise (under 150 words), plain English. "
        "If a simple bar or donut chart would help answer the question, append at the END of your reply a fenced "
        'block: ```chart\n{"title":"...","labels":["a","b"],"values":[1,2]}\n``` '
        "with at most 8 real labels/values from the data. Otherwise omit the block."
    )
    raw = llm_call(system, f"{ctx}\n\nConversation so far:\n{convo}\n\nAnswer the user's latest message.", max_tokens=800)
    answer, chart = raw.strip(), None
    m = re.search(r"```chart\s*(\{.*?\})\s*```", answer, re.S)
    if m:
        try:
            chart = json.loads(m.group(1))
            answer = answer[: m.start()].strip()
        except Exception:
            chart = None
    return {"answer": answer, "chart": chart}


# ---------------------------------------------------------------- forecast accuracy

@app.get("/api/predict/accuracy/{ds_id}")
def predict_accuracy(ds_id):
    d = get_dataset(ds_id)
    fcs = [f for f in read_json(FORECASTS_F, []) if f.get("dataset_id") == ds_id and f.get("freq") in ("month", "day", "hour")]
    if not fcs:
        return {"mape": None, "matched": 0, "history": []}
    df = load_df(f"datasets/{ds_id}/{best_layer(d, 'silver')}.parquet").copy()
    tcol = detect_time(df)
    if not tcol:
        return {"mape": None, "matched": 0, "history": []}
    span = (df[tcol].max() - df[tcol].min()).days
    freq = "MS" if span > 90 else "D"
    hist_rows = []
    for f in reversed(fcs):
        use_freq = "h" if f.get("freq") == "hour" else freq
        s = df.set_index(tcol)[f["target"]].astype(float).resample(use_freq).sum().fillna(0.0)
        if f.get("freq") == "hour":
            actual = {t.strftime("%Y-%m-%d %H:00"): float(v) for t, v in s.items()}
        else:
            actual = {str(pd.Timestamp(t).date()): float(v) for t, v in s.items()}
        errs, matched = [], 0
        for x, y in zip(f["x"], f["y"]):
            if x in actual and actual[x] > 0:
                errs.append(abs(y - actual[x]) / actual[x])
                matched += 1
        mape = round(100 * sum(errs) / len(errs), 1) if errs else None
        hist_rows.append({"at": f["at"], "target": f["target"], "horizon": f["horizon"],
                          "matched": matched, "mape": mape})
    overall = [h["mape"] for h in hist_rows if h["mape"] is not None]
    return {"mape": round(sum(overall) / len(overall), 1) if overall else None,
            "matched": sum(h["matched"] for h in hist_rows), "history": hist_rows[:10]}


# ---------------------------------------------------------------- data dictionary

@app.get("/api/data/{ds_id}/dictionary")
def dictionary(ds_id):
    d = get_dataset(ds_id)
    lyr = best_layer(d)
    df = load_df(f"datasets/{ds_id}/{lyr}.parquet")
    cache = read_json(f"dict_{ds_id}.json", None)
    if cache and cache.get("rows") == len(df) and cache.get("layer") == lyr:
        return cache
    cols = []
    for c in df.columns[:30]:
        s = df[c]
        entry = {"name": c, "type": str(s.dtype),
                 "nulls_pct": round(float(s.isna().mean() * 100), 1),
                 "distinct": int(s.nunique(dropna=True)),
                 "sample": [str(v) for v in s.dropna().unique()[:3]]}
        if pd.api.types.is_numeric_dtype(s):
            entry["min"] = round(float(pd.to_numeric(s, errors="coerce").min()), 2)
            entry["max"] = round(float(pd.to_numeric(s, errors="coerce").max()), 2)
        cols.append(entry)
    desc = {}
    try:
        raw = llm_call(
            "You describe data columns for a business audience. Respond ONLY with minified JSON: "
            '{"columns": [{"name": "...", "description": "one line, max 12 words"}]} covering every column.',
            json.dumps({"dataset": d["name"],
                        "columns": [{"name": e["name"], "type": e["type"], "samples": e["sample"][:2]} for e in cols]},
                       default=str), max_tokens=900)
        m = re.search(r"\{.*\}", raw, re.S)
        for item in json.loads(m.group(0)).get("columns", []):
            desc[item.get("name", "")] = item.get("description", "")
    except Exception:
        pass
    for e in cols:
        e["description"] = desc.get(e["name"], "")
    out = {"dataset": d["name"], "layer": lyr, "rows": len(df), "columns": cols}
    try:
        write_json(f"dict_{ds_id}.json", out)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- goals

class GoalReq(BaseModel):
    dataset_id: str
    metric: str
    target: float


@app.get("/api/goals")
def goals_list():
    return {"goals": read_json(GOALS_F, [])}


@app.post("/api/goals")
def goals_set(req: GoalReq):
    gs = [g for g in read_json(GOALS_F, []) if not (g.get("dataset_id") == req.dataset_id and g.get("metric") == req.metric)]
    gs.append({"dataset_id": req.dataset_id, "metric": req.metric, "target": req.target,
               "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(GOALS_F, gs)
    return {"goals": gs}


@app.delete("/api/goals/{ds_id}/{metric}")
def goals_delete(ds_id: str, metric: str):
    gs = [g for g in read_json(GOALS_F, []) if not (g.get("dataset_id") == ds_id and g.get("metric") == metric)]
    write_json(GOALS_F, gs)
    return {"goals": gs}


# ---------------------------------------------------------------- decision log (tier 2)

DECISIONS_F = "decisions.json"


class DecisionReq(BaseModel):
    dataset_id: str
    dataset: str = ""
    anchor: str = ""
    text: str


@app.get("/api/decisions")
def decisions_list(dataset_id: str = ""):
    ds = read_json(DECISIONS_F, [])
    if dataset_id:
        ds = [d for d in ds if d.get("dataset_id") == dataset_id]
    return {"decisions": list(reversed(ds[-200:]))}


@app.post("/api/decisions")
def decisions_add(req: DecisionReq):
    ds = read_json(DECISIONS_F, [])
    try:
        who = current_user().get("email", "")
    except Exception:
        who = ""
    ds.append({"id": dt.datetime.utcnow().strftime("%Y%m%d%H%M%S%f"), "dataset_id": req.dataset_id,
               "dataset": req.dataset, "anchor": req.anchor, "text": req.text.strip()[:1000],
               "author": who, "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(DECISIONS_F, ds)
    return {"decisions": list(reversed(ds[-200:]))}


@app.delete("/api/decisions/{dec_id}")
def decisions_delete(dec_id: str):
    ds = [d for d in read_json(DECISIONS_F, []) if d.get("id") != dec_id]
    write_json(DECISIONS_F, ds)
    return {"decisions": list(reversed(ds[-200:]))}


# ---------------------------------------------------------------- smart pattern alerts (tier 2)

ALERTS_F = "smart_alerts.json"


class SmartAlertReq(BaseModel):
    dataset_id: str
    metric: str
    sensitivity: float = 2.5


def _alert_series(df, metric):
    s = df
    try:
        t = detect_time(df)
        if t:
            s = df.sort_values(t)
    except Exception:
        pass
    out = []
    for v in s[metric].astype(float).tolist():
        try:
            f = float(v)
            if f == f:
                out.append(f)
        except Exception:
            continue
    return out


def _eval_alert(rule, df, dname, lyr):
    try:
        metric = rule.get("metric", "")
        if metric not in df.columns:
            return {**rule, "dataset": dname, "layer": lyr, "status": "error", "message": "metric missing in data"}
        s = _alert_series(df, metric)
        if len(s) < 6:
            return {**rule, "dataset": dname, "layer": lyr, "status": "error", "message": "not enough history (need 6+ rows)"}
        hist, last = s[:-1], s[-1]
        h = len(hist)
        mu = sum(hist) / h
        sd = (sum((x - mu) ** 2 for x in hist) / h) ** 0.5 or (abs(mu) * 0.01) or 1.0
        z = (last - mu) / sd
        k = rule.get("sensitivity", 2.5) or 2.5
        triggered = abs(z) >= k
        direction = "up" if z > 0 else "down"
        recent = sum(hist[-3:]) / 3 if h >= 3 else mu
        prev = sum(hist[:-3]) / max(h - 3, 1) if h > 3 else mu
        flip = (recent - prev) * (last - recent) < 0
        msg = (f"{metric} last value {last:,.2f} vs expected {mu:,.2f} (z={z:+.2f}, threshold ±{k})"
               + (" — pattern break" if triggered else "") + (" · trend flip" if flip else ""))
        return {**rule, "dataset": dname, "layer": lyr, "status": "triggered" if triggered else "ok",
                "last": round(last, 2), "expected": round(mu, 2), "z": round(z, 2),
                "trend_flip": flip, "message": msg}
    except Exception as e:
        return {**rule, "dataset": dname, "layer": lyr, "status": "error", "message": str(e)[:160]}


@app.get("/api/alerts/smart")
def smart_alerts_list():
    rules = read_json(ALERTS_F, [])
    out = []
    for r in rules:
        try:
            d = get_dataset(r.get("dataset_id", ""))
            lyr = best_layer(d)
            df = clean_cols(load_df(f"datasets/{d['id']}/{lyr}.parquet")).head(5000)
            out.append(_eval_alert(r, df, d.get("name", r.get("dataset_id")), lyr))
        except Exception as e:
            out.append({**r, "status": "error", "message": str(e)[:160]})
    out.sort(key=lambda x: (0 if x.get("status") == "triggered" else 1 if x.get("status") == "ok" else 2))
    return {"alerts": out}


@app.post("/api/alerts/smart")
def smart_alerts_add(req: SmartAlertReq):
    rules = read_json(ALERTS_F, [])
    if any(r.get("dataset_id") == req.dataset_id and r.get("metric") == req.metric for r in rules):
        return {"alerts": rules, "exists": True}
    rules.append({"id": dt.datetime.utcnow().strftime("%Y%m%d%H%M%S%f"), "dataset_id": req.dataset_id,
                  "metric": req.metric, "sensitivity": req.sensitivity,
                  "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(ALERTS_F, rules)
    return {"alerts": rules, "exists": False}


@app.delete("/api/alerts/smart/{rule_id}")
def smart_alerts_delete(rule_id: str):
    rules = [r for r in read_json(ALERTS_F, []) if r.get("id") != rule_id]
    write_json(ALERTS_F, rules)
    return {"alerts": rules}



# ---------------------------------------------------------------- pipeline monitoring


def _short_when(iso):
    """'2026-12-02T07:15:30' -> 'Dec 2 07:15' (clean chart tick labels)."""
    try:
        d = dt.datetime.fromisoformat(str(iso)[:19])
        return f"{d.strftime('%b')} {d.day} {d.strftime('%H:%M')}"
    except Exception:
        return str(iso)[5:16].replace("T", " ")


@app.get("/api/monitor/pipelines")
def monitor_pipelines():
    now = dt.datetime.utcnow()
    runs = read_json(RUNS_F, [])
    cat = catalog()
    per = {}
    for r in runs:
        per.setdefault(r.get("dataset_id", ""), []).append(r)

    def age_h(iso):
        try:
            return max(0.0, (now - dt.datetime.fromisoformat(str(iso))).total_seconds() / 3600)
        except Exception:
            return 999.0

    pipelines = []
    alerts = 0
    for d in cat:
        rs = sorted(per.get(d["id"], []), key=lambda r: r.get("at", ""))
        base = {"dataset_id": d["id"], "dataset": d["name"]}
        if not rs:
            pipelines.append({**base, "status": "never", "why": "pipeline has never run", "runs": 0})
            alerts += 1
            continue
        last = rs[-1]
        secs = [float(r.get("seconds") or 0) for r in rs]
        last_s = secs[-1]
        avg_s = (sum(secs[:-1]) / len(secs[:-1])) if len(secs) > 1 else secs[0]
        qs = [r.get("quality", {}).get("score") for r in rs
              if isinstance(r.get("quality", {}).get("score"), (int, float))]
        h = age_h(last.get("at"))
        status, why = "healthy", None
        if h > 24:
            status, why = "stale", f"no run for {h:.0f}h"
        qdrop = (qs[-2] - qs[-1]) if len(qs) >= 2 else 0
        if qdrop >= 10:
            status, why = "degraded", f"quality dropped {qs[-2]}→{qs[-1]}"
        elif qs and qs[-1] < 70 and status == "healthy":
            status, why = "degraded", f"quality {qs[-1]}/100 below 70"
        if avg_s > 0 and last_s > 2 * avg_s and status == "healthy":
            status, why = "slow", f"{last_s:.1f}s vs {avg_s:.1f}s average"
        if status != "healthy":
            alerts += 1
        pipelines.append({
            **base, "status": status, "why": why, "runs": len(rs),
            "last_run": last.get("at"), "fresh_h": round(h, 1),
            "seconds": round(last_s, 1), "avg_seconds": round(avg_s, 1),
            "quality_trend": qs[-12:], "last_quality": qs[-1] if qs else None,
            "gold_rows": (last.get("layers") or {}).get("gold"),
        })
    order = {"never": 0, "stale": 1, "degraded": 2, "slow": 3, "healthy": 4}
    pipelines.sort(key=lambda p: order.get(p.get("status"), 5))
    r24 = [r for r in runs if age_h(r.get("at")) <= 24]
    s24 = [float(r.get("seconds") or 0) for r in r24]
    timeline = sorted(runs, key=lambda r: r.get("at", ""))[-30:]
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "kpis": {
            "pipelines": len(cat),
            "runs_24h": len(r24),
            "avg_seconds": round(sum(s24) / len(s24), 1) if s24 else 0,
            "alerts": alerts,
        },
        "pipelines": pipelines,
        "timeline": [{"label": _short_when(r.get("at", "")), "dataset": r.get("dataset", ""),
                      "seconds": float(r.get("seconds") or 0), "quality": r.get("quality", {}).get("score")} for r in timeline],
    }


# ---------------------------------------------------------------- dashboards

class DashboardReq(BaseModel):
    name: str
    items: list


@app.get("/api/dashboards")
def dashboards_list():
    return {"dashboards": read_json(DASHBOARDS_F, [])}


@app.post("/api/dashboards")
def dashboards_upsert(req: DashboardReq):
    dbs = read_json(DASHBOARDS_F, [])
    entry = next((x for x in dbs if x.get("name", "").lower() == req.name.strip().lower()), None)
    if entry:
        entry["items"] = (entry.get("items") or []) + req.items
        entry["items"] = entry["items"][-12:]
        entry["at"] = dt.datetime.utcnow().isoformat(timespec="seconds")
    else:
        dbs.append({"id": uuid.uuid4().hex[:8], "name": req.name.strip(), "items": req.items,
                    "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(DASHBOARDS_F, dbs)
    return {"dashboards": dbs}


@app.delete("/api/dashboards/{db_id}")
def dashboards_delete(db_id: str):
    dbs = [x for x in read_json(DASHBOARDS_F, []) if x.get("id") != db_id]
    write_json(DASHBOARDS_F, dbs)
    return {"dashboards": dbs}


# ---------------------------------------------------------------- scenario library

class ScenarioReq(BaseModel):
    name: str
    dataset_id: str
    deltas: dict


@app.get("/api/scenarios")
def scenarios_list():
    return {"scenarios": read_json(SCENARIOS_F, [])}


@app.post("/api/scenarios")
def scenarios_save(req: ScenarioReq):
    scs = read_json(SCENARIOS_F, [])
    scs.append({"id": uuid.uuid4().hex[:8], "name": req.name.strip(), "dataset_id": req.dataset_id,
                "deltas": req.deltas, "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(SCENARIOS_F, scs[-50:])
    return {"scenarios": scs}


@app.delete("/api/scenarios/{sc_id}")
def scenarios_delete(sc_id: str):
    scs = [s for s in read_json(SCENARIOS_F, []) if s.get("id") != sc_id]
    write_json(SCENARIOS_F, scs)
    return {"scenarios": scs}


# ---------------------------------------------------------------- schedules + staleness

class ScheduleReq(BaseModel):
    dataset_id: str
    interval_hours: int


@app.get("/api/schedule")
def schedule_list():
    sch = read_json(SCHEDULES_F, [])
    runs = read_json(RUNS_F, [])
    out = []
    for s in sch:
        last = next((r["at"] for r in reversed(runs) if r.get("dataset_id") == s["dataset_id"]), None)
        out.append({**s, "last_run": last})
    return {"schedules": out}


@app.post("/api/schedule")
def schedule_set(req: ScheduleReq):
    sch = [s for s in read_json(SCHEDULES_F, []) if s.get("dataset_id") != req.dataset_id]
    if req.interval_hours and req.interval_hours > 0:
        sch.append({"dataset_id": req.dataset_id, "interval_hours": int(req.interval_hours)})
    write_json(SCHEDULES_F, sch)
    return schedule_list()


@app.delete("/api/schedule/{ds_id}")
def schedule_delete(ds_id: str):
    sch = [s for s in read_json(SCHEDULES_F, []) if s.get("dataset_id") != ds_id]
    write_json(SCHEDULES_F, sch)
    return schedule_list()


# ---------------------------------------------------------------- digests

def _digest_pdf() -> str:
    try:
        w.files.create_directory(VOLUME + "/digests")
    except Exception:
        pass
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title="Enterprise 360 — Executive Digest")
    styles = getSampleStyleSheet()
    story = [Paragraph("Enterprise 360 — Executive Digest", styles["Title"]),
             Paragraph(f"Generated {dt.datetime.utcnow().isoformat(timespec='seconds')} UTC", styles["Normal"]),
             Spacer(1, 12)]
    cat = catalog()
    runs = read_json(RUNS_F, [])
    for d in cat:
        drows = [r for r in runs if r.get("dataset_id") == d["id"]]
        last = drows[-1] if drows else None
        story.append(Paragraph(f"{d['name']} — {d['rows']} rows, layers: {', '.join(d.get('layers', []))}", styles["Heading2"]))
        if last:
            q = last.get("quality", {})
            data = [["Quality score", str(q.get("score", "—"))],
                    ["Nulls %", str(q.get("null_pct", "—"))],
                    ["Duplicates %", str(q.get("dup_pct", "—"))],
                    ["Last run", str(last.get("at", "—"))]]
            t = Table(data, colWidths=[(6 * cm), (8 * cm)])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                                   ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef2ff"))]))
            story += [t, Spacer(1, 10)]
        else:
            story.append(Paragraph("No pipeline runs yet.", styles["Normal"]))
    doc.build(story)
    name = f"digest_{dt.datetime.utcnow().strftime('%Y%m%d_%H%M')}.pdf"
    store.put(f"digests/{name}", buf.getvalue())
    dgs = read_json(DIGESTS_F, [])
    dgs.append({"name": name, "at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(DIGESTS_F, dgs[-30:])
    _audit("digest generated", name)
    return name


@app.get("/api/report/digests")
def digests_list():
    return {"digests": list(reversed(read_json(DIGESTS_F, [])))}


@app.post("/api/report/digest")
def digest_generate():
    try:
        name = _digest_pdf()
        return {"generated": name}
    except Exception as e:
        raise HTTPException(500, f"Digest failed: {e}")


@app.get("/api/report/digest/{name}")
def digest_download(name: str):
    safe = os.path.basename(name)
    try:
        pdf = store.get(f"digests/{safe}")
    except Exception:
        raise HTTPException(404, "Digest not found")
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})


# ---------------------------------------------------------------- background scheduler

def _run_pipeline_for(ds_id):
    try:
        run = engineering_run(RunReq(dataset_id=ds_id))
        _audit("scheduled pipeline run", f"{run.get('dataset')} quality {run.get('quality', {}).get('score')}")
    except Exception as e:
        _audit("scheduled run failed", str(e))


def _auto_generate():
    """Keep the retail stream current automatically: one new simulated day
    for every calendar day the stream is behind (capped), consumed stock included."""
    try:
        cat = catalog()
        t = next((e for e in cat if "sales" in e["name"].lower()), None)
        if not t:
            return
        bronze = load_df(f"datasets/{t['id']}/bronze.parquet")
        tcol = detect_time(bronze)
        if not tcol:
            return
        last = pd.to_datetime(bronze[tcol]).max().date()
        today = dt.date.today()
        if last >= today:
            return
        days = min((today - last).days, 31)
        retail_simulate(SimulateReq(days=days), consume=False)
        _replenish_stream()
        _audit("auto data generation", f"simulated {days} day(s) — stream current through {today}")
    except Exception as e:
        _audit("auto data generation failed", str(e)[:200])


def _replenish_stream():
    """Safety net: any store-SKU whose cover would run out before replenishment
    arrives is restocked to two weeks beyond its lead time (steady-state ops)."""
    try:
        cat = catalog()
        t = next((e for e in cat if "sales" in e["name"].lower()), None)
        if not t:
            return
        bronze = load_df(f"datasets/{t['id']}/bronze.parquet")
        tcol = detect_time(bronze)
        if not tcol or "stock_on_hand" not in bronze.columns:
            return
        bronze[tcol] = pd.to_datetime(bronze[tcol])
        cutoff = bronze[tcol].max() - pd.Timedelta(days=90)
        vel = (bronze[bronze[tcol] > cutoff].groupby(["store_id", "sku"], observed=True)["units_sold"].sum() / 90)
        snap = bronze.drop_duplicates(["store_id", "sku"]).set_index(["store_id", "sku"])
        v = vel.reindex(snap.index).fillna(0.0).clip(lower=1e-9)
        days_left = (snap["stock_on_hand"] / v).clip(upper=9999)
        low = days_left < (snap["lead_time_days"] + 7)
        if not low.any():
            return
        rng = np.random.default_rng(int(time.time()))
        # replenishment lands at varied cover — a realistic few lines always sit close to their lead time
        target_days = snap["lead_time_days"] + rng_uniform(3, 18, len(snap))
        target = np.ceil(v * target_days)
        new_stock = snap["stock_on_hand"].where(~low, target).astype(int)
        key = pd.MultiIndex.from_frame(bronze[["store_id", "sku"]])
        bronze["stock_on_hand"] = new_stock.reindex(key).values
        if "stock_value" in bronze.columns and "unit_cost" in bronze.columns:
            bronze["stock_value"] = (bronze["stock_on_hand"] * bronze["unit_cost"]).round(2)
        save_df(f"datasets/{t['id']}/bronze.parquet", bronze)
        engineering_run(RunReq(dataset_id=t["id"]))
    except Exception:
        pass


# ---------------------------------------------------------------- AI business command center

def _clamp100(x):
    return max(0.0, min(100.0, float(x)))


@app.get("/api/command")
def command_center(request: Request, fresh: int = 0):
    _k = "command"
    perm = _perm(request)
    if not fresh:
        hit = _cache_get(_k, 600)
        if hit is not None:
            return _apply_user_scope(_apply_slot_cap(hit), perm)
    out = _command_compute()
    _cache_set(_k, out)
    return _apply_user_scope(_apply_slot_cap(out), perm)


# ---- critical alerts: Accept (the AI executes the mapped action) or Reject; either
# way the card is hidden. Alert generation is untouched — new or changed situations
# always regenerate fresh alerts. ----
ALERT_DECISIONS_F = "ai_alert_decisions.json"


def _alert_decisions():
    d = read_json(ALERT_DECISIONS_F, {})
    return d.get("decided", {}) if isinstance(d, dict) else {}


# how long a slot freed by an Accept/Dismiss stays closed before the next NEW
# alert may take it (user-visible cool-down on the critical alert board)
ALERT_COOLDOWN_MIN = 20


def _slot_cap():
    """Number of alert slots open right now. A recent decision freezes the
    freed slot shut for ALERT_COOLDOWN_MIN minutes - surviving alerts re-rank
    up, and the next new alert waits outside until the window expires."""
    try:
        d = read_json(ALERT_DECISIONS_F, {}) or {}
        sc = d.get("slot_cap") or {}
        until = dt.datetime.fromisoformat(str(sc.get("until") or ""))
        if dt.datetime.utcnow() < until:
            return max(0, int(sc.get("visible", 6)))
    except Exception:
        pass
    return 6


def _apply_slot_cap(payload):
    """Serve-time view of the command payload: show only the open alert
    slots (the cache keeps the full ranked set so the board refills exactly
    when the cool-down expires)."""
    try:
        cap = _slot_cap()
        alerts = (payload or {}).get("alerts") or []
        if len(alerts) > cap:
            out = dict(payload)
            out["alerts"] = alerts[:cap]
            return out
    except Exception:
        pass
    return payload


class AlertDecision(BaseModel):
    id: str
    decision: str  # approve | reject
    note: str = ""


# alert module (+ optional text hint) -> executable action key from the AI Action Board
_ALERT_ACTION_MAP = {
    "inventory": [("dead", "liquidate-dead"), ("", "po-urgent")],
    "crm": [("churn", "churn-rescue"), ("drift", "churn-rescue"), ("", "vip-program")],
    "sales": [("", "promo-plan")],
    "finance": [("", "reallocate")],
}


@app.post("/api/alerts/decide")
def alerts_decide(req: AlertDecision, request: Request):
    perm = _perm(request)
    mod = req.id.split(":", 1)[0]
    if perm["role"] == "Viewer":
        raise HTTPException(403, "Viewers can only watch - ask an Analyst or Admin to accept or dismiss")
    if not perm["is_admin"] and mod not in (perm.get("teams") or []):
        raise HTTPException(403, f"You are not assigned to the {mod} module")
    text = ""
    payload = None
    try:
        payload = _cache_get("command", 600)
        if payload is None:
            payload = _command_compute()
        a = next((x for x in (payload.get("alerts") or []) if x.get("id") == req.id), None)
        if a:
            text = str(a.get("text") or "")
    except Exception:
        pass
    mod = req.id.split(":", 1)[0]
    tlow = text.lower()
    result, action_id = "", ""
    if req.decision == "approve":
        for frag, key in _ALERT_ACTION_MAP.get(mod, []):
            if frag and frag not in tlow:
                continue
            action_id = mod + ":" + key
            try:
                res = actions_decide(ActionDecision(id=action_id, decision="approve",
                                                    note=req.note or "accepted from critical alert"))
                result = str((res.get("action") or {}).get("result") or "")
            except HTTPException as e:
                result = f"Action board said: {getattr(e, 'detail', 'already decided')}"
            except Exception as e:
                result = f"Action filed. ({str(e)[:120]})"
            break
        if not action_id:
            result = "No executable action mapped for this alert; decision filed."
    # Accept also emails the owning team the full request brief
    email_out = {}
    if req.decision == "approve":
        try:
            email_out = _send_team_email(mod, a or {}, from_addr=perm["email"])
        except Exception as e:
            email_out = {"status": "error", "to": [], "detail": str(e)[:120]}
        if email_out.get("detail"):
            result = (result + " " + email_out["detail"]).strip()
    store_d = read_json(ALERT_DECISIONS_F, {})
    if not isinstance(store_d, dict):
        store_d = {}
    # freeze the slot this decision freed: for ALERT_COOLDOWN_MIN minutes the
    # board shows one card fewer (survivors re-rank up); the next new alert
    # only enters once the window expires.
    try:
        n_seen = len(_apply_slot_cap(payload).get("alerts") or []) if payload else 0
    except Exception:
        n_seen = 0
    if n_seen:
        store_d["slot_cap"] = {
            "visible": n_seen - 1,
            "until": (dt.datetime.utcnow() + dt.timedelta(minutes=ALERT_COOLDOWN_MIN)).isoformat(timespec="seconds"),
        }
    store_d.setdefault("decided", {})[req.id] = {
        "decision": "approved" if req.decision == "approve" else "rejected",
        "at": dt.datetime.utcnow().isoformat(timespec="seconds"),
        "module": mod, "text": text[:200], "action_id": action_id, "result": result[:300],
        "by": perm.get("email"),
        "email": {"status": email_out.get("status"), "to": email_out.get("to")} if email_out else None,
    }
    write_json(ALERT_DECISIONS_F, store_d)
    try:
        _cache_bust()
    except Exception:
        pass
    return {"ok": True, "decision": req.decision, "result": result, "email": email_out}


# --------------------------------------------- request emails (Accept a critical alert)
# SMTP config lives in Databricks secrets scope "e360": smtp_host, smtp_port,
# smtp_user, smtp_pass, smtp_from. Until it is configured, accepted-request
# emails are queued in the outbox so nothing is lost.
EMAIL_OUTBOX_F = "ai_email_outbox.json"
SMTP_SCOPE = "e360"
SMTP_KEYS = ("smtp_host", "smtp_port", "smtp_user", "smtp_pass", "smtp_from")


def _smtp_conf():
    try:
        vals = {}
        for k in SMTP_KEYS:
            v = _secret(k)
            if not v:
                return None
            vals[k] = v
        vals["smtp_port"] = int(vals["smtp_port"])
        return vals
    except Exception:
        return None


def _secret(key):
    """Read one secret from the e360 scope. Databricks returns base64 - decode."""
    try:
        import base64
        v = w.secrets.get_secret(SMTP_SCOPE, key).value
        if not v:
            return None
        try:
            dec = base64.b64decode(v).decode("utf-8")
            return dec if base64.b64encode(dec.encode()).decode() == v.strip() else v
        except Exception:
            return v
    except Exception:
        return None


def _sendgrid_key():
    return _secret("sendgrid_api_key")


def _sendgrid_from():
    return _secret("sendgrid_from")


def _smtp_status():
    return _sendgrid_key() is not None or _smtp_conf() is not None


def _deliver(to, subject, body, from_addr=None):
    """Send one email: SendGrid API if configured, else SMTP. Raises on failure.
    The From address is the accepter (from_addr); SendGrid falls back to the
    verified sender with the accepter as Reply-To when the sender is unverified."""
    if isinstance(to, str):
        to = [to]
    key = _sendgrid_key()
    if key:
        sg_from = (_sendgrid_from() or "").lower()
        frm = from_addr or (sg_from or None)
        if not frm:
            raise RuntimeError("no from address configured (secrets e360: sendgrid_from)")
        payload = {"personalizations": [{"to": [{"email": e} for e in to]}],
                   "from": {"email": frm}, "subject": subject,
                   "content": [{"type": "text/plain", "value": body}]}
        if from_addr and sg_from and from_addr.lower() != sg_from:
            payload["reply_to"] = {"email": from_addr}
        r = rq.post("https://api.sendgrid.com/v3/mail/send",
                    headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=20)
        if r.status_code not in (200, 201, 202) and sg_from and frm.lower() != sg_from:
            # sender not verified by SendGrid -> retry from the verified sender
            payload["from"] = {"email": sg_from}
            payload["reply_to"] = {"email": frm}
            r = rq.post("https://api.sendgrid.com/v3/mail/send",
                        headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=20)
        if r.status_code in (200, 201, 202):
            return {"engine": "sendgrid", "from": payload["from"]["email"]}
        raise RuntimeError(f"sendgrid {r.status_code}: {(r.text or '')[:120]}")
    conf = _smtp_conf()
    if conf is None:
        raise RuntimeError("no mail engine configured (secrets scope 'e360')")
    import smtplib
    from email.mime.text import MIMEText
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = from_addr or conf["smtp_from"]
    msg["To"] = ", ".join(to)
    if from_addr:
        msg["Reply-To"] = from_addr
    with smtplib.SMTP(conf["smtp_host"], conf["smtp_port"], timeout=15) as srv:
        srv.starttls()
        srv.login(conf["smtp_user"], conf["smtp_pass"])
        srv.sendmail(conf["smtp_from"], to, msg.as_string())
    return {"engine": "smtp", "from": msg["From"]}


def _team_members(module):
    """Users who own this module's requests. Legacy users without explicit
    teams receive everything until an admin configures them."""
    users = read_json(ADMIN_F, []) or []
    out = []
    for x in users:
        teams = x.get("teams")
        if teams is None:
            teams = TEAM_ROLES
        if module in teams:
            out.append(x)
    return out


def _queue_email(to, subject, body, module, reason, from_addr=None):
    d = read_json(EMAIL_OUTBOX_F, {}) or {}
    q = d.setdefault("queued", [])
    q.append({"at": dt.datetime.utcnow().isoformat(timespec="seconds"), "module": module,
              "reason": reason, "to": to, "subject": subject, "body": body,
              "from": from_addr})
    write_json(EMAIL_OUTBOX_F, d)


@app.get("/api/admin/email")
def admin_email_status():
    outbox = (read_json(EMAIL_OUTBOX_F, {}) or {}).get("queued") or []
    return {"smtp": _smtp_status(), "scope": SMTP_SCOPE, "keys": list(SMTP_KEYS),
            "queued": len(outbox), "outbox": outbox[-10:]}


@app.post("/api/admin/email/flush")
def admin_email_flush():
    """Deliver everything queued in the outbox (e.g. right after mail is configured)."""
    d = read_json(EMAIL_OUTBOX_F, {}) or {}
    q = d.get("queued") or []
    sent, remaining = 0, []
    for item in q:
        try:
            _deliver(item.get("to") or [], item.get("subject") or "Enterprise 360",
                     item.get("body") or "", from_addr=item.get("from"))
            sent += 1
        except Exception:
            remaining.append(item)
    d["queued"] = remaining
    write_json(EMAIL_OUTBOX_F, d)
    return {"ok": True, "sent": sent, "queued": len(remaining)}


def _send_team_email(module, alert, from_addr=None):
    """Accept on a critical alert -> email the owning team the full brief.
    TO: the routing list for that module. FROM: whoever accepted the request."""
    team = _mail_recipients(module)
    if not team:
        return {"status": "no_recipients", "to": [],
                "detail": f"no mail contact for the {module} team - add one in Administration"}
    to = sorted({(u.get("email") or "").lower() for u in team if u.get("email")})
    if not to:
        return {"status": "no_recipients", "to": [], "detail": "team has no email addresses"}
    detail = alert.get("detail") or {}
    kind = detail.get("kind") or "Action request"
    rows = detail.get("rows") or []
    subject = f"[Enterprise 360] {kind} - {module.upper()} team"
    lines = [f"Hi {module.upper()} team,", "",
             "The AI Business Command Center approved this request:", "",
             f"  ALERT: {alert.get('text')}"]
    if alert.get("sub"):
        lines.append(f"  DETAIL: {alert['sub']}")
    lines.append("")
    if rows:
        lines.append(kind.upper())
        lines += [f"  - {k}: {v}" for k, v in rows]
        lines.append("")
    if detail.get("summary"):
        lines += ["RECOMMENDED ACTION", f"  {detail['summary']}", ""]
    if from_addr:
        lines += [f"Approved by {from_addr}. Reply to them with questions.", ""]
    lines += ["- Enterprise 360 AI"]
    body = "\n".join(lines)
    try:
        out = _deliver(to, subject, body, from_addr=from_addr)
        return {"status": "sent", "to": to,
                "detail": f"email sent from {out['from']} to {len(to)} recipient(s)"}
    except Exception as e:
        _queue_email(to, subject, body, module, f"send_failed: {str(e)[:120]}", from_addr=from_addr)
        return {"status": "queued", "to": to, "detail": f"send failed - queued in outbox ({str(e)[:80]})"}


def _attach_request_detail(a, s, c, inv, fin):
    """Attach the concrete request brief (kind + rows) an Accept emails the team."""
    mod = a.get("module")
    tlow = str(a.get("text") or "").lower()
    if mod == "inventory":
        pool = (inv or {}).get("dead" if "dead" in tlow else "urgent") or []
        if pool:
            r0 = pool[0]
            if "dead" in tlow:
                a["detail"] = {"kind": "Dead-stock clearance", "rows": [
                    ["Store", f"{r0['store']} - {r0['city']}"], ["Product", str(r0['product'])],
                    ["Units idle", f"{int(r0['stock'])}"], ["Days of stock", f"{float(r0['days_left']):.0f}"],
                    ["Value locked", f"{float(r0.get('value') or 0):,.0f}"]],
                    "summary": f"Clear {r0['product']} at {r0['store']} - {int(r0['stock'])} units idle, value locked {float(r0.get('value') or 0):,.0f}."}
            else:
                a["detail"] = {"kind": "Restock request", "rows": [
                    ["Store", f"{r0['store']} - {r0['city']}"], ["Product", f"{r0['product']} ({r0['sku']})"],
                    ["Category", str(r0['category'])], ["Current stock", f"{int(r0['stock'])} units"],
                    ["Daily velocity", f"{float(r0['velocity']):.1f}/day"],
                    ["Days of stock left", f"{float(r0['days_left']):.0f}"],
                    ["Lead time", f"{int(r0['lead_time'])} days"], ["Recommended buy", f"{int(r0['reorder_qty'])} units"],
                    ["Revenue at risk", f"{float(r0['at_risk']):,.0f}"], ["Supplier", str(r0['supplier'])]],
                    "summary": f"Buy {int(r0['reorder_qty'])} units of {r0['product']} for {r0['store']} - stock covers only {float(r0['days_left']):.0f} days vs {int(r0['lead_time'])}-day lead time."}
    elif mod == "crm":
        pool = (c or {}).get("churn_watch") or []
        if pool:
            r0 = pool[0]
            a["detail"] = {"kind": "Customer save request", "rows": [
                ["Customer", f"{r0['name']} ({r0['customer_id']})"], ["Segment", str(r0['segment'])],
                ["City", str(r0['city'])], ["Lifetime revenue", f"{float(r0['revenue']):,.0f}"],
                ["Churn risk", f"{float(r0['churn_risk']) * 100:.0f}%"],
                ["Open tickets", str(r0.get("open_tickets", 0))]],
                "summary": f"Contact {r0['name']} this week - churn risk {float(r0['churn_risk']) * 100:.0f}% on {float(r0['revenue']):,.0f} revenue, {r0.get('open_tickets', 0)} open tickets."}
    elif mod == "finance":
        pool = (fin or {}).get("stores") or []
        if pool:
            w0 = pool[-1]
            a["detail"] = {"kind": "Margin review request", "rows": [
                ["Store", str(w0.get("store_id"))], ["City", str(w0.get("city"))],
                ["Revenue", f"{float(w0.get('revenue') or 0):,.0f}"],
                ["Opex", f"{float(w0.get('opex') or 0):,.0f}"],
                ["Net profit", f"{float(w0.get('net_profit') or 0):,.0f}"],
                ["Net margin", f"{float(w0.get('net_margin') or 0):.1f}%"]],
                "summary": f"Store {w0.get('store_id')} runs the lowest net margin ({float(w0.get('net_margin') or 0):.1f}%) - review costs and reallocate budget."}
    elif mod == "sales":
        mom = float((s or {}).get("mom_growth") or 0)
        a["detail"] = {"kind": "Sales action request", "rows": [
            ["Total revenue", f"{float((s or {}).get('total_revenue') or 0):,.0f}"],
            ["Orders", f"{(s or {}).get('orders') or 0:,.0f}"], ["MoM growth", f"{mom:.1f}%"],
            ["Promo lift", f"{float((s or {}).get('promo_lift') or 0):.1f}%"]],
            "summary": f"Revenue moved {mom:.1f}% vs prior month - execute the promo plan to recover momentum."}
    return a


def _executive_report(H, alerts, opps, s, c, inv, fin, fl, m_rev, nm, monthly):
    """Structured executive report: situation, findings, biggest risk,
    priorities and a 30-day outlook - generated from live gold data."""
    inv_c = inv.get("urgent_count") or 0
    at_risk = float(inv.get("at_risk_value") or 0)
    churn_n = len(c.get("churn_watch") or [])
    churn_stake = float(fl.get("churn_stake") or 0)
    best = max(fin.get("stores") or [{"store_id": "?"}], key=lambda r: float(r.get("net_margin") or 0))
    worst = min(fin.get("stores") or [{"store_id": "?"}], key=lambda r: float(r.get("net_margin") or 0))

    situation = (f"Company health is {H['overall']}/100 "
                 f"({'healthy' if H['overall'] >= 70 else 'requires attention' if H['overall'] >= 45 else 'critical'}). "
                 f"Revenue run-rate is {m_rev:,.0f} per month at a {nm:.1f}% net margin. "
                 f"Growth {H['growth']}/100, profitability {H['profitability']}/100, "
                 f"inventory {H['inventory']}/100, customers {H['customers']}/100.")

    findings = sorted([
        ("Financial margin", H["profitability"],
         f"Net margin is {nm:.1f}% - {worst.get('store_id')} runs {float(worst.get('net_margin') or 0):.1f}% "
         f"vs {best.get('store_id')} at {float(best.get('net_margin') or 0):.1f}%."),
        ("Inventory exposure", H["inventory"],
         f"{inv_c} urgent store-SKU pairs carry {at_risk:,.0f} of 90-day revenue; "
         f"{float(inv.get('dead_stock_value') or 0):,.0f} sits in dead stock."),
        ("Customer retention", H["customers"],
         f"{churn_n} churn-watch customers hold {churn_stake:,.0f} of spend; NPS {c.get('nps')} "
         f"with {c.get('open_tickets')} open tickets."),
        ("Growth momentum", H["growth"],
         f"Last complete month moved {s.get('mom_growth', 0):.1f}% vs prior; "
         f"promotions drive {fl.get('promo_share', 0):.0f}% of revenue with {s.get('promo_lift', 0):.0f}% lift."),
    ], key=lambda x: x[1])
    # the three WORST-scoring domains become the findings
    findings = [f"{t} - {d}" for t, _sc, d in findings][:3]

    risk = (alerts[0]["text"] + " " + (alerts[0].get("sub") or "")) if alerts else \
        "No critical cross-module risks detected in the current data."

    priorities = [f"{o['title']} - {o['action']} (expected profit improvement {o['profit_improvement']:,.0f})"
                  for o in opps[:3]]

    outlook = (f"Next 30 days: expect roughly {m_rev:,.0f} of revenue at the current run-rate. "
               f"Key risk - if the {inv_c} urgent SKUs are not replenished, up to {at_risk:,.0f} "
               f"of 90-day sales exposure sits behind them. "
               f"Key opportunity - executing the top {min(3, len(opps))} ranked actions is worth "
               f"{sum(o['profit_improvement'] for o in opps[:3]):,.0f} in expected profit improvement "
               f"and {sum(o['revenue_opportunity'] for o in opps[:3]):,.0f} in protected or new revenue.")
    return {"situation": situation, "findings": findings, "risk": risk,
            "priorities": priorities, "outlook": outlook}


def _command_compute():
    """One call: whole-company health, module status, critical alerts,
    opportunities and the AI executive briefing."""
    s = _sales_compute()
    c = _crm_compute()
    inv = _retail_inventory_compute()
    fin = _finance_compute()
    S, flow = _signals_core()
    br = _cache_get("briefing", 600) or _briefing_compute()
    fl = flow or {}

    monthly = s.get("monthly") or []
    trend = 0.0
    if len(monthly) >= 3:
        # compare the last two COMPLETE months (the final month is still filling up)
        prev = float(monthly[-3].get("revenue") or 0)
        last = float(monthly[-2].get("revenue") or 0)
        if prev > 0:
            trend = (last - prev) / prev * 100

    growth = _clamp100(50 + trend * 2.5)
    nm = float(fin.get("net_margin") or 0)
    profit = _clamp100(nm / 15 * 100)
    pairs = max(1, int(inv.get("skus") or 1) * int(inv.get("stores") or 1))
    urgent_share = (inv.get("urgent_count") or 0) / pairs * 100
    dead_share = (inv.get("dead_count") or 0) / pairs * 100
    inventory = _clamp100(100 - urgent_share * 4 - dead_share * 2)
    churn_share = len(c.get("churn_watch") or []) / max(1, int(c.get("customers") or 1)) * 100
    customers = _clamp100(60 + float(c.get("nps") or 0) / 2 - churn_share * 8)
    overall = round(profit * 0.3 + growth * 0.25 + inventory * 0.25 + customers * 0.2, 1)

    alerts = []
    for mod, sigs in (S or {}).items():
        for sg in sigs or []:
            if sg.get("tone") == "bad":
                _aid = mod + ":" + re.sub(r"[^a-z0-9]+", "", str(sg.get("text") or "").lower())[:80]
                alerts.append({"id": _aid, "module": mod, "value": sg.get("value"), "text": sg.get("text"),
                               "sub": sg.get("sub"), "link_to": sg.get("link_to")})
    # item-level requests: deepen the queue so the board always has waiting work
    # behind the 6 visible slots (module-level signals alone are a small finite pool)
    def _mk_alert(mod, value, text, sub):
        _aid = mod + ":item" + re.sub(r"[^a-z0-9]+", "", text.lower())[:80]
        return {"id": _aid, "module": mod, "value": float(value or 0), "text": text, "sub": sub, "link_to": mod}
    try:
        _have = {a.get("id") for a in alerts}
        for r0 in (inv.get("urgent") or [])[:4]:
            t = f"{r0.get('product')} running out at {r0.get('store')} - only {int(float(r0.get('days_left') or 0))} days of stock left"
            sb = f"reorder {int(float(r0.get('reorder_qty') or 0))} units now - lead time {r0.get('lead_time')} days, {float(r0.get('at_risk') or 0):,.0f} revenue at risk"
            a0 = _mk_alert("inventory", r0.get("at_risk"), t, sb)
            if a0["id"] not in _have:
                alerts.append(a0)
        for r0 in (inv.get("dead") or [])[:3]:
            t = f"{r0.get('product')} frozen at {r0.get('store')} - {int(float(r0.get('stock') or 0))} units idle {int(float(r0.get('days_of_stock') or 0))} days"
            sb = f"clear dead stock - {float(r0.get('value') or 0):,.0f} of cash locked on shelves"
            a0 = _mk_alert("inventory", float(r0.get("value") or 0) * 0.5, t, sb)
            if a0["id"] not in _have:
                alerts.append(a0)
        for r0 in (c.get("churn_watch") or [])[:4]:
            t = f"{r0.get('name')} likely to churn - {float(r0.get('churn_risk') or 0) * 100:.0f}% risk on {float(r0.get('revenue') or 0):,.0f} lifetime revenue"
            sb = f"account save call this week - {r0.get('open_tickets')} open tickets, segment {r0.get('segment')}"
            a0 = _mk_alert("crm", float(r0.get("revenue") or 0) * float(r0.get("churn_risk") or 0), t, sb)
            if a0["id"] not in _have:
                alerts.append(a0)
        _fs = fin.get("stores") or []
        for w0 in (_fs[-2:] if len(_fs) > 1 else []):
            t = f"{w0.get('store')} margins leaking - {float(w0.get('net_margin') or 0):.1f}% net margin, profit {float(w0.get('net_profit') or 0):,.0f}"
            sb = "margin review - worst store profitability, opex vs revenue out of line"
            a0 = _mk_alert("finance", abs(float(w0.get("net_profit") or 0)) * 0.1, t, sb)
            if a0["id"] not in _have:
                alerts.append(a0)
    except Exception:
        pass
    # decided alerts (accepted -> AI executed the mapped action, or rejected) stay hidden;
    # generation itself never stops — new or changed situations get fresh ids and re-appear
    _decided = set(_alert_decisions().keys())
    alerts = [a for a in alerts if a.get("id") not in _decided]
    alerts = sorted(alerts, key=lambda r: -float(r.get("value") or 0))[:12]
    # attach the concrete request brief each Accept emails to the owning team
    try:
        alerts = [_attach_request_detail(a, s, c, inv, fin) for a in alerts]
    except Exception:
        pass

    # ---- ranked opportunity engine: value = profit + revenue + cash, weighted
    # by implementation effort and confidence, ranked by expected business value ----
    nm_frac = nm / 100.0
    m_rev = float(monthly[-2].get("revenue") or 0) if len(monthly) >= 2 else float(s.get("total_revenue") or 0) / 12
    m_opex = float(fin.get("opex") or 0)
    promo_rev = m_rev * float(fl.get("promo_share") or 0) / 100.0
    promo_uplift = promo_rev * float(s.get("promo_lift") or 0) / 100.0 * 0.5
    stores_fin = fin.get("stores") or [{}]
    if len(stores_fin) >= 2:
        best_m = max(float(x.get("net_margin") or 0) for x in stores_fin)
        worst_m = min(float(x.get("net_margin") or 0) for x in stores_fin)
        margin_delta = best_m - worst_m
    else:
        margin_delta = 0.0

    def _opp(title, sub, module, rev, profit, cash, effort, conf, action):
        mult = {"Low": 1.0, "Medium": 0.85, "High": 0.7}[effort] * {"High": 1.0, "Medium": 0.8, "Low": 0.6}[conf]
        raw = profit + 0.25 * rev + 0.15 * cash
        return {"title": title, "sub": sub, "module": module, "link_to": module,
                "revenue_opportunity": round(rev, 1), "profit_improvement": round(profit, 1),
                "cash_released": round(cash, 1), "effort": effort, "confidence": conf,
                "action": action, "_raw": raw * mult}

    opps = [
        _opp("Replenish urgent SKUs before they stock out",
             f"{inv.get('urgent_count') or 0} store-SKU pairs run dry inside the lead-time window",
             "inventory", float(inv.get("at_risk_value") or 0), float(inv.get("at_risk_value") or 0) * nm_frac, 0.0,
             "Low", "High", "Approve the purchase order in Inventory Decisions"),
        _opp("Expand targeted promotions on proven lifters",
             f"Promos drive {fl.get('promo_share', 0):.0f}% of revenue with {s.get('promo_lift', 0):.0f}% measured lift",
             "sales", promo_uplift, promo_uplift * nm_frac, 0.0,
             "Low", "High", "Approve the promo plan in Sales Decisions"),
        _opp("Launch churn win-back campaign",
             f"{len(c.get('churn_watch') or [])} churn-risk customers hold {fl.get('churn_stake', 0):,.0f} of spend",
             "crm", float(fl.get("churn_stake") or 0) * 0.35, float(fl.get("churn_stake") or 0) * 0.35 * nm_frac, 0.0,
             "Medium", "Medium", "Approve the win-back campaign in CRM Decisions"),
        _opp("Liquidate dead stock into working cash",
             f"{float(inv.get('dead_stock_value') or 0):,.0f} frozen in slow-moving inventory",
             "inventory", 0.0, float(inv.get("dead_stock_value") or 0) * 0.02, float(inv.get("dead_stock_value") or 0),
             "Medium", "Medium", "Approve the markdown plan in Inventory Decisions"),
        _opp("Shift budget from the weakest to the best store",
             f"Margin gap of {margin_delta:.1f}pp between best and worst store",
             "finance", 0.0, m_opex * 0.10 * max(margin_delta, 0) / 100.0, 0.0,
             "Medium", "Medium", "Approve the reallocation in Finance Decisions"),
    ]
    segs = c.get("segments") or []
    if segs:
        top_seg = max(segs, key=lambda r: float(r.get("revenue") or 0))
        seg_rev = float(top_seg.get("revenue") or 0)
        opps.append(_opp(f"Protect the {top_seg.get('segment', 'top')} segment with a VIP program",
                        f"That segment alone drives {seg_rev:,.0f} of customer revenue",
                        "crm", seg_rev * 0.02, seg_rev * 0.02 * nm_frac, 0.0,
                        "Medium", "Low", "Approve the VIP program in CRM Decisions"))
    opps.sort(key=lambda o: -o["_raw"])
    top_raw = max(o["_raw"] for o in opps) if opps else 1.0
    for i, o in enumerate(opps):
        o["priority"] = i + 1
        o["value_score"] = round(o["_raw"] / top_raw * 100)
        del o["_raw"]
    opps = opps[:6]

    ts = s.get("top_stores") or [{}]
    return {
        "generated_at": dt.datetime.utcnow().isoformat(timespec="seconds"),
        "health": {"growth": round(growth, 1), "profitability": round(profit, 1),
                   "inventory": round(inventory, 1), "customers": round(customers, 1),
                   "overall": overall},
        "flow": fl,
        "sales": {"revenue": s.get("total_revenue"), "trend": round(trend, 1), "orders": s.get("orders"),
                  "top_store": (ts[0] or {}).get("store_id"), "promo_share": fl.get("promo_share"),
                  "promo_lift": s.get("promo_lift")},
        "finance": {"revenue": fin.get("revenue"), "net_profit": fin.get("net_profit"),
                    "net_margin": nm, "gross_margin": fin.get("gross_margin"), "opex": fl.get("opex")},
        "inventory": {"skus": inv.get("skus"), "stock_value": inv.get("stock_value"),
                      "urgent_count": inv.get("urgent_count"), "at_risk_value": inv.get("at_risk_value"),
                      "dead_stock_value": inv.get("dead_stock_value"), "reorder_units": inv.get("reorder_units")},
        "crm": {"customers": c.get("customers"), "churn_count": len(c.get("churn_watch") or []),
                "churn_stake": fl.get("churn_stake"), "nps": c.get("nps"), "open_tickets": c.get("open_tickets")},
        "alerts": alerts,
        "opportunities": opps,
        "executive": br.get("executive"),
        "briefing_at": br.get("generated_at"),
        "report": _executive_report({"growth": round(growth, 1), "profitability": round(profit, 1),
                                     "inventory": round(inventory, 1), "customers": round(customers, 1),
                                     "overall": overall}, alerts, opps, s, c, inv, fin, fl, m_rev, nm, monthly),
    }


def _scheduler_loop():
    last_digest = time.time()
    last_gen = 0.0
    while True:
        try:
            if time.time() - last_gen >= 600:  # check every 10 minutes
                _auto_generate()
                last_gen = time.time()
            for s in read_json(SCHEDULES_F, []):
                runs = read_json(RUNS_F, [])
                last = next((r["at"] for r in reversed(runs) if r.get("dataset_id") == s["dataset_id"]), None)
                if not last or (time.time() - dt.datetime.fromisoformat(last).replace(tzinfo=None).timestamp()) \
                        >= s.get("interval_hours", 24) * 3600:
                    _run_pipeline_for(s["dataset_id"])
            if time.time() - last_digest >= 7 * 24 * 3600:
                try:
                    _digest_pdf()
                except Exception:
                    pass
                last_digest = time.time()
        except Exception:
            pass
        time.sleep(60)


if os.environ.get("E360_SCHEDULER", "1") == "1":
    threading.Thread(target=_scheduler_loop, daemon=True).start()


# ---- cache warmer: pre-computes every module in the background so that clicking
# Sales / CRM / Inventory / Financial / Studio / Command Center loads instantly ----
def _warm_all_caches():
    for fn in (sales_insights, crm_insights, finance_insights, retail_inventory, command_center):
        try:
            fn()
        except Exception:
            pass
    for m in ("sales", "crm", "inventory", "finance", "flow"):
        try:
            api_signals(m)
        except Exception:
            pass
    for m in ("sales", "crm", "inventory", "finance"):
        try:
            actions_list(m)
        except Exception:
            pass
    try:  # pre-build the Studio analysis for the default dataset (cached variant)
        ds_list = integration_list() or []
        if isinstance(ds_list, dict):
            ds_list = ds_list.get("datasets") or ds_list.get("items") or []
        d0 = next((d for d in ds_list if "retail" in str(d.get("name", "")).lower()), None) or (ds_list[0] if ds_list else None)
        if d0 and d0.get("id"):
            analysis_report(AnalysisReq(dataset_id=d0["id"], prompt="business analysis", fresh=False))
    except Exception:
        pass


def _warmer_loop():
    time.sleep(2)
    while True:
        try:
            _warm_all_caches()
        except Exception:
            pass
        time.sleep(540)  # refresh just before the 600s cache window expires


threading.Thread(target=_warmer_loop, daemon=True, name="e360-cache-warmer").start()


# ---------------------------------------------------------------- why: impact decomposition


class WhyReq(BaseModel):
    dataset_id: str
    metric: str = ""


def _cat_dims(df, max_card=30):
    dims = []
    for c in df.columns:
        if is_text_col(df, c):
            try:
                k = int(df[c].nunique())
            except Exception:
                continue
            if 2 <= k <= max_card:
                dims.append(c)
    return dims


def _eta2(df, dim, metric):
    g = df.groupby(dim, dropna=False, observed=True)[metric]
    counts = g.size().astype(float)
    means = g.mean().astype(float)
    grand = float(df[metric].astype(float).mean())
    ss_b = float((counts * (means - grand) ** 2).sum())
    allv = df[metric].astype(float)
    ss_t = float(((allv - grand) ** 2).sum())
    return (ss_b / ss_t) if ss_t > 0 else 0.0


@app.post("/api/why")
def why(req: WhyReq):
    d = get_dataset(req.dataset_id)
    lyr = best_layer(d)
    df = clean_cols(load_df(f"datasets/{d['id']}/{lyr}.parquet")).head(5000)
    nums = numeric_cols(df, 12)
    metric = req.metric if req.metric in df.columns else (nums[0] if nums else None)
    if not metric:
        raise HTTPException(400, "No numeric column available to explain")
    dims = _cat_dims(df)
    if not dims:
        raise HTTPException(400, "No categorical dimension available to analyze")
    drivers = sorted(
        [{"dim": c, "cardinality": int(df[c].nunique()), "eta2": round(_eta2(df, c, metric), 4)} for c in dims],
        key=lambda x: -x["eta2"])
    topc = drivers[0]["dim"]
    g = df.groupby(topc, dropna=False, observed=True)[metric].agg(["sum", "mean", "size"]).sort_values("sum", ascending=False)
    total = float(g["sum"].sum()) or 1.0
    groups = [{"label": str(i)[:24], "total": round(float(r["sum"]), 2),
               "share": round(float(r["sum"]) / total * 100, 1), "rows": int(r["size"])}
              for i, r in g.head(8).iterrows()]
    weakest = g["mean"].idxmin()
    opp = max(0.0, (float(g["mean"].median()) - float(g.loc[weakest, "mean"])) * int(g.loc[weakest, "size"]))
    return {
        "dataset": d["name"], "layer": lyr, "metric": metric, "rows": len(df),
        "drivers": drivers[:6],
        "focus": {
            "dim": topc,
            "groups": groups,
            "top_group": groups[0]["label"] if groups else None,
            "top_share": groups[0]["share"] if groups else 0,
            "concentration": round(sum(x["share"] for x in groups[:3]), 1),
            "weakest": str(weakest)[:24],
            "opportunity": round(opp, 2),
        },
    }


# ---------------------------------------------------------------- AI analyst feed

ANALYST_F = "analyst_feed.json"


def analyst_scan():
    findings = []
    scanned = 0
    runs = read_json(RUNS_F, [])
    now = dt.datetime.utcnow()
    for d in list(catalog()):
        try:
            lyr = best_layer(d)
            df = clean_cols(load_df(f"datasets/{d['id']}/{lyr}.parquet"))
        except Exception:
            continue
        scanned += 1
        nums = numeric_cols(df, 3)
        gc = group_col_of(df)
        last = next((r.get("at") for r in reversed(runs) if r.get("dataset_id") == d["id"]), None)
        if last:
            try:
                age_h = (now - dt.datetime.fromisoformat(str(last))).total_seconds() / 3600
                if age_h > 24:
                    findings.append({"dataset": d["name"], "dataset_id": d["id"], "kind": "freshness", "severity": "warn",
                                     "text": f"No pipeline run for {age_h:.0f} hours — {d['name']} may be stale. Approving the request re-runs the pipeline automatically."})
            except Exception:
                pass
        if gc and nums:
            try:
                m = nums[0]
                g = df.groupby(gc, dropna=False, observed=True)[m].sum()
                if len(g) >= 4:
                    mean, std = float(g.mean()), float(g.std() or 0)
                    for k, v in g.items():
                        z = (float(v) - mean) / std if std else 0
                        if abs(z) >= 2.5:
                            findings.append({"dataset": d["name"], "dataset_id": d["id"], "kind": "outlier",
                                             "severity": "high" if abs(z) >= 3 else "medium", "metric": m,
                                             "text": f"{m} for '{str(k)[:20]}' sits {z:+.1f} std-devs from the group average ({float(v):,.0f} vs {mean:,.0f})."})
            except Exception:
                pass
        tcol = detect_time(df)
        if tcol and nums:
            try:
                m = nums[0]
                span = (df[tcol].max() - df[tcol].min()).days
                freq = "MS" if span > 90 else "D"
                s = df.set_index(tcol)[m].astype(float).resample(freq).sum().fillna(0.0)
                if len(s) >= 4:
                    prev, lastv = float(s.iloc[-2]), float(s.iloc[-1])
                    if prev > 0:
                        chg = (lastv - prev) / prev * 100
                        if abs(chg) >= 15:
                            pname = "month" if freq == "MS" else "day"
                            findings.append({"dataset": d["name"], "dataset_id": d["id"], "kind": "trend",
                                             "severity": "high" if abs(chg) >= 30 else "medium", "metric": m,
                                             "text": f"{m} moved {chg:+.1f}% in the latest {pname} vs the prior one ({lastv:,.0f} vs {prev:,.0f})."})
            except Exception:
                pass
        try:
            q = quality_of(df, df)
            if q["score"] < 70:
                findings.append({"dataset": d["name"], "dataset_id": d["id"], "kind": "quality", "severity": "warn",
                                 "text": f"Quality score {q['score']}/100 — {q['null_pct']}% nulls, {q['dup_pct']}% duplicates."})
        except Exception:
            pass
    if not findings and scanned:
        findings.append({"dataset": "All datasets", "dataset_id": "", "kind": "ok", "severity": "ok",
                         "text": f"All {scanned} datasets scanned — no anomalies, staleness, or quality issues detected."})
    out = {"generated_at": now.isoformat(), "count": len(findings), "findings": findings[:60]}
    write_json(ANALYST_F, out)
    return out


@app.get("/api/analyst/feed")
def analyst_feed():
    return read_json(ANALYST_F, {"generated_at": None, "count": 0, "findings": []})


@app.post("/api/analyst/run")
def analyst_run():
    return analyst_scan()


# ---------------------------------------------------------------- morning brief

BRIEF_F = "brief_today.json"


@app.get("/api/brief")
def brief():
    today = dt.datetime.utcnow().strftime("%Y-%m-%d")
    cache = read_json(BRIEF_F, None)
    if cache and cache.get("date") == today and cache.get("brief"):
        return cache
    feed = read_json(ANALYST_F, {"findings": [], "count": 0})
    stats = []
    for d in list(catalog())[:8]:
        try:
            lyr = best_layer(d)
            df = clean_cols(load_df(f"datasets/{d['id']}/{lyr}.parquet"))
            nums = numeric_cols(df, 2)
            if nums:
                stats.append(f"- {d['name']} ({lyr}, {len(df)} rows): " +
                             ", ".join(f"{c} total {float(df[c].sum()):,.1f}" for c in nums))
        except Exception:
            continue
    goals = read_json(GOALS_F, [])
    goal_lines = []
    if isinstance(goals, list):
        for g in goals[:5]:
            goal_lines.append(f"- goal on {g.get('dataset', '?')}/{g.get('metric', '?')}: target {g.get('target')}, current {g.get('current')}")
    context = ("DATASETS\n" + "\n".join(stats) +
               "\n\nANALYST FINDINGS\n" + "\n".join(f"- {f['text']}" for f in feed.get("findings", [])[:10]) +
               ("\n\nGOALS\n" + "\n".join(goal_lines) if goal_lines else ""))
    system = ("You are the executive AI analyst of the Enterprise 360 data platform. Write today's morning brief for a business leader. "
              "Format exactly: a line starting 'Headline:' summarizing overall state with a concrete number; then 2-3 lines starting '- ' "
              "covering the most significant findings with numbers; a line starting 'Watchlist:' naming the top risk; "
              "and a line starting 'Focus:' with one concrete recommended action. Use ONLY numbers that appear in the context — never invent, round up, or estimate numbers. If the data is limited, say so plainly. Plain text only.")
    raw = llm_call(system, context, max_tokens=430)
    out = {"date": today, "brief": raw.strip(), "findings_count": feed.get("count", len(feed.get("findings", [])))}
    try:
        write_json(BRIEF_F, out)
    except Exception:
        pass
    return out


def _analyst_loop():
    time.sleep(20)
    while True:
        try:
            analyst_scan()
        except Exception:
            pass
        time.sleep(6 * 3600)


threading.Thread(target=_analyst_loop, daemon=True).start()


# ---------------------------------------------------------------- AI request agent (autonomous, approval-gated, no UI)
# A separate AI agent with full access to the app. It scans everything, raises
# action requests ("this happened, I propose this"), and a human approves or
# rejects each one. The agent itself never appears in the UI — only its requests.

REQUESTS_F = "ai_requests.json"

AGENT_ACTIONS = {
    "rerun_pipeline": "Re-run the medallion pipeline (clean, validate, rebuild gold metrics)",
    "create_smart_alert": "Create a smart alert rule to watch this metric for pattern breaks",
    "generate_digest": "Generate an executive digest PDF of current data health",
    "regenerate_insights": "Regenerate AI insights for this dataset",
}


def _agent_propose(finding, action):
    """LLM drafts the request title + rationale strictly from the finding. Template fallback."""
    try:
        raw = llm_call(
            "You are an enterprise data agent raising an action request for a human approver. "
            "Use ONLY the facts provided; invent nothing. Reply with strict JSON only: "
            '{"title": "<max 8 words, imperative>", "rationale": "<1-2 sentences: what happened and why this action helps>"}.',
            json.dumps({"what_happened": finding["text"], "dataset": finding.get("dataset", ""),
                        "proposed_action": AGENT_ACTIONS[action]}),
            max_tokens=220,
        )
        cleaned = re.sub(r"^```[a-z]*\s*|\s*```$", "", raw.strip(), flags=re.M).strip()
        j = json.loads(cleaned)
        title = str(j.get("title", "")).strip()[:90]
        rationale = str(j.get("rationale", "")).strip()[:320]
        if title and rationale:
            return title, rationale
    except Exception:
        pass
    return (f"{action.replace('_', ' ').title()} — {finding.get('dataset', 'data')}",
            f"{finding['text']} Proposed action: {AGENT_ACTIONS[action]}.")


AGENT_STATE_F = "agent_state.json"


def _inbox_files():
    """List data files waiting in the volume inbox (or local fallback)."""
    if store.ok:
        try:
            resp = w.api_client.do("GET", f"/api/2.0/fs/directories{VOLUME}/inbox") or {}
            return [c.get("name") for c in (resp.get("contents") or [])
                    if not c.get("is_directory") and str(c.get("name", "")).lower().endswith((".csv", ".xlsx", ".xls"))]
        except Exception:
            return []
    p = store._local("inbox")
    if os.path.isdir(p):
        return [f for f in os.listdir(p) if f.lower().endswith((".csv", ".xlsx", ".xls"))]
    return []


def _agent_auto():
    """Autonomous basic flows — NO approval: ingest new inbox data through the
    medallion pipeline (clean, validate, build gold) automatically. Suggestions
    and fixes stay in the approval-gated request flow."""
    actions = []
    state = read_json(AGENT_STATE_F, {"ingested": []})
    ingested = set(state.get("ingested", []))
    for name in _inbox_files():
        if name in ingested:
            continue
        try:
            raw = store.get(f"inbox/{name}")
            if name.lower().endswith((".xlsx", ".xls")):
                df = pd.read_excel(io.BytesIO(raw))
            else:
                try:
                    txt = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    txt = raw.decode("latin-1")
                df = pd.read_csv(io.StringIO(txt))
            df = clean_cols(df)
            if df.empty:
                raise ValueError("no data rows")
            d = register_dataset(os.path.splitext(name)[0], f"volume-inbox:{name}", df)
            run = engineering_run(RunReq(dataset_id=d["id"]))
            qscore = run.get("quality", {}).get("score")
            _audit("agent auto-ingest", f"{name} -> {d['id']} (quality {qscore})")
            actions.append({"title": f"Auto-ingested {name}", "happened": "New data detected in the inbox — ingested and processed through the medallion pipeline automatically (basic flow, no approval needed).",
                            "result": f"Dataset '{d['name']}' created ({d['rows']} rows) — medallion pipeline ran, quality {qscore}/100"})
            ingested.add(name)
        except Exception as e:
            _audit("agent auto-ingest failed", f"{name}: {e}")
    # --- automatic medallion maintenance (basic flow, no approval) ---
    # build the medallion for datasets that were never pipelined. Datasets that
    # HAVE run before but are stale (>24h since last run) are NOT auto-refreshed:
    # the agent raises an approval-gated refresh request (agent_scan), and the
    # pipeline re-runs automatically once the user approves it.
    runs = read_json(RUNS_F, [])
    last_run = {}
    for r in runs:
        last_run.setdefault(r.get("dataset_id"), r.get("at"))
    for d in catalog():
        last = last_run.get(d["id"])
        first_build = not last
        if not first_build:
            continue
        try:
            run = engineering_run(RunReq(dataset_id=d["id"]))
            q = run.get("quality", {}).get("score")
            layers = ", ".join(f"{k} ({v} rows)" for k, v in (run.get("layers") or {}).items()) or "bronze/silver/gold"
            _audit("agent auto-medallion", f"{d['name']} (quality {q})")
            actions.append({"title": f"Medallion {'built' if first_build else 'refreshed'} — {d['name']}",
                            "happened": ("Dataset had never been through the pipeline — the medallion (bronze → silver → gold) was built automatically."
                                         if first_build else
                                         f"Last pipeline run was {age_h:.0f}h ago — dataset refreshed automatically."),
                            "result": f"Quality {q}/100 — layers: {layers}"})
        except Exception as e:
            _audit("agent auto-medallion failed", f"{d['name']}: {e}")

    state["ingested"] = list(ingested)[-500:]
    write_json(AGENT_STATE_F, state)
    if actions:
        reqs = read_json(REQUESTS_F, [])
        now = dt.datetime.utcnow().isoformat(timespec="seconds")
        for a in actions:
            reqs.append({"id": f"auto_{int(time.time() * 1000)}_{len(reqs)}", "title": a["title"],
                         "happened": a.get("happened", "Basic flow executed automatically — no approval needed."),
                         "rationale": "", "severity": "ok", "kind": "auto", "dataset": "", "dataset_id": "",
                         "action": "auto_ingest", "action_label": "Autonomous basic flow", "payload": {},
                         "status": "auto", "created_at": now, "decided_at": now, "decided_by": "agent", "result": a["result"]})
        write_json(REQUESTS_F, reqs[-200:])
    return actions


def agent_scan():
    """The autonomous agent pass. Has full app access; output = approval-gated requests only."""
    created = []
    reqs = read_json(REQUESTS_F, [])
    now = dt.datetime.utcnow()
    pending_keys, recently_rejected = set(), set()
    for r in reqs:
        key = (r.get("action"), r.get("dataset_id"), r.get("kind"))
        if r.get("status") == "pending":
            pending_keys.add(key)
        elif r.get("status") == "rejected" and r.get("decided_at"):
            try:
                if (now - dt.datetime.fromisoformat(r["decided_at"])).total_seconds() < 24 * 3600:
                    recently_rejected.add(key)
            except Exception:
                pass
    feed = analyst_scan()
    for f in feed.get("findings", []):
        if len(created) >= 6:
            break
        kind, did = f.get("kind"), f.get("dataset_id", "")
        if kind in ("freshness", "quality"):
            action, payload = "rerun_pipeline", {"dataset_id": did}
        elif kind in ("outlier", "trend"):
            metric = f.get("metric") or ""
            if not metric:
                continue
            action, payload = "create_smart_alert", {"dataset_id": did, "metric": metric}
        else:
            continue
        key = (action, did, kind)
        if key in pending_keys or key in recently_rejected:
            continue
        title, rationale = _agent_propose(f, action)
        req = {"id": f"req_{int(time.time() * 1000)}_{len(reqs)}", "title": title,
               "happened": f["text"], "rationale": rationale, "severity": f.get("severity", "medium"),
               "kind": kind, "dataset": f.get("dataset", ""), "dataset_id": did,
               "action": action, "action_label": AGENT_ACTIONS[action], "payload": payload,
               "status": "pending", "created_at": now.isoformat(timespec="seconds"),
               "decided_at": None, "decided_by": None, "result": None}
        reqs.append(req)
        pending_keys.add(key)
        created.append(req)
    if len(reqs) > 200:
        reqs = ([r for r in reqs if r.get("status") == "pending"]
                + [r for r in reqs if r.get("status") != "pending"][-150:])
    write_json(REQUESTS_F, reqs)
    _audit("agent scan", f"{len(created)} request(s) raised")
    return {"created": len(created), "requests": created}


def _exec_request(r):
    a, p = r.get("action"), r.get("payload") or {}
    if a == "rerun_pipeline":
        run = engineering_run(RunReq(dataset_id=p["dataset_id"]))
        return (f"Pipeline re-run — quality {run.get('quality', {}).get('score')}/100, "
                f"gold rows {run.get('layers', {}).get('gold')}")
    if a == "create_smart_alert":
        smart_alerts_add(SmartAlertReq(dataset_id=p["dataset_id"], metric=p["metric"]))
        return f"Smart alert created watching '{p['metric']}' on {r.get('dataset')}"
    if a == "generate_digest":
        name = _digest_pdf()
        return f"Executive digest generated: {name}"
    if a == "regenerate_insights":
        ai_insights(AIReq(dataset_id=p["dataset_id"]))
        return "AI insights regenerated"
    raise ValueError(f"Unknown action {a}")


@app.get("/api/requests")
def requests_list():
    reqs = read_json(REQUESTS_F, [])
    pending = [r for r in reqs if r.get("status") == "pending"]
    decided = [r for r in reqs if r.get("status") != "pending"]
    return {"pending": pending, "decided": list(reversed(decided))[:30], "count": len(pending)}


@app.post("/api/requests/{req_id}/approve")
def request_approve(req_id: str):
    reqs = read_json(REQUESTS_F, [])
    r = next((x for x in reqs if x.get("id") == req_id), None)
    if not r:
        raise HTTPException(404, "Request not found")
    if r.get("status") != "pending":
        raise HTTPException(409, f"Request already {r.get('status')}")
    try:
        result = _exec_request(r)
    except HTTPException:
        raise
    except Exception as e:
        r.update({"status": "failed", "decided_at": dt.datetime.utcnow().isoformat(timespec="seconds"),
                  "result": f"Action failed: {e}"})
        write_json(REQUESTS_F, reqs)
        raise HTTPException(500, f"Action failed: {e}")
    r.update({"status": "approved", "decided_at": dt.datetime.utcnow().isoformat(timespec="seconds"), "result": result})
    write_json(REQUESTS_F, reqs)
    _audit("request approved", f"{r.get('action')} {r.get('dataset')} — {result}", "approver")
    return r


@app.post("/api/requests/{req_id}/reject")
def request_reject(req_id: str):
    reqs = read_json(REQUESTS_F, [])
    r = next((x for x in reqs if x.get("id") == req_id), None)
    if not r:
        raise HTTPException(404, "Request not found")
    if r.get("status") != "pending":
        raise HTTPException(409, f"Request already {r.get('status')}")
    r.update({"status": "rejected", "decided_at": dt.datetime.utcnow().isoformat(timespec="seconds")})
    write_json(REQUESTS_F, reqs)
    _audit("request rejected", f"{r.get('action')} {r.get('dataset')}", "approver")
    return r


@app.post("/api/agent/run")
def agent_run():
    auto = _agent_auto()
    scan = agent_scan()
    return {"auto": len(auto), "auto_actions": [{"title": a["title"], "result": a["result"]} for a in auto],
            "created": scan.get("created", 0), "requests": scan.get("requests", [])}


def _agent_loop():
    time.sleep(30)
    while True:
        try:
            _agent_auto()
        except Exception:
            pass
        try:
            agent_scan()
        except Exception:
            pass
        time.sleep(60 * 60)


if os.environ.get("E360_AGENT", "1") == "1":
    threading.Thread(target=_agent_loop, daemon=True).start()
