import smtplib
import threading
from email.message import EmailMessage
from pathlib import Path
from typing import Optional, Callable

from config.settings import (
    SMTP_HOST,
    SMTP_PORT,
    SMTP_USER,
    SMTP_PASSWORD,
    SMTP_USE_TLS,
    SMTP_SIMULATION_MODE,
    EMPRESA_RAZAO_SOCIAL,
    EMPRESA_EMAIL
)
from database.db_manager import DatabaseManager
from database.backup_engine import BackupEngine
from core.danfe_bot_adapter import DanfeBotAdapter
from core.validator import DocumentValidator
from core.llm_manager import LLMManager


class OutboundBillingProcessor:
    """
    Controlador do Fluxo de Cobranca Ativa.
    Processa a fila de empresas pendentes, aciona o bot de DANFE, valida deterministamente,
    dispara o e-mail com anexo e aciona a esteira de backups redundantes (2 em 2 e 10 em 10).
    """

    def __init__(
        self,
        db_manager: DatabaseManager,
        backup_engine: BackupEngine,
        danfe_adapter: DanfeBotAdapter,
        validator: DocumentValidator,
        llm_manager: LLMManager
    ):
        self.db = db_manager
        self.backup = backup_engine
        self.danfe = danfe_adapter
        self.validator = validator
        self.llm = llm_manager
        self.total_enviados_sessao = 0

    def enviar_email_cobranca(self, destinatario: str, empresa: str, valor: float, anexo_pdf: Path) -> bool:
        """Dispara o e-mail via SMTP com anexo da DANFE ou executa em simulacao segura."""
        if SMTP_SIMULATION_MODE or not SMTP_USER or not SMTP_PASSWORD:
            # Modo simulacao para testes sem necessidade de credenciais SMTP reais
            return True

        msg = EmailMessage()
        msg["Subject"] = f"Nota Fiscal e Cobrança — {empresa} | {EMPRESA_RAZAO_SOCIAL}"
        msg["From"] = EMPRESA_EMAIL or SMTP_USER
        msg["To"] = destinatario
        msg.set_content(
            f"Prezados,\n\n"
            f"Segue anexa a DANFE referente aos serviços prestados para a empresa {empresa}, "
            f"no valor total de R$ {valor:,.2f}.\n\n"
            f"Atenciosamente,\nDepartamento Financeiro\n{EMPRESA_RAZAO_SOCIAL}"
        )

        with open(anexo_pdf, "rb") as f:
            conteudo = f.read()
            msg.add_attachment(conteudo, maintype="application", subtype="pdf", filename=anexo_pdf.name)

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as server:
            if SMTP_USE_TLS:
                server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)

        return True

    def processar_ciclo(
        self,
        log_callback: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None
    ):
        """
        Executa o loop de processamento da fila de cobranca ativa respeitando o cancel_event.
        """
        def log(msg: str):
            if log_callback:
                log_callback(msg)

        # Garante importacao da planilha de entrada caso haja registros novos
        novos = self.db.carregar_planilha_entrada_se_vazia()
        if novos > 0:
            log(f"[COBRANÇA] {novos} novos registros importados da planilha cobranca_entrada.xlsx.")

        while not (cancel_event and cancel_event.is_set()):
            item = self.db.obter_proximo_pendente()
            if not item:
                log("[COBRANÇA] Fila de cobrança vazia ou todas as empresas foram processadas.")
                break

            item_id = item["id"]
            empresa_nome = item["empresa"]
            cnpj = item["cnpj"]
            valor = item["valor"]
            email = item["email"]

            log(f"\n[COBRANÇA] Processando: {empresa_nome} (CNPJ: {cnpj} | R$ {valor:,.2f})")

            # 1. Consulta o Bot de DANFE
            self.db.atualizar_status_cobranca(item_id, "CONSULTANDO_BOT")
            sucesso_bot, status_bot, caminho_danfe = self.danfe.check_or_generate_danfe(item, self.llm)

            if not sucesso_bot or not caminho_danfe.exists():
                motivo = f"Falha na obtenção da DANFE com o Bot ({status_bot})"
                log(f"[ERRO-BOT] {motivo}")
                self.db.atualizar_status_cobranca(item_id, "ERRO_BOT", motivo_erro=motivo)
                continue

            log(f"[BOT-DANFE] Documento localizado/gerado ({status_bot}): {caminho_danfe.name}")

            # 2. Trava Determinística de Validação Fiscal
            self.db.atualizar_status_cobranca(item_id, "VALIDANDO")
            valido, motivo_val, dados_ext = self.validator.validar_documento_contra_planilha(caminho_danfe, item)

            if not valido:
                log(f"[BLOQUEIO-VALIDACAO] [AVISO] {motivo_val}")
                self.db.atualizar_status_cobranca(
                    item_id,
                    "ERRO_VALIDACAO",
                    danfe_path=str(caminho_danfe),
                    motivo_erro=motivo_val
                )
                continue

            log("[VALIDACAO] [OK] Documento aprovado (CNPJ e Valor coincidem 100% com o Excel).")

            # 3. Disparo do E-mail de Cobrança
            try:
                self.enviar_email_cobranca(email, empresa_nome, valor, caminho_danfe)
                self.total_enviados_sessao += 1
                self.db.atualizar_status_cobranca(item_id, "ENVIADO", danfe_path=str(caminho_danfe))
                modo_str = "(SIMULAÇÃO)" if SMTP_SIMULATION_MODE else "(REAL)"
                log(f"[ENVIO-SUCESSO] [OK] E-mail disparado para {email} {modo_str}. Total sessão: {self.total_enviados_sessao}")

                # 4. Gatilho de Backup Redundante (2 em 2 e 10 em 10)
                msg_backup = self.backup.processar_gatilho_envio(self.total_enviados_sessao)
                if msg_backup:
                    log(f"[BACKUP-MOTOR] [SEGURANCA] {msg_backup}")

            except Exception as e:
                motivo_envio = f"Falha no envio SMTP: {str(e)}"
                log(f"[ERRO-SMTP] {motivo_envio}")
                self.db.atualizar_status_cobranca(item_id, "FALHA_ENVIO", motivo_erro=motivo_envio)

        # Sincroniza dados com o Power BI ao finalizar lote ou pausar
        self.db.sincronizar_analitico_bi()
        log("[POWER-BI] Base analítica (analitico_bi_raiox.db) e planilhas de BI sincronizadas.")
