"""Refuse to publish forbidden wording, secrets, or real-looking personal data."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS = {
    ".git", "dev-venv", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", "dist",
    "build", ".eggs", "htmlcov", "node_modules", "pipetriage-sample",
}  # fmt: skip

SKIP_SUFFIXES = {
    ".pyc",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
}


def _p(*parts: str) -> str:
    return "".join(parts)


# Patterns that must never appear in the published tree.
FORBIDDEN = [
    (_p(r"\bF", r"-1\b"), "forbidden status wording"),
    (_p(r"\bF1 vis", r"a\b"), "forbidden status wording"),
    (_p(r"\bO", r"-1\b"), "forbidden status wording"),
    (_p(r"\bO", r"1\b"), "forbidden status wording"),
    (_p(r"(?i)\bim", r"migr", r"ation\b"), "forbidden status wording"),
    (_p(r"(?i)\bvis", r"a status\b"), "forbidden status wording"),
    (_p(r"(?i)\bH", r"-1B\b"), "forbidden status wording"),
    (r"(?i)project\s+\d+\s+of\s+\d+", "series numbering"),
    (r"(?i)project\s+0*\d+\s*/\s*0*\d+", "series numbering"),
    (r"(?i)\bpart\s+\d+\s+of\s+(?:the\s+)?(?:\d+|series)", "series numbering"),
    (r"NPM_TOKEN\s*=\s*\S+", "NPM_TOKEN value"),
    (r"PYPI_API_TOKEN\s*=\s*\S+", "PYPI_API_TOKEN value"),
    (r"HF_TOKEN\s*=\s*\S+", "HF_TOKEN value"),
    (r"OPENAI_API_KEY\s*=\s*\S+", "OPENAI_API_KEY value"),
    (r"\bgh[pousr]_[A-Za-z0-9]{20,}", "GitHub token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{20,}", "GitHub token"),
    (r"\bxox[abposr]-[0-9A-Za-z-]{10,}", "Slack token"),
    (r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b", "AWS access key"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\bsk-[A-Za-z0-9_-]{20,}", "API key"),
    (r"(?i)shaikbasha1437@.+\.(com|org|net|edu)", "personal email"),
    (r"(?i)basha\.shaik@", "personal email"),
    (r"(?i)@users\.noreply\.github\.com", "noreply commit email in tree"),
]

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
SAFE_DOMAIN = re.compile(
    r"(?i)(?:.+\.)?(?:example\.(?:com|org|net)|[a-z0-9-]+\.(?:example|invalid|test|localhost))"
)
NANP = re.compile(r"(?<![0-9])\(?([2-9][0-9]{2})\)?[ .-]([2-9][0-9]{2})[ .-]([0-9]{4})(?![0-9])")
SSN = re.compile(r"(?<![0-9-])([0-9]{3})-([0-9]{2})-([0-9]{4})(?![0-9-])")
IPV4 = re.compile(r"(?<![0-9.])((?:[0-9]{1,3}\.){3}[0-9]{1,3})(?![0-9.])")
DOC_IP = ("192.0.2.", "198.51.100.", "203.0.113.")
# Address shapes that are fine to publish: documentation ranges, loopback and private ranges
# used only in tests, and version-like strings.
ALLOWED_IP = re.compile(r"^(?:10\.|127\.|0\.|256\.|999\.|010\.)")
HOSTNAME = re.compile(r"(?i)\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|local|corp|lan)\b")
SAFE_HOST = re.compile(
    r"(?i)^(?:.+\.)?(?:example\.(?:com|org|net)|github\.com|github\.io|pypi\.org|shields\.io|"
    r"img\.shields\.io|langchain\.com|python\.org|mermaid\.js\.org|w3\.org)$"
)


def _iter_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        files.append(path)
    return files


def _problems(rel: str, text: str) -> list[str]:
    out: list[str] = []

    def add(pos: int, label: str, value: str) -> None:
        out.append(f"{rel}:{text[:pos].count(chr(10)) + 1}: {label}: {value!r}")

    for pattern, label in FORBIDDEN:
        for m in re.finditer(pattern, text):
            add(m.start(), label, m.group(0))
    for m in EMAIL.finditer(text):
        if not SAFE_DOMAIN.fullmatch(m.group(1)):
            add(m.start(), "email outside the reserved example domains", m.group(0))
    for m in NANP.finditer(text):
        if not (m.group(2) == "555" and m.group(3).startswith("01")):
            add(m.start(), "phone-shaped number", m.group(0))
    for m in SSN.finditer(text):
        add(m.start(), "SSN-shaped number", m.group(0))
    for m in IPV4.finditer(text):
        ip = m.group(1)
        if not ip.startswith(DOC_IP) and not ALLOWED_IP.match(ip):
            add(m.start(), "IP address outside the documentation ranges", ip)
    for m in HOSTNAME.finditer(text):
        if not SAFE_HOST.match(m.group(0)):
            add(m.start(), "hostname outside example.com", m.group(0))
    return out


def test_hygiene():
    failures: list[str] = []
    for path in _iter_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        failures += _problems(path.relative_to(ROOT).as_posix(), text)
    print(f"hygiene fail {len(failures)}")
    if failures:
        pytest.fail(f"hygiene fail {len(failures)}\n" + "\n".join(failures))


def test_the_checks_catch_problems():
    # Built from pieces so this file passes its own scan.
    bad = "\n".join(
        [
            "mail someone@" + "gmail" + ".com",
            "call 214-" + "867-5309",
            "ssn 219-" + "09-9999",
            "host 8.8." + "4.4",
            "box db." + "acme-corp" + ".com",
            "token gh" + "p_" + "a" * 36,
        ]
    )
    labels = {p.split(": ")[1] for p in _problems("x.txt", bad)}
    assert labels == {
        "email outside the reserved example domains", "phone-shaped number", "SSN-shaped number",
        "IP address outside the documentation ranges", "hostname outside example.com", "GitHub token",
    }, labels  # fmt: skip
