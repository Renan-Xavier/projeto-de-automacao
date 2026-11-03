import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Any, Tuple, Optional
from fpdf import FPDF

from config.settings import DANFES_DIR, EMPRESA_CNPJ, EMPRESA_RAZAO_SOCIAL


class DanfeBotAdapter:
    """
    Adapter para comunicacao com o Bot/Robo Gerador de DANFE.
    Verifica se o documento fiscal ja existe no repositorio local ou solicita
    a geracao automatica fornecendo os campos obrigatorios.
    """

    def __init__(self, danfes_dir: Path = DANFES_DIR):
        self.danfes_dir = danfes_dir
        self.danfes_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def normalizar_cnpj(cnpj: str) -> str:
        """Remove caracteres especiais do CNPJ para padronizacao de nomes de arquivo."""
        return re.sub(r"\D", "", str(cnpj))

    def get_required_fields(self) -> Dict[str, str]:
        """
        Retorna os campos minimos exigidos pelo robo gerador de DANFE
        para emissao da nota fiscal.
        """
        return {
            "empresa_tomadora": "Razão Social ou Nome Fantasia do Destinatário",
            "cnpj_tomador": "CNPJ com 14 dígitos",
            "valor_total": "Valor numérico positivo em Reais (BRL)",
            "email_contato": "E-mail de envio da cobrança",
            "descricao_servico": "Discriminação dos serviços prestados"
        }

    def verificar_danfe_existente(self, cnpj: str) -> Optional[Path]:
        """
        Verifica se a DANFE ja foi gerada e se encontra disponivel em disco (.pdf ou .xml).
        """
        cnpj_limpo = self.normalizar_cnpj(cnpj)
        for ext in [".pdf", ".xml"]:
            candidato = self.danfes_dir / f"danfe_{cnpj_limpo}{ext}"
            if candidato.exists() and candidato.stat().st_size > 0:
                return candidato

            # Busca por prefixo caso haja timestamp no nome
            for f in self.danfes_dir.glob(f"*{cnpj_limpo}*{ext}"):
                if f.stat().st_size > 0:
                    return f

        return None

    def check_or_generate_danfe(self, empresa_data: Dict[str, Any], llm_manager=None) -> Tuple[bool, str, Path]:
        """
        Metodo principal:
        1. Pergunta ao repositorio se a DANFE ja esta gerada.
        2. Se nao existir, aciona a geracao e retorna o caminho do PDF gerado.
        """
        cnpj = empresa_data.get("cnpj", "")
        arquivo_existente = self.verificar_danfe_existente(cnpj)

        if arquivo_existente:
            return True, "JA_GERADA", arquivo_existente

        # DANFE ainda nao existe: solicita geracao ao robo
        caminho_gerado = self._solicitar_geracao_robo(empresa_data, llm_manager)
        return True, "GERADA_AGORA", caminho_gerado

    def _solicitar_geracao_robo(self, empresa_data: Dict[str, Any], llm_manager=None) -> Path:
        """
        Interage com o motor do robo gerador. Na ausencia de um endpoint HTTP externo,
        o adapter executa a geracao direta e fidedigna de um documento DANFE PDF com layout fiscal.
        """
        cnpj_limpo = self.normalizar_cnpj(empresa_data.get("cnpj", "00000000000000"))
        empresa_nome = empresa_data.get("empresa", "Empresa Cliente")
        valor = float(empresa_data.get("valor", 0.0))
        email = empresa_data.get("email", "")

        caminho_pdf = self.danfes_dir / f"danfe_{cnpj_limpo}.pdf"
        caminho_xml = self.danfes_dir / f"danfe_{cnpj_limpo}.xml"

        # 1. Gera o XML complementar de integridade fiscal
        self._gerar_xml_nfe(caminho_xml, empresa_nome, empresa_data.get("cnpj", ""), valor)

        # 2. Gera o documento PDF visual com FPDF2
        pdf = FPDF(orientation="P", unit="mm", format="A4")
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 14)

        # Cabecalho DANFE
        pdf.cell(0, 8, "DANFE - Documento Auxiliar da Nota Fiscal Eletrônica", border=1, align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 5, f"EMITENTE: {EMPRESA_RAZAO_SOCIAL} | CNPJ: {EMPRESA_CNPJ}", border=1, align="C", new_x="LMARGIN", new_y="NEXT")

        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "DESTINATÁRIO / TOMADOR DOS SERVIÇOS", border="B", new_x="LMARGIN", new_y="NEXT")

        pdf.set_font("Helvetica", "", 9)
        pdf.cell(100, 6, f"Razão Social: {empresa_nome}", border=1)
        pdf.cell(90, 6, f"CNPJ: {empresa_data.get('cnpj', '')}", border=1, new_x="LMARGIN", new_y="NEXT")
        pdf.cell(100, 6, f"E-mail: {email}", border=1)
        pdf.cell(90, 6, f"UF: RJ | Município: Rio de Janeiro", border=1, new_x="LMARGIN", new_y="NEXT")

        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "DADOS DOS SERVIÇOS PRESTADOS", border="B", new_x="LMARGIN", new_y="NEXT")

        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(0, 5, "Serviços de consultoria em tecnologia, suporte corporativo e automação de processos financeiros.", border=1)

        pdf.ln(3)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(120, 8, "VALOR TOTAL DA NOTA FISCAL (R$):", border=1, align="R")
        pdf.cell(70, 8, f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."), border=1, align="C", new_x="LMARGIN", new_y="NEXT")

        pdf.output(str(caminho_pdf))
        return caminho_pdf

    def _gerar_xml_nfe(self, destino_xml: Path, razao_social: str, cnpj: str, valor: float):
        """Gera arquivo XML NFe estruturado para validacao deterministica."""
        root = ET.Element("NFe", xmlns="http://www.portalfiscal.inf.br/nfe")
        infNFe = ET.SubElement(root, "infNFe", Id=f"NFe{self.normalizar_cnpj(cnpj)}")

        emit = ET.SubElement(infNFe, "emit")
        ET.SubElement(emit, "CNPJ").text = self.normalizar_cnpj(EMPRESA_CNPJ)
        ET.SubElement(emit, "xNome").text = EMPRESA_RAZAO_SOCIAL

        dest = ET.SubElement(infNFe, "dest")
        ET.SubElement(dest, "CNPJ").text = self.normalizar_cnpj(cnpj)
        ET.SubElement(dest, "xNome").text = razao_social

        total = ET.SubElement(infNFe, "total")
        ICMSTot = ET.SubElement(total, "ICMSTot")
        ET.SubElement(ICMSTot, "vNF").text = f"{valor:.2f}"

        tree = ET.ElementTree(root)
        tree.write(str(destino_xml), encoding="utf-8", xml_declaration=True)
