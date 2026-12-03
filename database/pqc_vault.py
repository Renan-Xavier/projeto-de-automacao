import base64
import hashlib
import json
import os
import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ENVELOPE_MAGIC = b"PQC1"
ENVELOPE_ALGORITHM = "X25519-MLKEM768-AES256GCM"
SIGNATURE_ALGORITHM = "ML-DSA-65"
_HKDF_SALT = b"autofinance-ai-pqc-backup-v1"


# --- Shamir's Secret Sharing over GF(256) (AES polynomial x^8 + x^4 + x^3 + x + 1) ---

def _gf_mul(a: int, b: int) -> int:
    res = 0
    for _ in range(8):
        if b & 1:
            res ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return res


def _gf_inv(a: int) -> int:
    if a == 0:
        raise ZeroDivisionError("Cannot invert 0 in GF(256)")
    # Fermat's little theorem in GF(2^8): a^254 = a^-1
    res = 1
    base = a
    exp = 254
    while exp:
        if exp & 1:
            res = _gf_mul(res, base)
        base = _gf_mul(base, base)
        exp >>= 1
    return res


def shamir_split(secret: bytes, threshold: int = 2, total_shares: int = 3) -> List[Tuple[int, bytes]]:
    """Splits a secret into `total_shares` information-theoretically secure GF(256) shares."""
    if not (2 <= threshold <= total_shares <= 255):
        raise ValueError("Require 2 <= threshold <= total_shares <= 255")

    shares = [bytearray(len(secret)) for _ in range(total_shares)]
    for idx, byte in enumerate(secret):
        coeffs = [byte] + list(os.urandom(threshold - 1))
        for s_idx in range(total_shares):
            x = s_idx + 1
            y = 0
            for coeff in reversed(coeffs):
                y = _gf_mul(y, x) ^ coeff
            shares[s_idx][idx] = y

    return [(i + 1, bytes(buf)) for i, buf in enumerate(shares)]


def shamir_combine(shares: List[Tuple[int, bytes]]) -> bytes:
    """Reconstructs a secret from k >= threshold GF(256) shares via Lagrange interpolation at x=0."""
    if len(shares) < 2:
        raise ValueError("At least 2 shares are required to reconstruct the secret")

    length = len(shares[0][1])
    xs = [x for x, _ in shares]
    if len(set(xs)) != len(xs) or any(not (1 <= x <= 255) for x in xs):
        raise ValueError("Share indices must be unique integers in 1..255")
    if any(len(data) != length for _, data in shares):
        raise ValueError("All shares must have identical byte length")

    # Precompute Lagrange basis values l_j(0)
    lagrange = []
    for j, xj in enumerate(xs):
        num = 1
        den = 1
        for m, xm in enumerate(xs):
            if m == j:
                continue
            num = _gf_mul(num, xm)
            den = _gf_mul(den, xm ^ xj)
        lagrange.append(_gf_mul(num, _gf_inv(den)))

    out = bytearray(length)
    for byte_idx in range(length):
        val = 0
        for (_, data), lj in zip(shares, lagrange):
            val ^= _gf_mul(data[byte_idx], lj)
        out[byte_idx] = val
    return bytes(out)


class PQCBackupVault:
    """
    Cofre criptografico pos-quantico para backups financeiros locais:
    - Confidencialidade: X25519 + ML-KEM-768 (FIPS 203) -> HKDF-SHA256 -> AES-256-GCM
    - Autenticidade/Integridade: ML-DSA-65 (FIPS 204)
    - Recuperacao de emergencia: Shamir's Secret Sharing sobre a semente mestra (32 bytes)
    """

    def __init__(self, master_seed: bytes) -> None:
        if len(master_seed) != 32:
            raise ValueError("Master seed must be exactly 32 bytes")
        self._master_seed = master_seed

        mldsa_seed = self._derive(b"mldsa65", 32)
        mlkem_seed = self._derive(b"mlkem768", 64)
        x25519_seed = self._derive(b"x25519", 32)

        self._sign_sk = mldsa.MLDSA65PrivateKey.from_seed_bytes(mldsa_seed)
        self._sign_pk = self._sign_sk.public_key()
        self._kem_sk = mlkem.MLKEM768PrivateKey.from_seed_bytes(mlkem_seed)
        self._kem_pk = self._kem_sk.public_key()
        self._x25519_sk = x25519.X25519PrivateKey.from_private_bytes(x25519_seed)
        self._x25519_pk = self._x25519_sk.public_key()

    def _derive(self, label: bytes, length: int) -> bytes:
        return HKDF(
            algorithm=hashes.SHA256(),
            length=length,
            salt=_HKDF_SALT,
            info=b"vault-key:" + label,
        ).derive(self._master_seed)

    @classmethod
    def load_or_create(cls, keys_dir: Path) -> "PQCBackupVault":
        keys_dir.mkdir(parents=True, exist_ok=True)
        seed_path = keys_dir / "master_seed.key"
        if seed_path.exists():
            seed = bytes.fromhex(seed_path.read_text(encoding="utf-8").strip())
        else:
            seed = os.urandom(32)
            seed_path.write_text(seed.hex(), encoding="utf-8")
        return cls(seed)

    @property
    def public_key_fingerprint(self) -> str:
        return hashlib.sha256(self._sign_pk.public_bytes_raw()).hexdigest()

    def export_emergency_shares(self, threshold: int = 2, total_shares: int = 3) -> List[Dict[str, Any]]:
        """Divide a semente mestra do cofre via Shamir (seguranca teorico-informacional)."""
        raw_shares = shamir_split(self._master_seed, threshold=threshold, total_shares=total_shares)
        return [
            {
                "index": idx,
                "threshold": threshold,
                "total": total_shares,
                "share_b64": base64.b64encode(data).decode("ascii"),
            }
            for idx, data in raw_shares
        ]

    @classmethod
    def from_emergency_shares(cls, share_records: List[Dict[str, Any]]) -> "PQCBackupVault":
        """Reconstroi o cofre PQC completo a partir de k fragmentos Shamir."""
        parsed = [
            (int(item["index"]), base64.b64decode(item["share_b64"], validate=True))
            for item in share_records
        ]
        master_seed = shamir_combine(parsed)
        return cls(master_seed)

    def seal_backup(self, plaintext_zst: bytes, backup_name: str) -> Tuple[bytes, Dict[str, Any]]:
        """Cifra o pacote .zst com X25519 + ML-KEM-768 + AES-256-GCM e assina com ML-DSA-65."""
        aad = f"autofinance-backup:{backup_name}".encode("utf-8")

        eph_sk = x25519.X25519PrivateKey.generate()
        eph_pk_raw = eph_sk.public_key().public_bytes_raw()
        x25519_ss = eph_sk.exchange(self._x25519_pk)
        mlkem_ss, mlkem_ct = self._kem_pk.encapsulate()

        dek = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=_HKDF_SALT,
            info=b"backup-dek:" + eph_pk_raw + self._x25519_pk.public_bytes_raw(),
        ).derive(x25519_ss + mlkem_ss)

        nonce = os.urandom(12)
        ciphertext = AESGCM(dek).encrypt(nonce, plaintext_zst, aad)

        header = json.dumps(
            {
                "v": 1,
                "alg": ENVELOPE_ALGORITHM,
                "x25519_epk": base64.b64encode(eph_pk_raw).decode("ascii"),
                "mlkem768_ct": base64.b64encode(mlkem_ct).decode("ascii"),
                "nonce": base64.b64encode(nonce).decode("ascii"),
            },
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")

        container = ENVELOPE_MAGIC + struct.pack(">I", len(header)) + header + ciphertext
        container_sha256 = hashlib.sha256(container).hexdigest()
        signature = self._sign_sk.sign(aad + b"|" + container)

        manifest = {
            "version": 1,
            "envelope_algorithm": ENVELOPE_ALGORITHM,
            "signature_algorithm": SIGNATURE_ALGORITHM,
            "sha256": container_sha256,
            "signature_b64": base64.b64encode(signature).decode("ascii"),
            "public_key_fingerprint": self.public_key_fingerprint,
        }
        return container, manifest

    def verify_and_open_backup(
        self,
        container: bytes,
        manifest: Dict[str, Any],
        backup_name: str,
    ) -> Tuple[bool, str, bytes]:
        """Verifica hash SHA-256, assinatura ML-DSA-65 e decifra o envelope hibrido ML-KEM-768."""
        aad = f"autofinance-backup:{backup_name}".encode("utf-8")

        actual_sha = hashlib.sha256(container).hexdigest()
        expected_sha = manifest.get("sha256", "")
        if actual_sha != expected_sha:
            return (
                False,
                f"Hash SHA-256 divergente! Calculado: {actual_sha[:8]} != Esperado: {expected_sha[:8]}",
                b"",
            )

        if manifest.get("signature_algorithm") != SIGNATURE_ALGORITHM:
            return False, "Algoritmo de assinatura PQC invalido no manifesto.", b""

        try:
            sig = base64.b64decode(manifest["signature_b64"], validate=True)
            self._sign_pk.verify(sig, aad + b"|" + container)
        except (InvalidSignature, KeyError, ValueError):
            return False, "Assinatura pos-quantica ML-DSA-65 invalida (possivel adulteracao)!", b""

        if not container.startswith(ENVELOPE_MAGIC) or len(container) < 8:
            return False, "Cabecalho de envelope PQC ausente ou corrompido.", b""

        try:
            (header_len,) = struct.unpack(">I", container[4:8])
            header = json.loads(container[8 : 8 + header_len].decode("utf-8"))
            ciphertext = container[8 + header_len :]

            if header.get("alg") != ENVELOPE_ALGORITHM:
                return False, f"Algoritmo de envelope nao suportado: {header.get('alg')}", b""

            eph_pk_raw = base64.b64decode(header["x25519_epk"], validate=True)
            mlkem_ct = base64.b64decode(header["mlkem768_ct"], validate=True)
            nonce = base64.b64decode(header["nonce"], validate=True)

            eph_pk = x25519.X25519PublicKey.from_public_bytes(eph_pk_raw)
            x25519_ss = self._x25519_sk.exchange(eph_pk)
            mlkem_ss = self._kem_sk.decapsulate(mlkem_ct)

            dek = HKDF(
                algorithm=hashes.SHA256(),
                length=32,
                salt=_HKDF_SALT,
                info=b"backup-dek:" + eph_pk_raw + self._x25519_pk.public_bytes_raw(),
            ).derive(x25519_ss + mlkem_ss)

            plaintext_zst = AESGCM(dek).decrypt(nonce, ciphertext, aad)
            return True, "Envelope PQC decifrado e assinatura ML-DSA-65 verificada.", plaintext_zst
        except Exception as exc:
            return False, f"Falha ao decifrar envelope pos-quantico: {exc}", b""
