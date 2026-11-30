"""Tokens signed in the test, for the real verifiers of system design 4.1.7 and 4.3.3.

A Firebase ID token is a JWT signed with RS256 by one of Google's keys; the verifier fetches the
keys' certificates from Google's address and checks the signature, the issuer, the audience and
the expiry. Here a key pair is made at run time (never written to a file), its certificate is
handed to the library in place of Google's, and every other address the library might try is
recorded so that a test can assert none was reached. Nothing leaves the machine.
"""

import base64
import json
import socket
import time
from datetime import UTC, datetime, timedelta

import firebase_admin
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from firebase_admin import _token_gen
from google.auth import crypt
from google.auth import jwt as google_jwt
from google.auth.credentials import AnonymousCredentials

# FirebaseVerifier gives its Firebase app this name (backend/api/verifier.py).
APP_NAME = "crowdtrust"
ISSUER = "https://securetoken.google.com/"
# The addresses of this machine: the only ones a test may connect to.
LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost")
REAL_CONNECT = socket.socket.connect


def new_key() -> rsa.RSAPrivateKey:
    """A key pair made for one test run and kept in memory only."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certificate_of(key: rsa.RSAPrivateKey) -> str:
    """A self-signed X.509 certificate of the key's public half, in PEM, the form in which Google
    publishes the certificates of its signing keys."""
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test signer")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")


def claims_of(project: str, uid: str, email: str, verified: bool = True, age_s: int = 10) -> dict:
    """The claims of a Firebase ID token for `project`, issued `age_s` seconds ago and valid for
    an hour from then, as Firebase Authentication writes them."""
    issued = int(time.time()) - age_s
    return {
        "iss": ISSUER + project,
        "aud": project,
        "auth_time": issued,
        "sub": uid,
        "iat": issued,
        "exp": issued + 3600,
        "email": email,
        "email_verified": verified,
        "firebase": {"identities": {"email": [email]}, "sign_in_provider": "password"},
    }


def signed(key: rsa.RSAPrivateKey, kid: str, claims: dict) -> str:
    """The claims signed with RS256 by `key`, the header naming the key id `kid`."""
    signer = crypt.RSASigner(key, key_id=kid)
    return google_jwt.encode(signer, claims).decode("ascii")


def unsigned(kid: str, claims: dict) -> str:
    """The claims with the header alg "none" and an empty signature: a token anyone can write."""
    header = {"alg": "none", "typ": "JWT", "kid": kid}
    parts = [_segment(header), _segment(claims), ""]
    return ".".join(parts)


def _segment(value: dict) -> str:
    text = json.dumps(value, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(text).rstrip(b"=").decode("ascii")


def forget_firebase_app() -> None:
    """Removes the Firebase app FirebaseVerifier made, if any, so that the next verifier makes a
    new one: the library keeps one app per name for the whole process."""
    try:
        app = firebase_admin.get_app(APP_NAME)
    except ValueError:
        return
    firebase_admin.delete_app(app)


class GoogleKeys:
    """Stands in for Google's address of the Firebase signing certificates: the library asks
    `fetch` for them, and gets the certificates given here. Any other address is recorded in
    `stray` and refused, and so is any request that reaches the library's own HTTP transport."""

    def __init__(self, certificates: dict[str, str]):
        self.certificates = certificates
        self.fetched = 0
        self.stray: list[str] = []

    def fetch(self, request, certs_url):
        if certs_url != _token_gen.ID_TOKEN_CERT_URI:
            self.stray.append(certs_url)
            raise AssertionError(f"a test reached {certs_url}")
        self.fetched += 1
        return dict(self.certificates)

    def transport(self, url, *args, **kwargs):
        self.stray.append(url)
        raise AssertionError(f"a test reached {url}")

    def default_credentials(self, *args, **kwargs):
        """The platform's own credentials (on Cloud Run, the service account's), which the library
        loads on its first call; here anonymous ones, so it never asks a metadata server."""
        return AnonymousCredentials(), None

    def connect(self, sock, address):
        """Any connection a test opens: one to this machine goes ahead, any other is recorded and
        refused."""
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in LOCAL_HOSTS:
            self.stray.append(str(address))
            raise OSError(f"a test tried to reach {address}")
        return REAL_CONNECT(sock, address)

    def install(self, monkeypatch) -> None:
        """Puts this stand-in in the one place the library fetches certificates, closes its HTTP
        transport, gives it credentials, and refuses any connection off the machine."""
        monkeypatch.setattr("google.oauth2.id_token._fetch_certs", self.fetch)
        monkeypatch.setattr(_token_gen.CertificateFetchRequest, "__call__", self.transport)
        monkeypatch.setattr("google.auth.default", self.default_credentials)
        keys = self
        monkeypatch.setattr(
            socket.socket, "connect", lambda sock, address: keys.connect(sock, address)
        )
