import os
import hashlib
import email
from email.header import decode_header
import imaplib
from pathlib import Path
from typing import Optional, Callable, Dict, Any, List
import pdfplumber

from config.settings import (
    IMAP_HOST,
    IMAP_PORT,
    IMAP_USER,
    IMAP_PASSWORD,
    IMAP_USE_SSL,
    IMAP_SIMULATION_MODE,
    INBOX_DIR
)
from database.db_manager import DatabaseManager
from core.llm_manager import LLMManager


class InboundExpensesProcessor:
    """
    Monitor de E-mails e Leitor de Notas Fiscais Tomadas (Despesas).
    Baixa anexos via IMAP (ou processa a pasta data/inbox/ em modo simulado),
    extrai o texto e utiliza a LLM local para estruturar e salvar as despesas
    no banco isolado operacional_despesas.db e alimentar o Power BI.
    """

    def __init__(self, db_manager: DatabaseManager, llm_manager: LLMManager):
        self.db = db_manager
        self.llm = llm_manager
        self.inbox_dir = INBOX_DIR
        self.inbox_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def calcular_hash_arquivo(caminho: Path) -> str:
        """Gera hash SHA-256 do arquivo para evitar processamento duplicado."""
        hasher = hashlib.sha256()
        with open(caminho, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    def processar_arquivo_despesa(self, arquivo_path: Path, remetente: str = "fornecedor@exemplo.com") -> Optional[Dict[str, Any]]:
        """Extrai conteudo do arquivo (PDF ou XML), analisa com a LLM local e salva no banco de despesas."""
        hash_arquivo = self.calcular_hash_arquivo(arquivo_path)
        if self.db.nota_ja_registrada(hash_arquivo):
            return None

        texto_extraido = ""
        if arquivo_path.suffix.lower() == ".pdf":
            try:
                with pdfplumber.open(str(arquivo_path)) as pdf:
                    for p in pdf.pages:
                        texto_extraido += (p.extract_text() or "") + "\n"
            except Exception:
                pass
        elif arquivo_path.suffix.lower() == ".xml":
            try:
                with open(arquivo_path, "r", encoding="utf-8", errors="ignore") as f:
                    texto_extraido = f.read()
            except Exception:
                pass

        if not texto_extraido.strip():
            texto_extraido = f"Nota Fiscal Recebida. Arquivo: {arquivo_path.name}"

        # Schema estruturado exigido da LLM
        schema_esperado = {
            "cnpj_fornecedor": "00.000.000/0000-00",
            "razao_social": "Nome do Prestador de Servico",
            "numero_nf": "00000",
            "valor_servico": 0.0,
            "data_emissao": "DD/MM/AAAA",
            "descricao_servico": "Descricao do servico prestado"
        }

        prompt = (
            f"Analise o texto a seguir de uma Nota Fiscal de Serviços Tomados (recebida por e-mail de um fornecedor) "
            f"e extraia com precisão absoluta os dados contábeis:\n\n{texto_extraido[:3000]}"
        )

        dados_estruturados = self.llm.extract_json(prompt, schema_esperado)
        dados_estruturados["remetente"] = remetente
        dados_estruturados["arquivo_origem"] = arquivo_path.name
        dados_estruturados["hash_arquivo"] = hash_arquivo

        # Salva no banco isolado de despesas
        self.db.inserir_nota_despesa(dados_estruturados)
        return dados_estruturados

    def verificar_caixa_de_entrada(self, log_callback: Optional[Callable[[str], None]] = None) -> int:
        """
        Executa a checagem de novas notas recebidas.
        Se em modo simulado ou sem IMAP configurado, processa arquivos pendentes na pasta data/inbox/.
        """
        def log(msg: str):
            if log_callback:
                log_callback(msg)

        total_processadas = 0

        # Modo 1: Pasta local data/inbox/ (permite arrastar e soltar PDFs para teste instantaneo)
        arquivos_locais = list(self.inbox_dir.glob("*.pdf")) + list(self.inbox_dir.glob("*.xml"))
        for arq in arquivos_locais:
            resultado = self.processar_arquivo_despesa(arq, remetente="caixa_entrada_local")
            if resultado:
                total_processadas += 1
                log(f"[DESPESA-RECEBIDA] [OK] Nota {resultado.get('numero_nf')} de {resultado.get('razao_social')} (R$ {resultado.get('valor_servico', 0):,.2f}) processada.")

        # Modo 2: Conexao IMAP Real (se configurada e nao simulada)
        if not IMAP_SIMULATION_MODE and IMAP_USER and IMAP_PASSWORD:
            try:
                mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT) if IMAP_USE_SSL else imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
                mail.login(IMAP_USER, IMAP_PASSWORD)
                mail.select("INBOX")

                status, msgs = mail.search(None, "UNSEEN")
                if status == "OK":
                    for num in msgs[0].split():
                        res, data = mail.fetch(num, "(RFC822)")
                        if res != "OK":
                            continue

                        msg = email.message_from_bytes(data[0][1])
                        remetente = msg.get("From", "desconhecido")

                        for part in msg.walk():
                            if part.get_content_maintype() == "multipart":
                                continue
                            filename = part.get_filename()
                            if filename and (filename.lower().endswith(".pdf") or filename.lower().endswith(".xml")):
                                caminho_salvo = self.inbox_dir / filename
                                with open(caminho_salvo, "wb") as f_anexo:
                                    f_anexo.write(part.get_payload(decode=True))

                                res_nota = self.processar_arquivo_despesa(caminho_salvo, remetente=remetente)
                                if res_nota:
                                    total_processadas += 1
                                    log(f"[IMAP-DESPESA] [OK] Anexo {filename} de {remetente} extraído com sucesso.")

                mail.logout()
            except Exception as e:
                log(f"[ERRO-IMAP] Falha na conexão de e-mail recebido: {str(e)}")

        if total_processadas > 0:
            self.db.sincronizar_analitico_bi()
            log(f"[DESPESAS] {total_processadas} notas fiscais recebidas registradas no banco operacional_despesas.db e Power BI.")

        return total_processadas
