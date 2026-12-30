"""The sites that are blocked for one user."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from .. import sites
from ..deps import Actor, need
from ..models import SiteBlock
from .users import get_user

router = APIRouter(tags=["users"])


class SitesIn(BaseModel):
    sites: list[str] = Field(max_length=100)

    @field_validator("sites")
    @classmethod
    def names(cls, v):
        return sorted({sites.clean(x) for x in v})


@router.get("/users/{uid}/sites")
def sites_get(uid: int, actor: Actor = Depends(need("users.view"))):
    get_user(actor.db, uid)
    return {"apps": [{"site": k, "name": n} for k, (n, _) in sites.APPS.items()], "blocked": sites.blocked(actor.db, uid)}


@router.put("/users/{uid}/sites")
def sites_set(uid: int, b: SitesIn, actor: Actor = Depends(need("users.block"))):
    db, u = actor.db, get_user(actor.db, uid, lock=True)
    was, now = set(sites.blocked(db, uid)), set(b.sites)
    db.query(SiteBlock).filter(SiteBlock.user_id == uid, SiteBlock.site.in_(was - now)).delete()
    db.add_all(SiteBlock(user_id=uid, site=x) for x in now - was)
    if was != now:
        actor.log("Changed blocked sites", u.username, blocked=sorted(now - was), allowed=sorted(was - now))
    db.commit()
    return {"blocked": b.sites}
