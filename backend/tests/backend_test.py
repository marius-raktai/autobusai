import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://transit-scheduler-5.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN = {"email": "admin@autobusai.lt", "password": "admin123"}
DISP = {"email": "dispeceris@autobusai.lt", "password": "dispatch123"}
DRV = {"email": "vairuotojas@autobusai.lt", "password": "driver123"}


def _login(creds):
    r = requests.post(f"{API}/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, f"login failed {r.status_code}: {r.text}"
    return r.json()["token"], r.json()


def _h(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def admin():
    return _login(ADMIN)


@pytest.fixture(scope="session")
def dispatcher():
    return _login(DISP)


@pytest.fixture(scope="session")
def driver():
    return _login(DRV)


# ---- Auth ----
class TestAuth:
    def test_login_admin(self):
        t, u = _login(ADMIN)
        assert u["role"] == "admin" and u["email"] == ADMIN["email"]

    def test_login_dispatcher(self):
        t, u = _login(DISP)
        assert u["role"] == "dispatcher"

    def test_login_driver(self):
        t, u = _login(DRV)
        assert u["role"] == "driver"

    def test_login_wrong_password(self):
        r = requests.post(f"{API}/auth/login", json={"email": ADMIN["email"], "password": "bad"}, timeout=30)
        assert r.status_code == 401

    def test_me(self, admin):
        token, _ = admin
        r = requests.get(f"{API}/auth/me", headers=_h(token), timeout=30)
        assert r.status_code == 200
        assert r.json()["role"] == "admin"

    def test_me_no_token(self):
        r = requests.get(f"{API}/auth/me", timeout=30)
        assert r.status_code == 401

    def test_register_and_duplicate(self, admin):
        import uuid as u
        email = f"test_{u.uuid4().hex[:8]}@test.lt"
        r = requests.post(f"{API}/auth/register", json={
            "email": email, "password": "pass1234", "name": "TEST User", "role": "driver"
        }, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["email"] == email
        # duplicate
        r2 = requests.post(f"{API}/auth/register", json={
            "email": email, "password": "pass1234", "name": "TEST User", "role": "driver"
        }, timeout=30)
        assert r2.status_code == 400
        # cleanup
        token, _ = admin
        uid = r.json()["id"]
        requests.delete(f"{API}/users/{uid}", headers=_h(token), timeout=30)


# ---- Users ----
class TestUsers:
    def test_list_users_admin(self, admin):
        t, _ = admin
        r = requests.get(f"{API}/users", headers=_h(t), timeout=30)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_list_drivers_dispatcher(self, dispatcher):
        t, _ = dispatcher
        r = requests.get(f"{API}/users/drivers", headers=_h(t), timeout=30)
        assert r.status_code == 200
        assert all(u["role"] == "driver" for u in r.json())

    def test_driver_cannot_list_users(self, driver):
        t, _ = driver
        r = requests.get(f"{API}/users", headers=_h(t), timeout=30)
        assert r.status_code == 403


# ---- Buses ----
class TestBuses:
    def test_bus_crud_admin(self, admin):
        t, _ = admin
        payload = {"plate_number": "TEST001", "model": "MAN", "capacity": 50, "status": "idle"}
        r = requests.post(f"{API}/buses", headers=_h(t), json=payload, timeout=30)
        assert r.status_code == 200, r.text
        bid = r.json()["id"]
        # get
        r2 = requests.get(f"{API}/buses", headers=_h(t), timeout=30)
        assert any(b["id"] == bid for b in r2.json())
        # update
        r3 = requests.put(f"{API}/buses/{bid}", headers=_h(t),
                          json={**payload, "capacity": 60, "status": "active"}, timeout=30)
        assert r3.status_code == 200
        assert r3.json()["capacity"] == 60
        # delete
        r4 = requests.delete(f"{API}/buses/{bid}", headers=_h(t), timeout=30)
        assert r4.status_code == 200

    def test_driver_cannot_create_bus(self, driver):
        t, _ = driver
        r = requests.post(f"{API}/buses", headers=_h(t),
                          json={"plate_number": "X", "model": "Y", "capacity": 10}, timeout=30)
        assert r.status_code == 403

    def test_dispatcher_can_create_but_not_delete_bus(self, dispatcher, admin):
        td, _ = dispatcher
        ta, _ = admin
        r = requests.post(f"{API}/buses", headers=_h(td),
                          json={"plate_number": "TESTD01", "model": "Volvo", "capacity": 40}, timeout=30)
        assert r.status_code == 200
        bid = r.json()["id"]
        r2 = requests.delete(f"{API}/buses/{bid}", headers=_h(td), timeout=30)
        assert r2.status_code == 403
        # cleanup as admin
        requests.delete(f"{API}/buses/{bid}", headers=_h(ta), timeout=30)


# ---- Routes ----
class TestRoutes:
    def test_route_crud(self, admin):
        t, _ = admin
        payload = {"name": "TEST Route", "code": "T1",
                   "stops": [{"name": "A", "time": "08:00"}, {"name": "B", "time": "09:00"}],
                   "duration_min": 60}
        r = requests.post(f"{API}/routes", headers=_h(t), json=payload, timeout=30)
        assert r.status_code == 200
        rid = r.json()["id"]
        r2 = requests.put(f"{API}/routes/{rid}", headers=_h(t),
                          json={**payload, "name": "TEST Route Updated"}, timeout=30)
        assert r2.json()["name"] == "TEST Route Updated"
        r3 = requests.delete(f"{API}/routes/{rid}", headers=_h(t), timeout=30)
        assert r3.status_code == 200


# ---- Shifts ----
class TestShifts:
    def test_shift_lifecycle(self, admin, driver):
        ta, _ = admin
        td, du = driver
        # need driver id
        drivers = requests.get(f"{API}/users/drivers", headers=_h(ta), timeout=30).json()
        driver_id = next(d["id"] for d in drivers if d["email"] == DRV["email"])
        # create bus and route
        b = requests.post(f"{API}/buses", headers=_h(ta),
                          json={"plate_number": "TESTSH1", "model": "MB", "capacity": 40}, timeout=30).json()
        rt = requests.post(f"{API}/routes", headers=_h(ta),
                           json={"name": "TEST SH Route", "code": "TS1", "stops": [], "duration_min": 30}, timeout=30).json()
        from datetime import datetime, timezone
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        s = requests.post(f"{API}/shifts", headers=_h(ta), json={
            "driver_id": driver_id, "bus_id": b["id"], "route_id": rt["id"],
            "date": today, "start_time": "08:00", "end_time": "12:00"
        }, timeout=30)
        assert s.status_code == 200, s.text
        sid = s.json()["id"]
        assert s.json()["driver_id"] == driver_id
        # driver sees it in /my
        mine = requests.get(f"{API}/shifts/my", headers=_h(td), timeout=30)
        assert mine.status_code == 200
        assert any(x["id"] == sid for x in mine.json())
        # start
        r = requests.post(f"{API}/shifts/{sid}/start", headers=_h(td), timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "in_progress"
        # occupancy
        r = requests.post(f"{API}/shifts/{sid}/occupancy", headers=_h(td),
                          json={"passengers": 25}, timeout=30)
        assert r.status_code == 200 and r.json()["passengers"] == 25
        # complete
        r = requests.post(f"{API}/shifts/{sid}/complete", headers=_h(td), timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "completed"
        # cleanup
        requests.delete(f"{API}/shifts/{sid}", headers=_h(ta), timeout=30)
        requests.delete(f"{API}/buses/{b['id']}", headers=_h(ta), timeout=30)
        requests.delete(f"{API}/routes/{rt['id']}", headers=_h(ta), timeout=30)


# ---- Dashboard ----
class TestDashboard:
    def test_stats(self, admin):
        t, _ = admin
        r = requests.get(f"{API}/dashboard/stats", headers=_h(t), timeout=30)
        assert r.status_code == 200
        data = r.json()
        for key in ["total_buses", "active_buses", "total_drivers", "total_routes",
                    "today_shifts", "in_progress", "completed", "scheduled", "avg_occupancy"]:
            assert key in data
