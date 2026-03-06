import hmac
import hashlib
import json
import requests
import os
from dotenv import load_dotenv

load_dotenv()

SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "code_analyzer_secret")
URL = "http://127.0.0.1:8000/github-webhook"

payload = {
    "action": "opened",
    "pull_request": {
        "number": 1,
        "html_url": "https://github.com/AnUrAg13ui/anurag_portfolio/pull/1",
        "head": {"sha": "mock-sha"}
    },
    "repository": {
        "full_name": "AnUrAg13ui/anurag_portfolio"
    }
}

body = json.dumps(payload).encode()
signature = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()

headers = {
    "X-GitHub-Event": "pull_request",
    "X-Hub-Signature-256": f"sha256={signature}",
    "Content-Type": "application/json"
}

print(f"Sending mock PR webhook to {URL}...")
response = requests.post(URL, data=body, headers=headers)

print(f"Status: {response.status_code}")
print(f"Response: {response.json()}")
