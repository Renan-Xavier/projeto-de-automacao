import sqlite3
import pandas as pd
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional

from config.settings import (
    DB_COBRANCA_PATH,
    DB_DESPESAS_PATH,
    DB_ANALITICO_PATH,
    PLANILHA_RESUMO_COBRANCAS_BI,
    PLANILHA_DESPESAS_RECEBIDAS_BI,
    PLANILHA_ENTRADA_COBRANCA
)


class DatabaseManager:
    """
    Gerenciador dos 3 bancos de dados SQLite isolados com modo WAL (Write-Ahead Logging).
    Garante isolamento estrito entre a operacao de cobranca ativa, despesas tomadas e analise de BI.
    """

    def __init__(self):
        self._init_schemas()

    def get_connection(self, db_path: Path) -> sqlite3.Connection:
        """Abre conexao configurada com WAL e timeout resiliente para concorrencia."""
        conn = sqlite3.connect(str(db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schemas(self):
        """Inicializa as tabelas necessarias nos 3 bancos de dados isolados."""
        # 1. Banco Operacional de Cobranca
        with self.get_connection(DB_COBRANCA_PATH) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS fila_cobranca (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empresa TEXT NOT NULL,
                    cnpj TEXT NOT NULL,
                    email TEXT NOT NULL,
                    valor REAL NOT NULL,
                    danfe_path TEXT,
                    status TEXT NOT NULL DEFAULT 'PENDENTE',
                    tentativas INTEGER NOT NULL DEFAULT 0,
                    motivo_erro TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cobranca_status ON fila_cobranca(status);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cobranca_cnpj ON fila_cobranca(cnpj);")
            conn.commit()

        # 2. Banco Operacional de Despesas Recebidas (Notas Fiscais Tomadas)
        with self.get_connection(DB_DESPESAS_PATH) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS notas_recebidas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    remetente TEXT NOT NULL,
                    cnpj_fornecedor TEXT NOT NULL,
                    razao_social TEXT NOT NULL,
                    numero_nf TEXT NOT NULL,
                    valor_servico REAL NOT NULL,
                    data_emissao TEXT,
                    descricao_servico TEXT,
                    arquivo_origem TEXT NOT NULL,
                    hash_arquivo TEXT UNIQUE NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_notas_hash ON notas_recebidas(hash_arquivo);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_notas_cnpj ON notas_recebidas(cnpj_fornecedor);")
            conn.commit()

        # 3. Banco Analitico Raio-X (Power BI & IA de Analise de Gastos)
        with self.get_connection(DB_ANALITICO_PATH) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS fato_cobrancas_enviadas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cobranca_id INTEGER NOT NULL,
                    empresa TEXT NOT NULL,
                    cnpj TEXT NOT NULL,
                    valor REAL NOT NULL,
                    data_envio TIMESTAMP NOT NULL,
                    danfe_nome TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS fato_despesas_recebidas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    despesa_id INTEGER NOT NULL,
                    cnpj_fornecedor TEXT NOT NULL,
                    razao_social TEXT NOT NULL,
                    numero_nf TEXT NOT NULL,
                    valor_servico REAL NOT NULL,
                    data_emissao TEXT,
                    data_leitura TIMESTAMP NOT NULL,
                    categoria TEXT DEFAULT 'Serviços Tomados',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            conn.commit()

    # ========================================================
    # METODOS: OPERACIONAL COBRANCA
    # ========================================================

    def carregar_planilha_entrada_se_vazia(self) -> int:
        """Importa registros da planilha cobranca_entrada.xlsx para a fila se nao houver pendentes."""
        if not PLANILHA_ENTRADA_COBRANCA.exists():
            return 0

        with self.get_connection(DB_COBRANCA_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as total FROM fila_cobranca WHERE status = 'PENDENTE';")
            if cursor.fetchone()["total"] > 0:
                return 0

            df = pd.read_excel(PLANILHA_ENTRADA_COBRANCA)
            inseridos = 0
            for _, row in df.iterrows():
                cursor.execute("""
                    INSERT INTO fila_cobranca (empresa, cnpj, email, valor, status, tentativas, updated_at)
                    VALUES (?, ?, ?, ?, 'PENDENTE', 0, CURRENT_TIMESTAMP);
                """, (
                    str(row.get("empresa", "")).strip(),
                    str(row.get("cnpj", "")).strip(),
                    str(row.get("email", "")).strip(),
                    float(row.get("valor", 0.0)),
                ))
                inseridos += 1
            conn.commit()
            return inseridos

    def obter_proximo_pendente(self) -> Optional[Dict[str, Any]]:
        """Obtem o proximo registro da fila de cobranca elegivel para envio."""
        with self.get_connection(DB_COBRANCA_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM fila_cobranca 
                WHERE status = 'PENDENTE' AND tentativas < 3 
                ORDER BY id ASC LIMIT 1;
            """)
            row = cursor.fetchone()
            return dict(row) if row else None

    def atualizar_status_cobranca(self, item_id: int, status: str, danfe_path: Optional[str] = None, motivo_erro: Optional[str] = None):
        """Atualiza o estado de processamento de um item de cobranca."""
        with self.get_connection(DB_COBRANCA_PATH) as conn:
            conn.execute("""
                UPDATE fila_cobranca 
                SET status = ?, 
                    danfe_path = COALESCE(?, danfe_path), 
                    motivo_erro = ?, 
                    tentativas = tentativas + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?;
            """, (status, danfe_path, motivo_erro, item_id))
            conn.commit()

    def contar_status_cobranca(self) -> Dict[str, int]:
        """Retorna as contagens consolidadas para a barra de status do dashboard."""
        with self.get_connection(DB_COBRANCA_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT 
                    SUM(CASE WHEN status = 'ENVIADO' THEN 1 ELSE 0 END) as enviados,
                    SUM(CASE WHEN status = 'PENDENTE' THEN 1 ELSE 0 END) as pendentes,
                    SUM(CASE WHEN status = 'ERRO_VALIDACAO' THEN 1 ELSE 0 END) as erros_validacao,
                    COUNT(*) as total
                FROM fila_cobranca;
            """)
            row = cursor.fetchone()
            return {
                "enviados": int(row["enviados"] or 0),
                "pendentes": int(row["pendentes"] or 0),
                "erros_validacao": int(row["erros_validacao"] or 0),
                "total": int(row["total"] or 0)
            }

    # ========================================================
    # METODOS: OPERACIONAL DESPESAS
    # ========================================================

    def nota_ja_registrada(self, hash_arquivo: str) -> bool:
        """Verifica por hash se a nota fiscal ja foi processada anteriormente."""
        with self.get_connection(DB_DESPESAS_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM notas_recebidas WHERE hash_arquivo = ? LIMIT 1;", (hash_arquivo,))
            return cursor.fetchone() is not None

    def inserir_nota_despesa(self, dados: Dict[str, Any]) -> int:
        """Registra uma nova nota de servico tomada extraida pela IA."""
        with self.get_connection(DB_DESPESAS_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO notas_recebidas (
                    remetente, cnpj_fornecedor, razao_social, numero_nf, 
                    valor_servico, data_emissao, descricao_servico, arquivo_origem, hash_arquivo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (
                dados.get("remetente", "Desconhecido"),
                dados.get("cnpj_fornecedor", ""),
                dados.get("razao_social", ""),
                dados.get("numero_nf", ""),
                float(dados.get("valor_servico", 0.0)),
                dados.get("data_emissao", ""),
                dados.get("descricao_servico", ""),
                dados.get("arquivo_origem", ""),
                dados.get("hash_arquivo", "")
            ))
            conn.commit()
            return cursor.lastrowid

    # ========================================================
    # METODOS: ANALITICO RAIO-X & POWER BI
    # ========================================================

    def sincronizar_analitico_bi(self):
        """
        Transfere em lote registros dos bancos operacionais para o banco analitico
        e exporta as planilhas prontas para consumo no Power BI.
        """
        # Sincroniza cobrancas enviadas
        with self.get_connection(DB_COBRANCA_PATH) as conn_op:
            df_cobrancas = pd.read_sql_query("""
                SELECT id as cobranca_id, empresa, cnpj, valor, updated_at as data_envio, danfe_path as danfe_nome
                FROM fila_cobranca WHERE status = 'ENVIADO';
            """, conn_op)

        with self.get_connection(DB_ANALITICO_PATH) as conn_bi:
            df_cobrancas.to_sql("fato_cobrancas_enviadas", conn_bi, if_exists="replace", index=False)

        # Sincroniza despesas tomadas
        with self.get_connection(DB_DESPESAS_PATH) as conn_op:
            df_despesas = pd.read_sql_query("""
                SELECT id as despesa_id, cnpj_fornecedor, razao_social, numero_nf, 
                       valor_servico, data_emissao, created_at as data_leitura
                FROM notas_recebidas;
            """, conn_op)

        with self.get_connection(DB_ANALITICO_PATH) as conn_bi:
            df_despesas.to_sql("fato_despesas_recebidas", conn_bi, if_exists="replace", index=False)

        # Exporta planilhas limpas para o Power BI
        self.exportar_planilhas_bi(df_cobrancas, df_despesas)

    def exportar_planilhas_bi(self, df_cobrancas: pd.DataFrame, df_despesas: pd.DataFrame):
        """Salva as planilhas no formato tabular exigido pelo Power BI."""
        if not df_cobrancas.empty:
            df_cobrancas.to_excel(PLANILHA_RESUMO_COBRANCAS_BI, index=False, engine="openpyxl")
        else:
            pd.DataFrame(columns=["cobranca_id", "empresa", "cnpj", "valor", "data_envio", "danfe_nome"]).to_excel(
                PLANILHA_RESUMO_COBRANCAS_BI, index=False, engine="openpyxl"
            )

        if not df_despesas.empty:
            df_despesas.to_excel(PLANILHA_DESPESAS_RECEBIDAS_BI, index=False, engine="openpyxl")
        else:
            pd.DataFrame(columns=["despesa_id", "cnpj_fornecedor", "razao_social", "numero_nf", "valor_servico", "data_emissao", "data_leitura"]).to_excel(
                PLANILHA_DESPESAS_RECEBIDAS_BI, index=False, engine="openpyxl"
            )
