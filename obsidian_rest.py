import logging
import os
import urllib3

import requests

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger("obsidian-rest")


def _api_key():
    key = os.environ.get("OBSIDIAN_REST_API_KEY")
    if not key:
        raise RuntimeError("OBSIDIAN_REST_API_KEY environment variable is not set")
    return key


def _base_url():
    return os.environ.get("OBSIDIAN_REST_URL", "https://127.0.0.1:27124")


def _auth_headers():
    return {"Authorization": f"Bearer {_api_key()}"}


def check_connection():
    try:
        resp = requests.get(
            f"{_base_url()}/",
            headers=_auth_headers(),
            verify=False,
            timeout=5,
        )
        return resp.status_code == 200
    except requests.ConnectionError:
        return False


def get_note(path):
    resp = requests.get(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Accept": "text/markdown"},
        verify=False,
        timeout=10,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.text


def create_note(path, content):
    resp = requests.put(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def update_note(path, content):
    resp = requests.put(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def append_to_note(path, content):
    resp = requests.post(
        f"{_base_url()}/vault/{path}",
        headers={**_auth_headers(), "Content-Type": "text/markdown"},
        data=content.encode("utf-8"),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()


def note_exists(path):
    resp = requests.head(
        f"{_base_url()}/vault/{path}",
        headers=_auth_headers(),
        verify=False,
        timeout=10,
    )
    return resp.status_code != 404


def search(query):
    resp = requests.post(
        f"{_base_url()}/search/simple/",
        params={"query": query, "contextLength": 100},
        headers=_auth_headers(),
        verify=False,
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()


def find_note(folder, date_prefix, title_keywords):
    results = search(f"{date_prefix} {' '.join(title_keywords)}")
    title_words = set(w.lower() for w in title_keywords)
    best_match = None
    best_score = 0.0

    for result in results:
        filename = result.get("filename", "")
        if not filename.startswith(folder):
            continue
        if date_prefix not in filename:
            continue

        stem = filename.rsplit("/", 1)[-1]
        if stem.endswith(".md"):
            stem = stem[:-3]
        note_title_part = stem[len(date_prefix):].strip(" -").lower()
        note_words = set(note_title_part.split())

        if not note_words or not title_words:
            continue

        overlap = title_words & note_words
        score = len(overlap) / min(len(title_words), len(note_words))

        if score >= 0.75 and score > best_score:
            best_score = score
            best_match = filename

    return best_match
