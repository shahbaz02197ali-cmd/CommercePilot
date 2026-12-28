import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import get_db
from .models import Product, User
from .plans import active_listing_count, current_subscription, plan_for, total_product_count
from .product_schemas import ProductIn as ProductCSVInput
from .security import current_user

router = APIRouter(prefix="/api/products", tags=["products"])
MAX_CSV_BYTES = 2 * 1024 * 1024
MAX_CSV_ROWS = 500
REQUIRED_COLUMNS = {"sku", "title", "price"}
ALLOWED_COLUMNS = REQUIRED_COLUMNS | {
    "description", "cost", "currency", "quantity", "status",
}
EXPORT_COLUMNS = ("sku", "title", "description", "price", "cost", "currency", "quantity", "status")


def parse_product_csv(content: bytes) -> tuple[list[dict], list[dict]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [{"row": 1, "errors": ["File must use UTF-8 encoding"]}]
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        raw_headers = reader.fieldnames or []
        headers = [header.strip().lower() if header else "" for header in raw_headers]
    except csv.Error:
        return [], [{"row": 1, "errors": ["CSV header could not be parsed"]}]
    if not headers or any(not header for header in headers):
        return [], [{"row": 1, "errors": ["CSV must have a header row"]}]
    if len(set(headers)) != len(headers):
        return [], [{"row": 1, "errors": ["CSV contains duplicate column names"]}]
    missing = REQUIRED_COLUMNS - set(headers)
    if missing:
        return [], [{"row": 1, "errors": [f"Missing required columns: {', '.join(sorted(missing))}"]}]
    unknown = set(headers) - ALLOWED_COLUMNS
    if unknown:
        return [], [{"row": 1, "errors": [f"Unsupported columns: {', '.join(sorted(unknown))}"]}]

    records: list[dict] = []
    errors: list[dict] = []
    seen_skus: set[str] = set()
    try:
        for row_number, raw in enumerate(reader, start=2):
            if row_number > MAX_CSV_ROWS + 1:
                errors.append({"row": row_number, "errors": [f"CSV exceeds the {MAX_CSV_ROWS}-row limit"]})
                break
            if raw.get(None):
                errors.append({"row": row_number, "errors": ["Row has more values than the header"]})
                continue
            values = {
                (key.strip().lower() if key else ""): (value.strip() if value is not None else "")
                for key, value in raw.items()
            }
            if not any(values.values()):
                continue
            try:
                product = ProductCSVInput.model_validate(values)
            except ValidationError as exc:
                errors.append({
                    "row": row_number,
                    "errors": [f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in exc.errors()],
                })
                continue
            if product.sku in seen_skus:
                errors.append({"row": row_number, "errors": ["SKU is repeated in this CSV file"]})
                continue
            seen_skus.add(product.sku)
            records.append({"row": row_number, "product": product})
    except csv.Error:
        errors.append({"row": reader.line_num or 1, "errors": ["CSV row could not be parsed"]})
    if not records and not errors:
        errors.append({"row": 1, "errors": ["CSV contains no product rows"]})
    return records, errors


def validate_csv_for_user(db: Session, user: User, content: bytes) -> tuple[list[dict], list[dict]]:
    records, errors = parse_product_csv(content)
    if errors:
        return records, errors
    sku_values = [item["product"].sku for item in records]
    existing = set(db.scalars(
        select(Product.sku).where(Product.user_id == user.id, Product.sku.in_(sku_values))
    ).all())
    valid_records = []
    for item in records:
        if item["product"].sku in existing:
            errors.append({"row": item["row"], "errors": ["SKU already exists in your account"]})
        else:
            valid_records.append(item)

    _, effective_plan_key, _ = current_subscription(db, user)
    plan = plan_for(db, effective_plan_key)
    if plan.plan_key == "free":
        available = max(0, plan.listing_limit - total_product_count(db, user.id))
        for item in valid_records[available:]:
            errors.append({"row": item["row"], "errors": ["Free lifetime product allowance would be exceeded"]})
    else:
        available = max(0, plan.listing_limit - active_listing_count(db, user.id))
        active_seen = 0
        for item in valid_records:
            if item["product"].status == "active":
                active_seen += 1
                if active_seen > available:
                    errors.append({"row": item["row"], "errors": ["Active listing allowance would be exceeded"]})
    return records, errors


async def _read_csv(file: UploadFile) -> bytes:
    content = await file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(status_code=413, detail=f"CSV file exceeds {MAX_CSV_BYTES} bytes")
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Upload a .csv file")
    return content


@router.post("/import/preview")
async def preview_product_import(
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    content = await _read_csv(file)
    records, errors = validate_csv_for_user(db, user, content)
    error_rows = {error["row"] for error in errors}
    valid_records = [item for item in records if item["row"] not in error_rows]
    return {
        "total_rows": len(records) + len(errors),
        "valid_rows": len(valid_records),
        "importable": not errors and bool(records),
        "records": [
            {"row": item["row"], **item["product"].model_dump()}
            for item in valid_records
        ],
        "errors": errors,
    }


@router.post("/import")
async def import_products(
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    content = await _read_csv(file)
    records, errors = validate_csv_for_user(db, user, content)
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"message": "No products were imported; correct the row errors and retry.", "errors": errors},
        )
    db.add_all(
        Product(user_id=user.id, **item["product"].model_dump())
        for item in records
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A product SKU was added concurrently; preview the CSV again") from exc
    return {"imported": len(records), "message": f"Imported {len(records)} products"}


def _spreadsheet_safe(value: object) -> str:
    text = str(value if value is not None else "")
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


@router.get("/export")
def export_products(user: User = Depends(current_user), db: Session = Depends(get_db)):
    products = db.scalars(
        select(Product).where(Product.user_id == user.id).order_by(Product.id.asc())
    ).all()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(EXPORT_COLUMNS)
    for product in products:
        writer.writerow([
            _spreadsheet_safe(product.sku),
            _spreadsheet_safe(product.title),
            _spreadsheet_safe(product.description),
            product.price,
            product.cost,
            product.currency,
            product.quantity,
            product.status,
        ])
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="commercepilot-products.csv"'},
    )
