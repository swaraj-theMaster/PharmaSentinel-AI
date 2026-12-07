"""Manual smoke test: sign in through the Auth emulator and call a few endpoints.

    .venv\\Scripts\\python tools\\smoke.py [email]
"""

import json
import sys

import httpx

AUTH = "http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1"
API = "http://127.0.0.1:8000/api/v1"


def token(email: str, password: str = "DemoOnly123!") -> str:
    r = httpx.post(f"{AUTH}/accounts:signInWithPassword", params={"key": "demo-local-key"},
                   json={"email": email, "password": password, "returnSecureToken": True})
    r.raise_for_status()
    return r.json()["idToken"]


if __name__ == "__main__":
    email = sys.argv[1] if len(sys.argv) > 1 else "manufacturer@demo.example"
    h = {"Authorization": f"Bearer {token(email)}"}
    for path in ["/system/status", "/me", "/dashboard", "/batches/eligibility"]:
        r = httpx.get(API + path, headers=h, timeout=30)
        print(path, r.status_code, json.dumps(r.json())[:400])
