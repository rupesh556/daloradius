"""Help desk: the certificate phones need, and notes the staff write for each other."""
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ..config import settings
from ..deps import Actor, need, web_session
from ..models import HelpNote
from ..util import utcnow

router = APIRouter(tags=["help"])


@router.get("/wifi-ca.crt", dependencies=[Depends(web_session)])
def wifi_ca():
    """For anyone signed in, staff or Wi-Fi user. Holds no key."""
    try:
        cert = x509.load_pem_x509_certificate(Path(settings().radius_cert).with_name("wifi-ca.pem").read_bytes())
    except (OSError, ValueError):
        raise HTTPException(404, "The certificate is not on this server") from None
    return Response(cert.public_bytes(Encoding.PEM), media_type="application/x-x509-ca-cert", headers={
        "Content-Disposition": "attachment; filename=wifi-ca.crt"})


def _wifi_name() -> str:
    """The server name that phones check, taken from the RADIUS certificate."""
    try:
        cert = x509.load_pem_x509_certificate(Path(settings().radius_cert).read_bytes())
        return cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)[0]
    except (OSError, ValueError, IndexError, x509.ExtensionNotFound):
        return ""


class NoteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=10_000)


def _note(actor: Actor, nid: int) -> HelpNote:
    if not (n := actor.db.get(HelpNote, nid)):
        raise HTTPException(404, "Note not found")
    return n


@router.get("/help")
def notes(actor: Actor = Depends(need("help.view"))):
    return {"wifi_name": _wifi_name(), "notes": [
        {"id": n.id, "title": n.title, "body": n.body, "updated_by": n.updated_by, "updated_at": n.updated_at}
        for n in actor.db.scalars(select(HelpNote).order_by(HelpNote.id))]}


@router.post("/help", status_code=201)
def add(b: NoteIn, actor: Actor = Depends(need("help.edit"))):
    n = HelpNote(title=b.title, body=b.body, updated_by=actor.staff.username)
    actor.db.add(n)
    actor.log("Added help note", b.title)
    actor.db.commit()
    return {"id": n.id}


@router.put("/help/{nid}")
def edit(nid: int, b: NoteIn, actor: Actor = Depends(need("help.edit"))):
    n = _note(actor, nid)
    actor.log("Changed help note", b.title, before=n.title)
    n.title, n.body, n.updated_by, n.updated_at = b.title, b.body, actor.staff.username, utcnow()
    actor.db.commit()
    return {"id": n.id}


@router.delete("/help/{nid}")
def remove(nid: int, actor: Actor = Depends(need("help.edit"))):
    n = _note(actor, nid)
    actor.log("Removed help note", n.title, body=n.body)
    actor.db.delete(n)
    actor.db.commit()
    return {"ok": True}
