import io
import json
import os
import tarfile
import hashlib
import sqlite3
import shutil
import tempfile
from pathlib import Path
from typing import Tuple, Dict, Any, List, Optional
import zstandard as zstd

from config.settings import (
    DB_COBRANCA_PATH,
    DB_DESPESAS_PATH,
    BACKUP_CURTO_ZST,
    BACKUP_CURTO_SHA,
    BACKUP_LONGO_ZST,
    BACKUP_LONGO_SHA,
    BACKUPS_DIR,
    KEYS_DIR,
)
from database.pqc_vault import PQCBackupVault


class BackupEngine:
    """
    Motor de Backup Redundante com Compressao Zstandard (Nivel 10),
    Cifragem Pos-Quantica Hibrida (X25519 + ML-KEM-768 + AES-256-GCM)
    e Assinatura Digital ML-DSA-65 (FIPS 204), com recuperacao de emergencia via Shamir.
    """

    def __init__(self, vault: Optional[PQCBackupVault] = None):
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        self.vault = vault or PQCBackupVault.load_or_create(KEYS_DIR)

    @staticmethod
    def calcular_sha256(arquivo_path: Path) -> str:
        """Calcula o hash SHA-256 em blocos para seguranca de memoria."""
        hasher = hashlib.sha256()
        with open(arquivo_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def _criar_snapshot_banco(self, src_db: Path, dest_db: Path):
        """Usa a API nativa de backup do SQLite para obter um snapshot consistente mesmo sob gravacao."""
        if not src_db.exists():
            return
        conn_src = sqlite3.connect(str(src_db))
        conn_dest = sqlite3.connect(str(dest_db))
        with conn_dest:
            conn_src.backup(conn_dest)
        conn_dest.close()
        conn_src.close()

    def gerar_backup_pacote(self, destino_zst: Path, destino_sha: Path) -> str:
        """
        Cria um snapshot consistente dos bancos operacionais, empacota em tar,
        comprime com Zstandard nivel 10, cifra com envelope hibrido ML-KEM-768
        e grava o manifesto assinado com ML-DSA-65.
        """
        temp_dir = Path(tempfile.mkdtemp(prefix="autofinance_backup_"))
        try:
            snap_cobranca = temp_dir / "operacional_cobranca.db"
            snap_despesas = temp_dir / "operacional_despesas.db"

            self._criar_snapshot_banco(DB_COBRANCA_PATH, snap_cobranca)
            self._criar_snapshot_banco(DB_DESPESAS_PATH, snap_despesas)

            tar_path = temp_dir / "bundle.tar"
            with tarfile.open(tar_path, "w") as tar:
                if snap_cobranca.exists():
                    tar.add(snap_cobranca, arcname="operacional_cobranca.db")
                if snap_despesas.exists():
                    tar.add(snap_despesas, arcname="operacional_despesas.db")

            # Compressao Zstandard Nivel 10 em memoria antes da cifragem PQC
            cctx = zstd.ZstdCompressor(level=10)
            compressed_buf = io.BytesIO()
            with open(tar_path, "rb") as f_in:
                cctx.copy_stream(f_in, compressed_buf)

            container_bytes, manifest = self.vault.seal_backup(
                compressed_buf.getvalue(),
                backup_name=destino_zst.name,
            )

            destino_zst.write_bytes(container_bytes)
            destino_sha.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

            return manifest["sha256"]
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def gerar_kit_emergencia_shamir(self, threshold: int = 2, total_shares: int = 3) -> List[Dict[str, Any]]:
        """Divide a semente mestra PQC em fragmentos Shamir (k de n) para contingencia."""
        return self.vault.export_emergency_shares(threshold=threshold, total_shares=total_shares)

    def restaurar_com_shares_emergencia(self, share_records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Reconstroi o cofre PQC via quorum Shamir e aciona o Reset de Emergencia."""
        self.vault = PQCBackupVault.from_emergency_shares(share_records)
        return self.executar_reset_emergencia()

    def processar_gatilho_envio(self, total_enviados: int) -> Optional[str]:
        """
        Gatilho chamado a cada e-mail enviado:
        - A cada 2 envios: atualiza backup_curto_2.zst
        - A cada 10 envios: atualiza backup_longo_10.zst
        """
        resultado = None
        if total_enviados > 0 and total_enviados % 2 == 0:
            hash_curto = self.gerar_backup_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
            resultado = f"Backup PQC 2 em 2 gerado: {hash_curto[:8]}"

        if total_enviados > 0 and total_enviados % 10 == 0:
            hash_longo = self.gerar_backup_pacote(BACKUP_LONGO_ZST, BACKUP_LONGO_SHA)
            resultado = f"Backup PQC 10 em 10 consolidado: {hash_longo[:8]}"

        return resultado

    def validar_integridade_pacote(self, zst_path: Path, sha_path: Path) -> Tuple[bool, str, Optional[Path]]:
        """
        Valida:
        1. Existencia dos arquivos
        2. Manifesto PQC (SHA-256 + assinatura ML-DSA-65 + decifragem X25519/ML-KEM-768)
           ou fallback de leitura para .sha256 legado em texto puro
        3. Descompressao Zstandard
        4. PRAGMA integrity_check em cada banco SQLite extraido
        """
        if not zst_path.exists() or not sha_path.exists():
            return False, "Arquivos de backup ou manifesto nao encontrados.", None

        raw_manifest = sha_path.read_text(encoding="utf-8").strip()
        container_bytes = zst_path.read_bytes()

        if raw_manifest.startswith("{"):
            try:
                manifest = json.loads(raw_manifest)
            except json.JSONDecodeError as exc:
                return False, f"Manifesto PQC corrompido: {exc}", None

            ok_pqc, msg_pqc, zst_plaintext = self.vault.verify_and_open_backup(
                container_bytes,
                manifest,
                backup_name=zst_path.name,
            )
            if not ok_pqc:
                return False, msg_pqc, None
        else:
            hash_calculado = hashlib.sha256(container_bytes).hexdigest()
            if hash_calculado != raw_manifest:
                return (
                    False,
                    f"Hash SHA-256 divergente! Calculado: {hash_calculado[:8]} != Esperado: {raw_manifest[:8]}",
                    None,
                )
            zst_plaintext = container_bytes

        # Descompacta em pasta temporaria
        extract_dir = Path(tempfile.mkdtemp(prefix="check_restore_"))
        try:
            dctx = zstd.ZstdDecompressor()
            tar_temp = extract_dir / "uncompressed.tar"

            with open(tar_temp, "wb") as f_out:
                dctx.copy_stream(io.BytesIO(zst_plaintext), f_out)

            with tarfile.open(tar_temp, "r") as tar:
                tar.extractall(extract_dir)

            # Executa PRAGMA integrity_check nos bancos extraidos
            for db_file in extract_dir.glob("*.db"):
                conn = sqlite3.connect(str(db_file))
                cursor = conn.cursor()
                cursor.execute("PRAGMA integrity_check;")
                check_result = cursor.fetchone()[0]
                conn.close()
                if check_result != "ok":
                    return False, f"Falha no PRAGMA integrity_check em {db_file.name}: {check_result}", None

            return True, "Pacote PQC integro, autenticado e aprovado em todas as checagens.", extract_dir
        except Exception as e:
            shutil.rmtree(extract_dir, ignore_errors=True)
            return False, f"Erro na descompressao ou leitura do pacote: {str(e)}", None

    def executar_reset_emergencia(self) -> Dict[str, Any]:
        """
        Lógica completa de Reset:
        1. Tenta restaurar backup_curto_2.zst
        2. Se corrompido, aciona fallback para backup_longo_10.zst
        3. Restaura os bancos para data/db/
        """
        sucesso_curto, msg_curto, dir_curto = self.validar_integridade_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)

        if sucesso_curto and dir_curto:
            try:
                self._aplicar_restauracao(dir_curto)
                return {
                    "sucesso": True,
                    "tipo": "CURTO_2_EM_2",
                    "mensagem": "Restaurado com sucesso a partir do backup curto de 2 em 2."
                }
            finally:
                shutil.rmtree(dir_curto, ignore_errors=True)

        # Fallback automatico para o backup longo de 10 em 10
        sucesso_longo, msg_longo, dir_longo = self.validar_integridade_pacote(BACKUP_LONGO_ZST, BACKUP_LONGO_SHA)

        if sucesso_longo and dir_longo:
            try:
                self._aplicar_restauracao(dir_longo)
                return {
                    "sucesso": True,
                    "tipo": "FALLBACK_LONGO_10_EM_10",
                    "mensagem": f"Backup curto falhou ({msg_curto}). Fallback para backup longo de 10 em 10 executado com integridade total!"
                }
            finally:
                shutil.rmtree(dir_longo, ignore_errors=True)

        return {
            "sucesso": False,
            "tipo": "FALHA_TOTAL",
            "mensagem": f"Falha critica: Nenhum backup valido disponivel. (Curto: {msg_curto} | Longo: {msg_longo})"
        }

    def _aplicar_restauracao(self, staging_dir: Path):
        """Restaura os bancos operacionais via SQLite Backup API evitando conflitos de lock no Windows."""
        for db_file in staging_dir.glob("*.db"):
            dest = DB_COBRANCA_PATH if "cobranca" in db_file.name else DB_DESPESAS_PATH
            src_conn = sqlite3.connect(str(db_file))
            dest_conn = sqlite3.connect(str(dest), timeout=30.0)
            try:
                dest_conn.execute("PRAGMA journal_mode=WAL;")
                with dest_conn:
                    src_conn.backup(dest_conn)
            finally:
                src_conn.close()
                dest_conn.close()
