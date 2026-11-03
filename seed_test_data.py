import pandas as pd
from pathlib import Path
from fpdf import FPDF
import xml.etree.ElementTree as ET

from config.settings import (
    PLANILHAS_DIR,
    DANFES_DIR,
    INBOX_DIR,
    PLANILHA_ENTRADA_COBRANCA,
    EMPRESA_CNPJ,
    EMPRESA_RAZAO_SOCIAL
)


def gerar_planilha_cobranca():
    """Gera a planilha de entrada com dados realistas de empresas a serem cobradas."""
    PLANILHAS_DIR.mkdir(parents=True, exist_ok=True)

    dados = [
        {
            "empresa": "Alpha Logística Integrada Ltda",
            "cnpj": "11.222.333/0001-44",
            "email": "financeiro@alphalogistica.com.br",
            "valor": 4500.00
        },
        {
            "empresa": "Beta Distribuidora de Alimentos SA",
            "cnpj": "22.333.444/0001-55",
            "email": "contasapagar@betadistribuidora.com.br",
            "valor": 8250.50
        },
        {
            "empresa": "Gamma Indústria e Manufatura",
            "cnpj": "33.444.555/0001-66",
            "email": "cobranca@gammaindustria.com.br",
            "valor": 12400.00
        },
        {
            "empresa": "Delta Transportes e Cargas Express",
            "cnpj": "44.555.666/0001-77",
            "email": "financeiro@deltatrans.com.br",
            "valor": 3100.00
        },
        {
            "empresa": "Epsilon Redes Varejistas SA",
            "cnpj": "55.666.777/0001-88",
            "email": "pagamentos@epsilonvarejo.com.br",
            "valor": 9750.20
        },
        {
            "empresa": "Zeta Tecnologia e Sistemas Ltda",
            "cnpj": "66.777.888/0001-99",
            "email": "adm@zetatecnologia.com.br",
            "valor": 1580.00
        }
    ]

    df = pd.DataFrame(dados)
    df.to_excel(PLANILHA_ENTRADA_COBRANCA, index=False, engine="openpyxl")
    print(f"[OK] Planilha de cobranca gerada em: {PLANILHA_ENTRADA_COBRANCA}")


def gerar_amostra_inbox_despesas():
    """Gera notas fiscais simuladas recebidas de fornecedores em data/inbox/."""
    INBOX_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Nota em PDF de Servico de Nuvem / Servidores
    caminho_pdf = INBOX_DIR / "NF_10452_CloudHosting_Servicos.pdf"
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "NOTA FISCAL DE SERVIÇOS ELETRÔNICA (NFS-e)", border=1, align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "PRESTADOR DOS SERVIÇOS:", border="B", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(100, 6, "Razão Social: Cloud Hosting & Data Centers Brasil Ltda", border=1)
    pdf.cell(90, 6, "CNPJ: 98.765.432/0001-10", border=1, new_x="LMARGIN", new_y="NEXT")

    pdf.cell(100, 6, "Número da Nota: 10452", border=1)
    pdf.cell(90, 6, "Data de Emissão: 01/11/2026", border=1, new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "TOMADOR DOS SERVIÇOS:", border="B", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(100, 6, f"Razão Social: {EMPRESA_RAZAO_SOCIAL}", border=1)
    pdf.cell(90, 6, f"CNPJ: {EMPRESA_CNPJ}", border=1, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(0, 6, "DISCRIMINAÇÃO: Hospedagem dedicada de servidores de banco de dados, firewall e backup em nuvem.", border=1)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(120, 8, "VALOR TOTAL DA NOTA FISCAL:", border=1, align="R")
    pdf.cell(70, 8, "R$ 3.420,00", border=1, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(caminho_pdf))
    print(f"[OK] Amostra de despesa em PDF gerada em: {caminho_pdf}")

    # 2. Nota em XML de Servico de Seguranca Cibernetica
    caminho_xml = INBOX_DIR / "NF_8891_CyberSecurity_Servicos.xml"
    root = ET.Element("NFS-e")
    prestador = ET.SubElement(root, "Prestador")
    ET.SubElement(prestador, "CNPJ").text = "87.654.321/0001-22"
    ET.SubElement(prestador, "xNome").text = "Shield Cyber Security Consultoria SA"

    dados_nf = ET.SubElement(root, "DadosNota")
    ET.SubElement(dados_nf, "Numero").text = "8891"
    ET.SubElement(dados_nf, "DataEmissao").text = "02/11/2026"
    ET.SubElement(dados_nf, "Discriminacao").text = "Auditoria de segurança em endpoints e testes de vulnerabilidade."
    ET.SubElement(dados_nf, "ValorServico").text = "5150.00"

    tree = ET.ElementTree(root)
    tree.write(str(caminho_xml), encoding="utf-8", xml_declaration=True)
    print(f"[OK] Amostra de despesa em XML gerada em: {caminho_xml}")


if __name__ == "__main__":
    gerar_planilha_cobranca()
    gerar_amostra_inbox_despesas()
    print("\nTodos os dados de teste foram semeados com sucesso!")
