"""A Google/Microsoft connection started in the computer software returns to it; one started in a browser does not."""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

from backend import desktop_oauth_return as dor

app = FastAPI()


@app.get("/x/start")
def start(n: str = "1"):
    return {"auth_url": f"https://accounts.google.com/auth?client_id=c&state=st{n}"}


@app.get("/x/callback")
def callback(state: str):
    return RedirectResponse("https://onenexa.in/settings/email?gmail_oauth=connected", status_code=302)


app.add_middleware(dor.DesktopOAuthReturnMiddleware)
client = TestClient(app)


def back(state):
    return client.get(f"/x/callback?state={state}&code=1", follow_redirects=False).headers["location"]


def test_software_connections_return_to_the_software_once():
    assert client.get("/x/start?n=7&desktop=1").json()["auth_url"].endswith("state=st7")
    assert back("st7") == "https://onenexa.in/desktop-return?next=%2Fsettings%2Femail%3Fgmail_oauth%3Dconnected"
    assert back("st7") == "https://onenexa.in/settings/email?gmail_oauth=connected"


def test_browser_connections_are_not_changed():
    client.get("/x/start?n=8")
    assert back("st8") == "https://onenexa.in/settings/email?gmail_oauth=connected"
