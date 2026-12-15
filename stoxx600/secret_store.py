"""Stockage chiffré local de secrets (clé API FMP...).

Format du fichier : base64( salt(16) || iv(12) || ciphertext+AES-GCM tag ).
Dérivation de clé : PBKDF2-HMAC-SHA256, 100 000 itérations, clé AES-256.
Le même format est produit côté application HTML (WebCrypto PBKDF2 + AES-GCM).

⚠️ La passphrase n'est JAMAIS stockée : sans elle, le fichier est illisible.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PBKDF2_ITERATIONS = 100_000
SALT_SIZE = 16
IV_SIZE = 12


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_secret(plain: str, passphrase: str) -> str:
    """Chiffre `plain` avec la passphrase -> token base64 (salt||iv||ct)."""
    salt = os.urandom(SALT_SIZE)
    iv = os.urandom(IV_SIZE)
    key = _derive_key(passphrase, salt)
    ct = AESGCM(key).encrypt(iv, plain.encode("utf-8"), None)
    return base64.b64encode(salt + iv + ct).decode("ascii")


def decrypt_secret(token: str, passphrase: str) -> str:
    """Déchiffre un token produit par encrypt_secret (ou par l'app HTML)."""
    raw = base64.b64decode(token.encode("ascii"))
    salt, iv, ct = raw[:SALT_SIZE], raw[SALT_SIZE:SALT_SIZE + IV_SIZE], raw[SALT_SIZE + IV_SIZE:]
    key = _derive_key(passphrase, salt)
    return AESGCM(key).decrypt(iv, ct, None).decode("utf-8")


def save_encrypted(path: str | Path, plain: str, passphrase: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(encrypt_secret(plain, passphrase), encoding="ascii")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def load_encrypted(path: str | Path, passphrase: str) -> str:
    """Accepte un fichier base64 (texte) ou binaire brut (salt||iv||ct)."""
    raw = Path(path).read_bytes()
    try:
        token = raw.decode("ascii").strip()
        return decrypt_secret(token, passphrase)
    except UnicodeDecodeError:
        return decrypt_secret(base64.b64encode(raw).decode("ascii"), passphrase)
