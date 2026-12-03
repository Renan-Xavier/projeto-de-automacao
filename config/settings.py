import os
from pathlib import Path
from dotenv import load_dotenv

# Carrega arquivo .env caso exista
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Diretorios fundamentais da aplicacao
DATA_DIR = BASE_DIR / "data"
DB_DIR = DATA_DIR / "db"
PLANILHAS_DIR = DATA_DIR / "planilhas"
DANFES_DIR = DATA_DIR / "danfes"
BACKUPS_DIR = DATA_DIR / "backups"
KEYS_DIR = DATA_DIR / "keys"
MODELS_DIR = DATA_DIR / "models"
INBOX_DIR = DATA_DIR / "inbox"

# Garante a existencia de todas as pastas necessarias
for folder in [DATA_DIR, DB_DIR, PLANILHAS_DIR, DANFES_DIR, BACKUPS_DIR, KEYS_DIR, MODELS_DIR, INBOX_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# Caminhos dos 3 bancos SQLite isolados
DB_COBRANCA_PATH = DB_DIR / "operacional_cobranca.db"
DB_DESPESAS_PATH = DB_DIR / "operacional_despesas.db"
DB_ANALITICO_PATH = DB_DIR / "analitico_bi_raiox.db"

# Caminhos das planilhas de integracao
PLANILHA_ENTRADA_COBRANCA = PLANILHAS_DIR / "cobranca_entrada.xlsx"
PLANILHA_RESUMO_COBRANCAS_BI = PLANILHAS_DIR / "resumo_cobrancas_bi.xlsx"
PLANILHA_DESPESAS_RECEBIDAS_BI = PLANILHAS_DIR / "despesas_recebidas_bi.xlsx"

# Caminhos dos backups Zstandard
BACKUP_CURTO_ZST = BACKUPS_DIR / "backup_curto_2.zst"
BACKUP_CURTO_SHA = BACKUPS_DIR / "backup_curto_2.sha256"
BACKUP_LONGO_ZST = BACKUPS_DIR / "backup_longo_10.zst"
BACKUP_LONGO_SHA = BACKUPS_DIR / "backup_longo_10.sha256"

# Configuracoes da Empresa Emissora
EMPRESA_CNPJ = os.getenv("EMPRESA_CNPJ", "12.345.678/0001-90")
EMPRESA_RAZAO_SOCIAL = os.getenv("EMPRESA_RAZAO_SOCIAL", "AUTOMACAO FINANCEIRA SA")
EMPRESA_EMAIL = os.getenv("EMPRESA_EMAIL", "financeiro@empresa.com.br")

# Configuracoes de SMTP (Cobranca Ativa)
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_USE_TLS = os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes")
SMTP_SIMULATION_MODE = os.getenv("SMTP_SIMULATION_MODE", "true").lower() in ("true", "1", "yes")

# Configuracoes de IMAP (Recebimento de Notas Fiscais)
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
IMAP_USER = os.getenv("IMAP_USER", "")
IMAP_PASSWORD = os.getenv("IMAP_PASSWORD", "")
IMAP_USE_SSL = os.getenv("IMAP_USE_SSL", "true").lower() in ("true", "1", "yes")
IMAP_SIMULATION_MODE = os.getenv("IMAP_SIMULATION_MODE", "true").lower() in ("true", "1", "yes")

# Configuracoes de Hardware e Limite de GPU
LLM_MAX_VRAM_GB = int(os.getenv("LLM_MAX_VRAM_GB", "5"))
LLM_CONTEXT_SIZE = int(os.getenv("LLM_CONTEXT_SIZE", "2048"))
LLM_GPU_LAYERS = int(os.getenv("LLM_GPU_LAYERS", "-1"))

# Perfis Oficiais de Modelos GGUF (<= 5GB VRAM)
LLM_PROFILES = {
    "1GB": {
        "repo_id": "Qwen/Qwen2.5-1.5B-Instruct-GGUF",
        "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "display_name": "Perfil 1GB VRAM — Qwen 2.5 1.5B (Ultra Leve)",
        "vram_estimate_mb": 1200,
        "n_ctx": 2048,
        "n_gpu_layers": 28,
        "download_url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"
    },
    "3GB": {
        "repo_id": "Qwen/Qwen2.5-3B-Instruct-GGUF",
        "filename": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "display_name": "Perfil 3GB VRAM — Qwen 2.5 3B (Equilibrado)",
        "vram_estimate_mb": 2800,
        "n_ctx": 2048,
        "n_gpu_layers": 36,
        "download_url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf"
    },
    "5GB": {
        "repo_id": "Qwen/Qwen2.5-7B-Instruct-GGUF",
        "filename": "qwen2.5-7b-instruct-q4_k_m.gguf",
        "display_name": "Perfil 5GB VRAM — Qwen 2.5 7B (Precisão Máxima)",
        "vram_estimate_mb": 4900,
        "n_ctx": 2048,
        "n_gpu_layers": 33,
        "download_url": "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/qwen2.5-7b-instruct-q4_k_m.gguf"
    }
}
