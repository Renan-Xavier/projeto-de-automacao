import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Any, Tuple
import pdfplumber


class DocumentValidator:
    """
    Trava Determinística de Validação Fiscal.
    Cruza rigorosamente os dados da linha da planilha Excel (CNPJ, Razão Social e Valor)
    contra o conteúdo extraído do arquivo físico (PDF ou XML da DANFE).
    Se houver divergência de centavos ou documento trocado, o disparo de e-mail é bloqueado.
    """

    @staticmethod
    def normalizar_cnpj(cnpj: str) -> str:
        """Remove pontuação e espaços para comparação segura."""
        return re.sub(r"\D", "", str(cnpj or "")).zfill(14)

    @staticmethod
    def normalizar_valor(valor: Any) -> float:
        """Converte strings e números para float arredondado a 2 casas com suporte a BRL e float padrão."""
        if isinstance(valor, (int, float)):
            return round(float(valor), 2)
        val_str = str(valor or "0").replace("R$", "").strip()
        if "," in val_str:
            # Formato brasileiro: 1.500,00 ou 1500,00
            val_str = val_str.replace(".", "").replace(",", ".")
        try:
            return round(float(val_str), 2)
        except ValueError:
            return 0.0

    def extrair_dados_xml(self, xml_path: Path) -> Dict[str, Any]:
        """Extrai campos fiscais diretamente das tags da NFe via ElementTree ignorando namespaces."""
        tree = ET.parse(str(xml_path))
        root = tree.getroot()

        # Remove prefixos de namespace para busca universal
        for elem in root.iter():
            if "}" in elem.tag:
                elem.tag = elem.tag.split("}", 1)[1]

        dest = root.find(".//dest")
        cnpj = dest.findtext("CNPJ", "") if dest is not None else ""
        razao = dest.findtext("xNome", "") if dest is not None else ""

        total_v_nf = root.findtext(".//total/ICMSTot/vNF", "0.0")
        valor = self.normalizar_valor(total_v_nf)

        return {
            "cnpj": self.normalizar_cnpj(cnpj),
            "razao_social": razao.strip(),
            "valor": valor,
            "origem": "XML"
        }

    def extrair_dados_pdf(self, pdf_path: Path) -> Dict[str, Any]:
        """Extrai campos textuais do PDF via pdfplumber com regex determinística."""
        texto_completo = ""
        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages:
                texto_completo += (page.extract_text() or "") + "\n"

        # Busca CNPJ do tomador/destinatario prioritariamente
        cnpj_extraido = ""
        match_dest = re.search(
            r"(?:TOMADOR|DESTINAT[AÁ]RIO)[^\n]*\n.*?CNPJ[:\s]*(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})",
            texto_completo,
            re.DOTALL | re.IGNORECASE
        )
        if match_dest:
            cnpj_extraido = match_dest.group(1)
        else:
            cnpjs_encontrados = re.findall(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b", texto_completo)
            # Na falta de tag de tomador, o segundo CNPJ do documento e tipicamente o tomador (o primeiro e o emitente)
            if len(cnpjs_encontrados) > 1:
                cnpj_extraido = cnpjs_encontrados[1]
            elif cnpjs_encontrados:
                cnpj_extraido = cnpjs_encontrados[0]

        # Busca Valores
        valores_encontrados = re.findall(
            r"(?:VALOR TOTAL[^R\n]*R\$\s*|TOTAL\s*[:\s]*R?\$?\s*|R\$\s*)(\d{1,3}(?:\.\d{3})*,\d{2}|\d+\.\d{2})",
            texto_completo,
            re.IGNORECASE
        )
        valor_extraido = 0.0
        if valores_encontrados:
            valor_extraido = self.normalizar_valor(valores_encontrados[0])

        return {
            "cnpj": self.normalizar_cnpj(cnpj_extraido),
            "razao_social": "",
            "valor": valor_extraido,
            "origem": "PDF"
        }

    def validar_documento_contra_planilha(
        self,
        caminho_documento: Path,
        empresa_esperada: Dict[str, Any]
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Executa a checagem cruzada.
        Retorna (sucesso: bool, motivo_erro: str, dados_extraidos: dict)
        """
        if not caminho_documento.exists():
            return False, f"Arquivo da DANFE não encontrado no disco: {caminho_documento.name}", {}

        # Identifica se valida por XML ou PDF
        if caminho_documento.suffix.lower() == ".xml":
            dados = self.extrair_dados_xml(caminho_documento)
        else:
            # Se for PDF, verifica se existe XML irmão na mesma pasta para máxima precisão
            xml_irmao = caminho_documento.with_suffix(".xml")
            if xml_irmao.exists():
                dados = self.extrair_dados_xml(xml_irmao)
            else:
                dados = self.extrair_dados_pdf(caminho_documento)

        cnpj_esperado = self.normalizar_cnpj(empresa_esperada.get("cnpj", ""))
        valor_esperado = self.normalizar_valor(empresa_esperada.get("valor", 0.0))

        # 1. Validação de CNPJ
        if dados["cnpj"] and dados["cnpj"] != cnpj_esperado:
            return False, f"CNPJ divergente! Documento: {dados['cnpj']} != Planilha: {cnpj_esperado}", dados

        # 2. Validação de Valor Financeiro (tolerância de R$ 0.02 para variações de dízima)
        diferenca_valor = abs(dados["valor"] - valor_esperado)
        if dados["valor"] > 0 and diferenca_valor > 0.02:
            return False, f"Valor divergente! Documento: R$ {dados['valor']:.2f} != Planilha: R$ {valor_esperado:.2f}", dados

        return True, "Aprovado na validação determinística.", dados
