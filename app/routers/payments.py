import hashlib
import hmac
from urllib.parse import urlencode
import uuid

from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import require_pastor
from app.models.entities import Church, Payment, PaymentStatus, User
from fastapi.templating import Jinja2Templates
templates = Jinja2Templates(directory="app/templates")
router = APIRouter(prefix="/payments", tags=["Pagos Wompi"])

WOMPI_CHECKOUT_URL = "https://checkout.wompi.co/p/"


def build_integrity_signature(reference: str, amount_in_cents: int, currency: str) -> str:
    raw = f"{reference}{amount_in_cents}{currency}{settings.wompi_integrity_secret}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def verify_wompi_event_signature(payload: dict) -> bool:
    signature_info = payload.get("signature", {})
    properties = signature_info.get("properties", [])
    checksum = signature_info.get("checksum", "")
    timestamp = payload.get("timestamp", "")

    if not properties or not checksum or not timestamp:
        return False

    data = payload.get("data", {})
    values = []
    for prop in properties:
        current = data
        for key in prop.split("."):
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return False
        values.append(str(current))

    concatenated = f"{''.join(values)}{timestamp}{settings.wompi_events_secret}"
    expected = hashlib.sha256(concatenated.encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected.lower(), checksum.lower())

def build_integrity_signature(reference: str, amount_in_cents: int, currency: str) -> str:
    raw = f"{reference}{amount_in_cents}{currency}{settings.wompi_integrity_secret.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

@router.post("/wompi/checkout", response_class=HTMLResponse)
def start_wompi_checkout(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    church = db.query(Church).filter(Church.id == current_user.church_id).first()
    if not church:
        raise HTTPException(status_code=404, detail="Iglesia no encontrada")

    public_key = settings.wompi_public_key.strip()
    amount_in_cents = settings.monthly_price_cop * 100
    currency = "COP"
    reference = f"IGL-{church.id}-{uuid.uuid4().hex[:10].upper()}"

    payment = Payment(
        church_id=church.id,
        reference=reference,
        amount_in_cents=amount_in_cents,
        currency=currency,
        status=PaymentStatus.PENDING,
    )
    db.add(payment)
    db.commit()

    signature = build_integrity_signature(reference, amount_in_cents, currency)

    return templates.TemplateResponse(
        request,
        "checkout.html",
        {
            "church": church,
            "current_user": current_user,
            "reference": reference,
            "price_cop": settings.monthly_price_cop,
            "amount_in_cents": amount_in_cents,
            "currency": currency,
            "public_key": public_key,
            "signature": signature,
        },
    )

    signature = build_integrity_signature(reference, amount_in_cents, currency)
    params = urlencode(
        {
            "public-key": settings.wompi_public_key,
            "currency": currency,
            "amount-in-cents": str(amount_in_cents),
            "reference": reference,
            "signature:integrity": signature,
            "redirect-url": f"{settings.app_base_url}/payments/wompi/return",
            "customer-data:email": current_user.email,
            "customer-data:full-name": church.pastor_name,
        }
    )
    return RedirectResponse(url=f"{WOMPI_CHECKOUT_URL}?{params}", status_code=303)


@router.get("/wompi/return")
def wompi_return(id: str = ""):
    if id:
        return RedirectResponse(
            url="/pastor?msg=Pago+recibido.+Tu+suscripción+se+actualizará+en+segundos.",
            status_code=303,
        )
    return RedirectResponse(url="/pastor", status_code=303)


@router.post("/wompi/webhook")
async def wompi_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.json()

    if not verify_wompi_event_signature(payload):
        raise HTTPException(status_code=401, detail="Firma de evento Wompi inválida")

    if payload.get("event") != "transaction.updated":
        return JSONResponse({"status": "ignored"})

    tx = payload.get("data", {}).get("transaction", {})
    reference = tx.get("reference")
    tx_status = tx.get("status", "")
    tx_id = tx.get("id")
    method = tx.get("payment_method_type")

    payment = db.query(Payment).filter(Payment.reference == reference).first()
    if not payment:
        return JSONResponse({"status": "reference_not_found"})

    if tx_status in {s.value for s in PaymentStatus}:
        payment.status = PaymentStatus(tx_status)
    payment.wompi_transaction_id = tx_id
    payment.payment_method_type = method

    if payment.status == PaymentStatus.APPROVED:
        church = db.query(Church).filter(Church.id == payment.church_id).first()
        if church:
            church.subscription_active = True

    db.commit()
    return JSONResponse({"status": "processed", "payment_status": payment.status.value})