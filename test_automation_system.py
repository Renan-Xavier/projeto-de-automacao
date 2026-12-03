import os
import unittest
from pathlib import Path

from config.settings import (
    DB_COBRANCA_PATH,
    DB_DESPESAS_PATH,
    DB_ANALITICO_PATH,
    BACKUP_CURTO_ZST,
    BACKUP_CURTO_SHA,
    BACKUP_LONGO_ZST,
    BACKUP_LONGO_SHA,
    PLANILHA_ENTRADA_COBRANCA
)
from database.db_manager import DatabaseManager
from database.backup_engine import BackupEngine
from core.danfe_bot_adapter import DanfeBotAdapter
from core.validator import DocumentValidator
from core.llm_manager import LLMManager
from core.outbound_billing import OutboundBillingProcessor
from core.inbound_expenses import InboundExpensesProcessor
import seed_test_data


class TestAutomationSystem(unittest.TestCase):
    """
    Bateria de testes automatizados de ponta a ponta:
    - Modo WAL nos 3 bancos isolados
    - Trava deterministica do Validador de Documentos Fiscais
    - Motor de backup de 2 em 2 e 10 em 10
    - Corrupcao intencional do backup curto e prova de FALLBACK automatico para o backup longo de 10
    """

    @classmethod
    def setUpClass(cls):
        # Semeia dados limpos de teste
        seed_test_data.gerar_planilha_cobranca()
        seed_test_data.gerar_amostra_inbox_despesas()

    def setUp(self):
        self.db = DatabaseManager()
        self.backup = BackupEngine()
        self.llm = LLMManager(perfil_padrao="1GB")
        self.danfe = DanfeBotAdapter()
        self.validator = DocumentValidator()

    def test_01_bancos_em_modo_wal(self):
        """Verifica se os 3 bancos de dados estao operando em modo WAL para alta concorrencia."""
        for path in [DB_COBRANCA_PATH, DB_DESPESAS_PATH, DB_ANALITICO_PATH]:
            conn = self.db.get_connection(path)
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode;")
            modo = cursor.fetchone()[0]
            conn.close()
            self.assertEqual(modo.lower(), "wal", f"Banco {path.name} deveria estar em modo WAL mas retornou {modo}")
        print("[OK] Teste 1: Todos os 3 bancos SQLite isolados operando em modo WAL.")

    def test_02_danfe_adapter_e_validador_deterministico(self):
        """Testa geracao da DANFE e trava de seguranca caso haja divergencia cadastral ou de valor."""
        empresa_teste = {
            "empresa": "Empresa Teste Auditoria SA",
            "cnpj": "99.888.777/0001-66",
            "email": "teste@auditoria.com.br",
            "valor": 1500.00
        }

        # 1. Gera DANFE
        sucesso, status, caminho_pdf = self.danfe.check_or_generate_danfe(empresa_teste, self.llm)
        self.assertTrue(sucesso)
        self.assertTrue(caminho_pdf.exists())

        # 2. Validacao com dados corretos -> DEVE PASSAR
        valido, motivo, dados = self.validator.validar_documento_contra_planilha(caminho_pdf, empresa_teste)
        self.assertTrue(valido, f"Deveria validar mas falhou: {motivo}")

        # 3. Validacao com valor divergente no Excel -> DEVE BLOQUEAR
        empresa_adulterada = dict(empresa_teste)
        empresa_adulterada["valor"] = 9999.00
        valido_bloqueio, motivo_bloqueio, _ = self.validator.validar_documento_contra_planilha(caminho_pdf, empresa_adulterada)
        self.assertFalse(valido_bloqueio, "Validador deveria ter bloqueado valor divergente!")
        self.assertIn("Valor divergente", motivo_bloqueio)
        print("[OK] Teste 2: DanfeBotAdapter e DocumentValidator bloquearam divergencia deterministica com sucesso.")

    def test_03_motor_backup_e_fallback_corrupcao(self):
        """
        Testa a esteira de backups:
        1. Gera backup curto de 2 em 2
        2. Gera backup longo de 10 em 10
        3. Corrompe o backup curto
        4. Dispara o Reset de Emergencia e prova que o fallback restaura o backup longo
        """
        # Simula geracao do backup de 2 em 2
        hash_curto = self.backup.gerar_backup_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        self.assertTrue(BACKUP_CURTO_ZST.exists())
        self.assertTrue(BACKUP_CURTO_SHA.exists())

        # Simula geracao do backup de 10 em 10
        hash_longo = self.backup.gerar_backup_pacote(BACKUP_LONGO_ZST, BACKUP_LONGO_SHA)
        self.assertTrue(BACKUP_LONGO_ZST.exists())
        self.assertTrue(BACKUP_LONGO_SHA.exists())

        # Checagem de integridade inicial
        valido_inicial, _, _ = self.backup.validar_integridade_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        self.assertTrue(valido_inicial)

        # CORRUPÇÃO INTENCIONAL DO BACKUP CURTO
        # Sobrescreve bytes do arquivo .zst com lixo aleatorio
        with open(BACKUP_CURTO_ZST, "wb") as f_bad:
            f_bad.write(b"CORRUPTED_BYTES_HEADER_FAIL_TEST_SECURITY_HASH_MISMATCH_DATA")

        # Prova que a validacao do backup curto agora falha
        valido_depois, msg_falha, _ = self.backup.validar_integridade_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        self.assertFalse(valido_depois, "Backup corrompido deveria ter falhado na checagem SHA-256!")

        # ACIONA O RESET DE EMERGÊNCIA
        # O motor deve descartar o curto corrompido e executar o fallback para o backup longo de 10!
        resultado_reset = self.backup.executar_reset_emergencia()
        self.assertTrue(resultado_reset["sucesso"], f"Reset falhou: {resultado_reset['mensagem']}")
        self.assertEqual(
            resultado_reset["tipo"],
            "FALLBACK_LONGO_10_EM_10",
            f"Deveria ter acionado FALLBACK_LONGO_10_EM_10, mas retornou {resultado_reset['tipo']}"
        )
        print(f"[OK] Teste 3: Prova de Fallback bem-sucedida! {resultado_reset['mensagem']}")

    def test_04_leitura_despesas_e_sincronizacao_bi(self):
        """Testa o processamento de notas tomadas de data/inbox/ e exportacao para Power BI."""
        inbound = InboundExpensesProcessor(self.db, self.llm)
        processadas = inbound.verificar_caixa_de_entrada()
        self.assertGreaterEqual(processadas, 1)

        # Sincroniza analitico
        self.db.sincronizar_analitico_bi()

        # Verifica se o banco analitico recebeu registros
        conn_bi = self.db.get_connection(DB_ANALITICO_PATH)
        cursor = conn_bi.cursor()
        cursor.execute("SELECT COUNT(*) as total FROM fato_despesas_recebidas;")
        total_bi = cursor.fetchone()["total"]
        conn_bi.close()

        self.assertGreater(total_bi, 0)
        print(f"[OK] Teste 4: Notas fiscais tomadas lidas ({processadas}) e consolidadas no analitico_bi_raiox.db ({total_bi}).")

    def test_05_backup_pqc_cifrado_e_bloqueio_de_forja_mldsa65(self):
        """
        Prova que:
        1. O arquivo de backup no disco esta cifrado em envelope PQC1 (nao Zstandard em texto aberto)
        2. Mesmo se um atacante adulterar o arquivo E recalcular o SHA-256 no manifesto,
           a verificacao ML-DSA-65 bloqueia a restauracao maliciosa.
        """
        import hashlib
        import json
        from database.pqc_vault import ENVELOPE_MAGIC, SIGNATURE_ALGORITHM

        self.backup.gerar_backup_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        raw_bytes = BACKUP_CURTO_ZST.read_bytes()

        # Deve comecar com PQC1, nunca com magic bytes Zstd (0x28 0xB5 0x2F 0xFD)
        self.assertTrue(raw_bytes.startswith(ENVELOPE_MAGIC))
        self.assertFalse(raw_bytes.startswith(b"\x28\xb5\x2f\xfd"))

        manifest = json.loads(BACKUP_CURTO_SHA.read_text(encoding="utf-8"))
        self.assertEqual(manifest["signature_algorithm"], SIGNATURE_ALGORITHM)

        # Atacante substitui o backup E atualiza o hash SHA-256 no manifesto para tentar enganar o sistema
        forged_payload = b"PQC1" + b"\x00" * 64 + b"FORGED_BACKUP_DATA"
        BACKUP_CURTO_ZST.write_bytes(forged_payload)
        manifest["sha256"] = hashlib.sha256(forged_payload).hexdigest()
        BACKUP_CURTO_SHA.write_text(json.dumps(manifest), encoding="utf-8")

        valido, motivo, _ = self.backup.validar_integridade_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        self.assertFalse(valido, "Backup forjado com SHA-256 recalculado deveria falhar na assinatura ML-DSA-65!")
        self.assertIn("ML-DSA-65", motivo)
        print(f"[OK] Teste 5: Forja de backup bloqueada pela assinatura ML-DSA-65 ({motivo}).")

    def test_06_recuperacao_emergencia_shamir_2_de_3(self):
        """
        Prova que a semente mestra PQC pode ser dividida em 3 fragmentos Shamir (quorum 2-de-3),
        reconstruida em um cofre limpo com qualquer par de fragmentos e usada para restaurar o backup.
        """
        from database.pqc_vault import PQCBackupVault, shamir_combine

        self.backup.gerar_backup_pacote(BACKUP_CURTO_ZST, BACKUP_CURTO_SHA)
        shares = self.backup.gerar_kit_emergencia_shamir(threshold=2, total_shares=3)
        self.assertEqual(len(shares), 3)

        # Menos de 2 fragmentos nao pode reconstruir
        with self.assertRaises(ValueError):
            shamir_combine([(shares[0]["index"], b"x" * 32)])

        # Reconstroi cofre do zero usando apenas os fragmentos 2 e 3 (simulando perda da chave local)
        recovered_vault = PQCBackupVault.from_emergency_shares([shares[1], shares[2]])
        fresh_engine = BackupEngine(vault=recovered_vault)
        resultado = fresh_engine.executar_reset_emergencia()
        self.assertTrue(resultado["sucesso"], f"Restauracao via Shamir falhou: {resultado['mensagem']}")
        print("[OK] Teste 6: Recuperacao de emergencia Shamir (2-de-3) reconstruiu o cofre PQC e restaurou o backup.")


if __name__ == "__main__":
    unittest.main()
