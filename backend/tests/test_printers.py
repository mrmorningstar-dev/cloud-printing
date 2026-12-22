from sqlalchemy import update

from app.db import now
from app.models import Pairing

from .conftest import PRINTER, client


async def test_pairing_steps(owner, db):
    pc = client()
    p = (await pc.post("/pairings", json={"machine_name": "Desk", "os": "Windows 11"})).json()
    ask = {"grant": "pairing", "device_code": p["device_code"]}
    assert (await pc.post("/agent/token", json=ask)).json()["error"]["code"] == "pairing_pending"
    shown = (await owner.get(f"/pairings/{p['user_code'].lower()}")).json()
    assert shown == {"machine_name": "Desk", "os": "Windows 11"}
    assert (await client().post(f"/pairings/{p['user_code']}/approve")).status_code == 401
    assert (await owner.post(f"/pairings/{p['user_code']}/approve")).status_code == 201
    assert (await owner.post(f"/pairings/{p['user_code']}/approve")).status_code == 404

    # The first answer may get lost, so the PC can ask again until it has used its secret.
    first = (await pc.post("/agent/token", json=ask)).json()["agent_secret"]
    second = (await pc.post("/agent/token", json=ask)).json()["agent_secret"]
    use = {"grant": "secret", "agent_secret": first}
    assert (await pc.post("/agent/token", json=use)).status_code == 401
    use["agent_secret"] = second
    assert (await pc.post("/agent/token", json=use)).status_code == 200
    assert (await pc.post("/agent/token", json=ask)).status_code == 400


async def test_expired_pairing_code(owner, db):
    p = (await client().post("/pairings", json={"machine_name": "Desk"})).json()
    await db.execute(update(Pairing).values(expires_at=now()))
    await db.commit()
    assert (await owner.post(f"/pairings/{p['user_code']}/approve")).status_code == 404


async def test_bad_agent_tokens(pc):
    good = pc.headers["Authorization"]
    for bad in ("", "Bearer", "Bearer a.b.c", "Basic x", good[:-1] + "x", good + "é"):
        r = await pc.post("/agent/jobs/claim", headers={"Authorization": bad.encode()})
        assert r.status_code == 401


async def test_printer_list_follows_the_pc(owner, pc, printer):
    # A new printer stays off, and a removed one is no longer usable but keeps its settings.
    other = PRINTER | {"local_name": "Canon"}
    await pc.put("/agent/printers", json={"printers": [other]})
    by_name = {p["name"]: p for p in (await owner.get("/printers")).json()}
    assert (by_name["Canon"]["enabled"], by_name["Canon"]["online"]) == (False, False)
    assert (by_name["HP LaserJet"]["installed"], by_name["HP LaserJet"]["online"]) == (False, False)
    await pc.put("/agent/printers", json={"printers": [PRINTER]})
    back = (await owner.get(f"/printers/{printer}")).json()
    assert back["online"] and back["id"] == printer


async def test_sharing_and_roles(owner, sign_up, printer):
    friend = await sign_up("friend")
    assert (await friend.get("/printers")).json() == []
    assert (await friend.get(f"/printers/{printer}")).status_code == 404

    url = f"/printers/{printer}/shares"
    share = (await owner.post(url, json={"email": "Friend@example.com"})).json()
    [seen] = (await friend.get("/printers")).json()
    assert seen["role"] == "print" and "local_name" not in seen
    assert seen["owner_name"] == "owner"
    assert (await friend.patch(f"/printers/{printer}", json={"name": "x"})).status_code == 403
    assert (await friend.post(f"/printers/{printer}/test")).status_code == 403

    await owner.post(url, json={"email": "friend@example.com", "role": "manage"})
    assert (await friend.patch(f"/printers/{printer}", json={"name": "Hall"})).status_code == 200
    # A manager still cannot see or change who has access.
    assert (await friend.get(url)).status_code == 403
    assert (await friend.post(url, json={"email": "x@example.com"})).status_code == 403

    assert (await owner.delete(f"{url}/{share['id']}")).status_code == 204
    assert (await friend.get("/printers")).json() == []


async def test_sharing_before_the_person_signs_up(owner, sign_up, printer):
    await owner.post(f"/printers/{printer}/shares", json={"email": "later@example.com"})
    later = await sign_up("later")
    assert len((await later.get("/printers")).json()) == 1


async def test_disconnecting_a_pc(owner, pc, printer, sign_up):
    printing = await owner.print(printer)
    claim = await pc.claim()
    await pc.report(claim, "printing")
    waiting = await owner.print(printer)
    [agent] = (await owner.get("/agents")).json()
    other = await sign_up("other")
    assert (await other.delete(f"/agents/{agent['id']}")).status_code == 404
    assert (await owner.delete(f"/agents/{agent['id']}")).status_code == 204

    assert (await pc.post("/agent/jobs/claim")).status_code == 401
    r = await pc.post("/agent/token", json={"grant": "secret", "agent_secret": pc.secret})
    assert r.json()["error"]["code"] == "agent_removed"
    assert (await owner.get("/printers")).json() == []
    assert (await owner.job(printing["id"]))["state"] == "needs_attention"
    assert (await owner.job(waiting["id"]))["state"] == "cancelled"
